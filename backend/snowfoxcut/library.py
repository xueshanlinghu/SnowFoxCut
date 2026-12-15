"""Read only. All writes are confined to the private SnowFoxCut cache."""

import concurrent.futures as pool
import hashlib
import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from . import PROJECT_ROOT

HERE = PROJECT_ROOT
LOCAL = HERE / ".local"


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf8", dir=path.parent, delete=False
    ) as fp:
        json.dump(data, fp, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    os.replace(fp.name, path)


def probe(path):
    data = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=index,codec_type,codec_name,pix_fmt,start_time,duration,profile:format=duration",
                "-of",
                "json",
                str(path),
            ],
            timeout=45,
        )
    )
    return {
        "path": str(path),
        "streams": data["streams"],
        "duration": float(data["format"].get("duration", 0)),
        "audio": [s["index"] for s in data["streams"] if s["codec_type"] == "audio"],
        "video": any(s["codec_type"] == "video" for s in data["streams"]),
    }


def flatten(tracks, attrs=(), origin=0, bounds=None, muted=False, hidden=False):
    """Map nested clips into project ticks, clipping them to the visible group range."""
    for track in tracks:
        i = track["trackIndex"]
        attr = attrs[i] if i < len(attrs) else {}
        quiet = muted or attr.get("audioMuted", False)
        invisible = hidden or attr.get("videoHidden", False)
        for m in track["medias"]:
            start = origin + m["start"]
            end = start + m["duration"]
            left, right = (
                (max(bounds[0], start), min(bounds[1], end)) if bounds else (start, end)
            )
            if right <= left:
                continue
            if m.get("scalar", 1) != 1 or (
                m["_type"] != "IMFile" and m["duration"] != m["mediaDuration"]
            ):
                raise ValueError("变速片段暂不支持")
            kind = m["_type"]
            if kind == "Group":
                yield from flatten(
                    m["tracks"],
                    m.get("trackAttributes", ()),
                    start - m["mediaStart"],
                    (left, right),
                    quiet,
                    invisible,
                )
                continue
            layers = [m["video"], m["audio"]] if kind == "UnifiedMedia" else [m]
            for layer in layers:
                voice = layer["_type"] == "AMFile"
                if quiet if voice else invisible:
                    continue
                if layer["_type"] not in {"AMFile", "ScreenVMFile", "IMFile", "VMFile"}:
                    raise ValueError(layer["_type"])
                yield {
                    "start": left,
                    "end": right,
                    "pos": layer["mediaStart"] + left - start,
                    "src": str(layer["src"]),
                    "track": layer.get("trackNumber", 0),
                    "voice": voice,
                }


def joins(layers):
    """Only contiguous, one-to-one audio joins can be trusted as removed speech."""
    audio = sorted((x for x in layers if x["voice"]), key=lambda x: x["start"])
    screen = [x for x in layers if not x["voice"]]
    cuts, other = [], []
    for time in sorted({x["start"] for x in audio}):
        prev = [x for x in audio if x["start"] < time <= x["end"]]
        nxt = [x for x in audio if x["start"] <= time < x["end"]]
        if not prev and time == audio[0]["start"]:
            if len(nxt) > 1:
                other.append({"at": time, "reason": "并行音轨"})
            continue
        reason = None
        if not prev:
            reason = "轨道空隙"
        elif len(prev) != 1 or len(nxt) != 1:
            reason = "并行音轨"
        else:
            a, b = prev[0], nxt[0]
            src = a["src"]
            l, r = a["pos"] + a["end"] - a["start"], b["pos"]
            if (src, a["track"]) != (b["src"], b["track"]):
                reason = "切换素材"
            elif r <= l:
                reason = "调序或复用" if r < l else "连续分割"
            elif any(
                x["src"] == src
                and x["pos"] < r
                and x["pos"] + x["end"] - x["start"] > l
                for x in audio
            ):
                reason = "区间在别处使用"
            else:

                def synced(t, target):
                    active = [s for s in screen if s["start"] <= t < s["end"]]
                    return (
                        len(active) == 1
                        and active[0]["src"] == target["src"]
                        and (
                            active[0]["pos"] - active[0]["start"]
                            == target["pos"] - target["start"]
                        )
                    )

                cuts.append(
                    {
                        "at": time,
                        "src": src,
                        "track": a["track"],
                        "left": l,
                        "right": r,
                        "sync": synced(time - 1, a) and synced(time, b),
                        "pre": a["end"] - a["start"],
                        "post": b["end"] - b["start"],
                    }
                )
        if reason:
            other.append({"at": time, "reason": reason})
    return cuts, other


def parse(path, renders):
    raw = path.read_bytes()
    doc = json.loads(raw)
    tl = doc["timeline"]
    scenes = tl["sceneTrack"]["scenes"]
    if len(scenes) != 1:
        raise ValueError("多场景暂不支持")
    layers = list(flatten(scenes[0]["csml"]["tracks"], tl["trackAttributes"]))
    rate = doc["editRate"]
    length = max(x["end"] for x in layers) / rate
    num = path.stem.split()[0]
    chapter = num.split(".")[0]
    render = renders / chapter / (path.stem + ".mp4")
    files = {}
    digest = hashlib.sha256(raw)
    for s in doc["sourceBin"]:
        name = re.split(r"[/\\]", s["src"])[-1]
        media = (path.parent / name).resolve()
        if media.parent != path.parent.resolve():
            raise ValueError("素材越界")
        if media.suffix.lower() not in (".mp4", ".trec", ".wav", ".png"):
            raise ValueError(name)
        files[str(s["id"])] = (
            probe(media) if media.suffix.lower() != ".png" else {"path": str(media)}
        )
        digest.update(str((media.stat().st_size, media.stat().st_mtime_ns)).encode())
    cuts, other = joins(layers)
    for c in cuts:
        source = files[c["src"]]
        if c["track"] not in source["audio"]:
            if len(source["audio"]) != 1:
                raise ValueError("无法唯一确定音轨")
            c["track"] = source["audio"][0]
        if c["right"] / rate > source["duration"] + 0.1:
            raise ValueError("超出原录范围")
    exported = probe(render) if render.exists() else None
    return {
        "num": num,
        "title": path.stem[len(num) :].strip(),
        "project": str(path),
        "rate": rate,
        "fps": doc["videoFormatFrameRate"],
        "duration": length,
        "render": exported,
        "files": files,
        "layers": layers,
        "cuts": cuts,
        "other": other,
        "version": digest.hexdigest()[:20],
    }


def scan():
    config = json.loads((LOCAL / "settings.json").read_text())
    root = Path(config["root"])
    lo, hi = config["chapters"]
    projects = [
        p
        for n in range(lo, hi + 1)
        for p in (root / str(n)).glob("*.tscproj/*.tscproj")
        if p.is_file()
        and p.name == p.parent.name
        and "备份" not in str(p.relative_to(root))
    ]
    if not projects:
        raise ValueError("未找到工程，请检查挂载和配置")
    projects.sort(key=lambda p: tuple(map(int, p.stem.split()[0].split("."))))
    with pool.ThreadPoolExecutor(5) as workers:
        items = list(workers.map(lambda p: parse(p, Path(config["renders"])), projects))
    if len({p["num"] for p in items}) != len(items):
        raise ValueError("工程编号重复")
    save(LOCAL / "library.json", items)
    print(len(items), "projects", sum(len(p["cuts"]) for p in items), "cuts")
    print(Counter(x["reason"] for p in items for x in p["other"]))
    print(
        "duration mismatch",
        [
            (p["num"], round(p["duration"] - p["render"]["duration"], 3))
            for p in items
            if not p["render"] or abs(p["duration"] - p["render"]["duration"]) > 0.1
        ],
    )


def library():
    return json.loads((LOCAL / "library.json").read_bytes())


if __name__ == "__main__":
    scan()
