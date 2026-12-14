"""Non-destructive SnowFoxCut exports. Never write into an input bundle."""

import copy
import json
import shutil
from pathlib import Path

from .cursor import atlas, sections
from .library import probe, save
from .sources import parts_of, split_intervals, version_of
from .tasks import encode


def proxy(
    source,
    scale,
    frames,
    fps,
    folder,
    *,
    task=None,
    intervals=None,
    offset=0,
    total=None,
):
    size, _ = atlas(sections(source), scale, folder, frames, fps)
    graph = (
        f"[0:v:0]fps={fps}:start_time=0,tpad=stop_mode=clone:stop_duration=1[screen];"
        f"[1:v:0]format=rgba,sendcmd=f=mouse.cmd,crop@icon=w={size}:h={size}:x=0:y=0[ptr];"
        "[screen][ptr]overlay@mouse=x=-20000:y=-20000:eval=frame:shortest=1,format=yuv420p[v]"
    )
    output = folder / "source.mp4"
    audio = ["-map", "0:a:0", "-c:a", "copy"]
    if intervals:
        frames = sum(b - a for a, b in intervals)
        graph = graph[:-3] + "[cursor];" + cut_graph(intervals, fps, "cursor", "0:a:0")
        audio = ["-map", "[out]", "-c:a", "aac", "-b:a", "192k"]
    encode(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-n",
            "-i",
            str(source),
            "-loop",
            "1",
            "-framerate",
            str(fps),
            "-i",
            "cursor.png",
            "-filter_complex",
            graph,
            "-map",
            "[v]",
            *audio,
            "-t",
            str(frames / fps),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "16",
            "-threads",
            "6",
            "-movflags",
            "+faststart",
            "proxy.part.mp4",
        ],
        task,
        frames,
        "preview",
        cwd=folder,
        offset=offset,
        total=total,
    )
    (folder / "proxy.part.mp4").replace(output)
    return output


def source_version(template, source):
    return version_of(template, [{"path": source}])


def kept(plan):
    cursor, last = 0, -1
    any_kept = False
    for item in plan["cuts"]:
        a, b = item["start"], item["end"]
        if (
            type(a) != int
            or type(b) != int
            or not max(0, last) <= a < b <= plan["frames"]
        ):
            raise ValueError("选区越界或重叠")
        last = b
        if item["enabled"]:
            if cursor < a:
                any_kept = True
                yield cursor, a
            cursor = b
    if cursor < plan["frames"]:
        yield cursor, plan["frames"]
    elif not any_kept:
        raise ValueError("至少保留一帧")


def camtasia(plan, folder):
    # Workspace version labels never change Camtasia's default export basename.
    original = Path(plan["template"])
    name = original.stem
    dst = folder / original.name
    dst.mkdir()
    doc = json.loads(Path(plan["template"]).read_bytes())
    tracks = doc["timeline"]["sceneTrack"]["scenes"][0]["csml"]["tracks"]
    track = next(t for t in tracks if t["medias"])
    templates = {m["video"]["src"]: m for m in reversed(track["medias"])}
    parts = parts_of(plan)
    track["medias"] = []
    unit = doc["editRate"] // plan["fps"]
    at = 0
    for i, (part, a, b) in enumerate(split_intervals(parts, kept(plan))):
        clip = copy.deepcopy(templates[part["src"]])
        for j, m in enumerate([clip, clip["video"], clip["audio"]]):
            m.update(
                id=10000 + i * 3 + j,
                start=at * unit,
                duration=(b - a) * unit,
                mediaStart=a * unit,
                mediaDuration=(b - a) * unit,
            )
        track["medias"].append(clip)
        at += b - a
    files = {part["src"]: Path(part["path"]) for part in parts}
    for item in doc["sourceBin"]:
        source = files[item["id"]]
        item["src"] = source.name
        shutil.copyfile(source, dst / source.name)
    doc["metadata"].pop("AutoSaveFile", None)
    doc["metadata"]["Title"] = name
    save(dst / dst.name, doc)


def export(plan, folder):
    """Decode the proxy once, remove identical frame ranges from both streams."""
    if version_of(plan["template"], parts_of(plan)) != plan["version"]:
        raise ValueError("原工程或录制已改变，请重新导入")
    folder.mkdir(parents=True, exist_ok=False)
    save(folder / "edit.json", plan)
    camtasia(plan, folder)
    return render_video(plan, folder / "SnowFoxCut.mp4")


def cut_graph(intervals, fps, video="0:v", audio="0:a"):
    filt = []
    # Split only the audio. A frame-index predicate avoids buffering large video streams.
    select = "+".join(f"between(n,{a},{b - 1})" for a, b in intervals)
    filt.append(f"[{video}]select='{select}',setpts=N/({fps}*TB)[v]")
    for i, (a, b) in enumerate(intervals):
        filt.append(
            f"[{audio}]atrim=start={a / fps:.9f}:end={b / fps:.9f},asetpts=PTS-STARTPTS[a{i}]"
        )
    filt.append(
        "".join(f"[a{i}]" for i in range(len(intervals)))
        + f"concat=n={len(intervals)}:v=0:a=1[out]"
    )
    return ";".join(filt)


def render_video(plan, out, task=None):
    intervals = list(kept(plan))
    expected = sum(b - a for a, b in intervals)
    fps = plan["fps"]
    graph = cut_graph(intervals, fps)
    encode(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-i",
            plan["proxy"],
            "-filter_complex",
            graph,
            "-map",
            "[v]",
            "-map",
            "[out]",
            "-c:v",
            "libx264",
            "-threads",
            "6",
            "-preset",
            "veryfast",
            "-crf",
            "16",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(out),
        ],
        task,
        expected,
        "render",
    )
    info = probe(out)
    if (
        not info["audio"]
        or not info["video"]
        or abs(info["duration"] - expected / fps) > 0.08
    ):
        raise ValueError("渲染长度或音视频校验失败")
    return out
