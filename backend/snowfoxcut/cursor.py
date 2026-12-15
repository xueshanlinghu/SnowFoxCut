"""Decode cursor images and events from Camtasia 2025 TSCM data."""

import io
import math
import struct

from PIL import Image


def boxes(f, pos, limit):
    while pos < limit:
        f.seek(pos)
        n, tag = struct.unpack(">I4s", f.read(8))
        if n == 1:
            n = struct.unpack(">Q", f.read(8))[0]
        if n == 0:
            n = limit - pos
        if not f.tell() <= pos + n <= limit:
            raise ValueError("TREC 区块截断")
        yield tag, f.tell(), pos + n
        pos += n


def sections(path):
    found = {}
    with path.open("rb") as f:
        for tag, start, end in boxes(f, 0, path.stat().st_size):
            if tag != b"TSCM":
                continue
            for kind, offset, stop in boxes(f, start, end):
                if kind != b"DATA" or stop - offset < 16:
                    raise ValueError("TSCM 结构未知")
                guid = f.read(16).hex()
                # Shared suffix of Camtasia cursor section GUIDs.
                if guid[8:] != "7a1f11e283d00017f200be7f":
                    continue
                key = guid[6:8]
                if key in ("f0", "f1", "f2", "f3", "f6"):
                    if key in found or stop - f.tell() > 128 * 1024**2:
                        raise ValueError("TSCM 数据异常")
                    found[key] = f.read(stop - f.tell())
    return found


def records(buf, fmt):
    if struct.unpack_from("<II", buf) != (1, struct.calcsize(fmt)):
        raise ValueError("录屏事件格式未知")
    return sorted(
        [
            e
            for e in struct.iter_unpack(fmt, buf[8:])
            if math.isfinite(e[0]) and e[0] >= -10
        ],
        key=lambda x: x[0],
    )


def events(data):
    return [t for t, action in records(data["f0"], "<dI") if t >= 0]


def atlas(data, scale, work, frames, fps, *, events=None, target=""):
    region = records(data["f6"], "<diiii")
    if len({item[1:] for item in region}) != 1:
        raise ValueError("暂不支持可变区域")
    _, ox, oy, _w, _h = region[0]
    pos = records(data["f2"], "<dii")
    alpha = records(data["f3"], "<dd")
    buf = data["f1"]
    if struct.unpack_from("<II", buf) != (2, 0):
        raise ValueError("光标格式未知")
    k, images, changes = 8, {}, []
    while k < len(buf):
        size, t, key, _, _, png, x, y = struct.unpack_from("<IdIIIIII", buf, k)
        if size < 44 or k + size + 4 > len(buf):
            raise ValueError("光标数据截断")
        if png:
            if png + 56 != size:
                raise ValueError("图像长度无效")
            im = Image.open(io.BytesIO(buf[k + 36 : k + 36 + png]))
            if max(im.size) > 512:
                raise ValueError("光标尺寸异常")
            sprite = im.convert("RGBA").resize(
                tuple(max(1, round(v * scale)) for v in im.size),
                Image.Resampling.LANCZOS,
            )
            images[key] = (sprite, round(x * scale), round(y * scale))
        if math.isfinite(t) and t >= -10:
            changes.append((t, key))
        k += size + 4
    changes.sort(key=lambda e: e[0])
    side = max(max(im.size) for im, _, _ in images.values()) + 2
    side += side % 2
    ids = list(images)
    sheet = Image.new("RGBA", (side * (len(ids) + 1), side))
    for i, key in enumerate(ids):
        sheet.paste(images[key][0], (side * i, 0))
    sheet.save(work / "cursor.png")

    def previous(seq, default):
        # Samples are visited in increasing time order. Consume each event once.
        index = 0
        value = default
        for n in range(frames):
            t = n / fps
            while index < len(seq) and seq[index][0] <= t:
                value = seq[index][1:]
                index += 1
            yield value

    last = None
    lines = []
    columns = {key: i * side for i, key in enumerate(ids)}
    samples = zip(
        previous(pos, (-20000, -20000)),
        previous(changes, (ids[0],)),
        previous(alpha, (1,)),
        strict=True,
    )
    for n, ((x, y), (key,), (opacity,)) in enumerate(samples):
        t = n / fps
        _, dx, dy = images[key]
        point = (
            columns[key] if opacity > 0.01 else side * len(ids),
            x - ox - dx,
            y - oy - dy,
        )
        if point == last:
            continue
        u, a, b = point
        if events is not None:
            events.append([n, u, a, b])
        else:
            lines.append(
                f"{max(0, t - 0.4 / fps):.7f} crop@icon{target} x {u},overlay@mouse{target} x {a},overlay@mouse{target} y {b};"
            )
        last = point
    if events is not None:
        return side, len(events)
    (work / "mouse.cmd").write_text("\n".join(lines))
    return side, len(lines)
