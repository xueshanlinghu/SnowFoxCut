"""Sparse, real video thumbnails shared between zoom levels."""

import hashlib
import json
import math
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

from .background import recording
from .library import LOCAL
from .quick_preview import media_folder, recordings

_samples = ThreadPoolExecutor(max_workers=4, thread_name_prefix="thumbnails")

WIDTH, HEIGHT, COLUMNS = 176, 99, 12


def strip(folder: Path, frames=None, fps=None, source=None, *, legacy=False):
    target = folder / ("raw-filmstrip.jpg" if legacy else "filmstrip.jpg")
    if target.exists():
        return target
    if frames is None:
        plan = json.loads((folder / "edit.json").read_bytes())
        fps = plan["fps"]
        frames = (
            plan["parts"][0]["sourceFrames"]
            if plan.get("recordingMap")
            else plan["frames"]
        )
    duration = frames / fps
    count = math.ceil(duration / 4)
    data = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-threads",
            "2",
            "-i",
            str(source or folder / "source.mp4"),
            "-vf",
            f"fps=1/4:start_time=0:round=up,scale={WIDTH}:{HEIGHT}:flags=lanczos",
            "-an",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        timeout=240,
    )
    stride = WIDTH * HEIGHT * 3
    if len(data) < stride:
        raise ValueError("生成缩略图失败")
    sheet = Image.new("RGB", (COLUMNS * WIDTH, HEIGHT * math.ceil(count / COLUMNS)))
    for i in range(count):
        offset = min(i, len(data) // stride - 1) * stride
        thumb = Image.frombytes("RGB", (WIDTH, HEIGHT), data[offset : offset + stride])
        sheet.paste(thumb, ((i % COLUMNS) * WIDTH, (i // COLUMNS) * HEIGHT))
    tmp = target.with_suffix(".part.jpg")
    sheet.save(tmp, quality=90)
    tmp.replace(target)
    return target


def _sample(source, second):
    """Seek only to overview frames instead of decoding the whole recording."""
    for target in (second, max(0, second - 1)):
        data = subprocess.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-threads",
                "1",
                "-ss",
                str(target),
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-frames:v",
                "1",
                "-an",
                "-vf",
                f"scale={WIDTH}:{HEIGHT}:flags=fast_bilinear",
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "-",
            ],
            timeout=30,
        )
        if len(data) == WIDTH * HEIGHT * 3:
            return Image.frombytes("RGB", (WIDTH, HEIGHT), data)
    raise ValueError("生成缩略图失败")


def overview(folder, plan, tiles):
    """Build one compact contact sheet for the actual on-screen samples."""
    slots = recordings(plan["parts"]) if plan.get("recordingMap") else []
    if not isinstance(tiles, list) or not 1 <= len(tiles) <= 256:
        raise ValueError("缩略图范围无效")
    limits = [
        max(
            max(p["sourceFrames"], p["offset"] + p["frames"])
            for p in plan["parts"]
            if p["path"] == path
        )
        for path, _ in slots
    ] or [plan["frames"]]
    for pair in tiles:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or any(type(x) != int for x in pair)
            or not 0 <= pair[0] < len(limits)
            or not 0 <= pair[1] * 4 * plan["fps"] < limits[pair[0]]
        ):
            raise ValueError("缩略图范围无效")
    sources = {}
    for slot, _ in tiles:
        if slot not in sources:
            sources[slot] = (
                recording(folder, plan, slot)
                if plan.get("direct")
                else media_folder(folder, slot) / "source.mp4"
            )
    key = hashlib.sha256(json.dumps(tiles).encode()).hexdigest()[:24]
    if plan.get("_legacyPreview"):
        key = "raw-" + key
    target = folder / f"overview-{key}.jpg"
    if target.is_file():
        try:
            with Image.open(target) as existing:
                existing.verify()
            return target
        except (OSError, SyntaxError):
            target.unlink(missing_ok=True)
    sheet = Image.new(
        "RGB", (COLUMNS * WIDTH, HEIGHT * math.ceil(len(tiles) / COLUMNS))
    )
    pending = []
    cached = {}
    try:
        for i, (slot, n) in enumerate(tiles):
            full = media_folder(folder, slot) / (
                "raw-filmstrip.jpg" if plan.get("_legacyPreview") else "filmstrip.jpg"
            )
            if slot not in cached:
                cached[slot] = Image.open(full) if full.is_file() else None
            image = cached[slot]
            if image:
                x, y = n % COLUMNS * WIDTH, n // COLUMNS * HEIGHT
                thumb = image.crop((x, y, x + WIDTH, y + HEIGHT))
                sheet.paste(thumb, (i % COLUMNS * WIDTH, i // COLUMNS * HEIGHT))
            else:
                pending.append((i, _samples.submit(_sample, sources[slot], n * 4)))
        for i, work in pending:
            sheet.paste(work.result(), (i % COLUMNS * WIDTH, i // COLUMNS * HEIGHT))
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            tmp = Path(temp) / "overview.jpg"
            sheet.save(tmp, quality=90)
            tmp.replace(target)
        return target
    finally:
        for _, work in pending:
            work.cancel()
        for img in cached.values():
            if img:
                img.close()


if __name__ == "__main__":
    for path in (LOCAL / "jobs").glob("*/edit.json"):
        print(strip(path.parent))
