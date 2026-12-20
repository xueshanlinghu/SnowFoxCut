"""Non-destructive SnowFoxCut exports. Never write into an input bundle."""

import copy
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from .cursor import atlas, sections
from .library import probe, save
from .sources import parts_of, split_intervals, version_of
from .tasks import encode


def recording_runs(parts, intervals):
    """Each run can be decoded once in source order, including gaps between clips."""
    runs = []
    for part, a, b in split_intervals(parts, intervals):
        start, end = part["offset"] + a, part["offset"] + b
        if (
            not runs
            or runs[-1][0]["path"] != part["path"]
            or runs[-1][0]["scale"] != part["scale"]
            or runs[-1][1][-1][1] > start
        ):
            runs.append((part, []))
        runs[-1][1].append((start, end))
    return runs


def render_recordings(runs, fps, folder, task):
    """Only explicit MP4 export composites cursor tracks and encodes video."""
    args = ["ffmpeg", "-nostdin", "-loglevel", "error", "-n"]
    graph = []
    total = 0
    input_index = 0
    if len(runs) > 1:
        size = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=width,height",
                    "-of",
                    "json",
                    runs[0][0]["path"],
                ],
                timeout=30,
            )
        )["streams"][0]
        canvas = f"{size['width']}:{size['height']}"
    for i, (part, ranges) in enumerate(runs):
        if task:
            task.check()
        source = Path(part["path"])
        video = input_index
        args += ["-i", str(source)]
        input_index += 1
        graph.append(
            f"[{video}:v:0]fps={fps}:start_time=0,tpad=stop_mode=clone:stop_duration=1,trim=end_frame={ranges[-1][1]}[screen{i}]"
        )
        screen = f"[screen{i}]"
        if source.suffix.lower() != ".mp4":
            work = folder / str(i)
            work.mkdir()
            side, _ = atlas(
                sections(source),
                part["scale"],
                work,
                max(part["sourceFrames"], ranges[-1][1]),
                fps,
                target=str(i),
            )
            args += ["-loop", "1", "-framerate", str(fps), "-i", f"{i}/cursor.png"]
            graph.append(
                f"[{input_index}:v:0]format=rgba,sendcmd=f={i}/mouse.cmd,crop@icon{i}=w={side}:h={side}:x=0:y=0[ptr{i}]"
            )
            screen += (
                f"[ptr{i}]overlay@mouse{i}=x=-20000:y=-20000:eval=frame:shortest=1,"
            )
            input_index += 1
        select = "+".join(f"between(n,{a},{b - 1})" for a, b in ranges)
        length = sum(b - a for a, b in ranges)
        total += length
        fit = (
            f",scale={canvas}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={canvas}:(ow-iw)/2:(oh-ih)/2"
            if len(runs) > 1
            else ""
        )
        graph.extend(
            [
                f"{screen}format=yuv420p,select='{select}',setpts=N/({fps}*TB){fit},setsar=1[v{i}]",
                f"[{video}:a:0]aresample=44100,asetnsamples=n={44100 // fps}:p=1,aselect='{select}',asetpts=N/SR/TB[a{i}]",
            ]
        )
    graph.append(
        "".join(f"[v{i}][a{i}]" for i in range(len(runs)))
        + f"concat=n={len(runs)}:v=1:a=1[v][out]"
    )
    encode(
        args
        + [
            "-filter_complex",
            ";".join(graph),
            "-map",
            "[v]",
            "-map",
            "[out]",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-t",
            str(total / fps),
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
            "render.mp4",
        ],
        task,
        total,
        "render",
        cwd=folder,
    )
    return folder / "render.mp4"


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
                mediaStart=(part.get("offset", 0) + a) * unit,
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
    if plan.get("recordingMap"):
        runs = recording_runs(parts_of(plan), intervals)
        with tempfile.TemporaryDirectory(dir=out.parent) as work:
            render_recordings(runs, fps, Path(work), task).replace(out)
    else:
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
