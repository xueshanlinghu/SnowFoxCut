"""Keep compatible screen tracks at their native timestamps. Audio uses project time."""

import hashlib
import itertools
import json
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from .cursor import pointer_table
from .library import save


def recordings(parts):
    """Stable media slots in first-use order, independent of Camtasia source IDs."""
    return list(dict.fromkeys((p["path"], p["scale"]) for p in parts))


def media_folder(folder, slot):
    # Slot zero retains the layout of previously saved single-recording projects.
    return folder if slot == 0 else folder / f"media-{slot}"


def pointers(folder, plan):
    """Keep the media slot index stable for sources without a cursor track."""
    return [
        {"size": 0, "events": []}
        if Path(path).suffix.lower() == ".mp4"
        else json.loads((media_folder(folder, i) / "pointer.json").read_bytes())
        for i, (path, _) in enumerate(recordings(plan["parts"]))
    ]


def ready(folder, plan):
    """Missing pointer caches are rebuilt in place and must not force a new edit job."""
    if plan.get("direct"):
        return True
    if not plan.get("recordingMap"):
        return True
    return (folder / "voice.wav").is_file() and all(
        (media_folder(folder, i) / name).is_file()
        for i in range(len(recordings(plan["parts"])))
        for name in ("source.mp4", "recording.json")
    )


def validate(parts, fps, inspected=None):
    if fps != 30:
        raise ValueError("目前只处理 30 fps 工程")
    required = {}
    for p in parts:
        required[p["path"]] = max(required.get(p["path"], 0), p["offset"] + p["frames"])
    try:
        for path, end in required.items():
            metadata = inspected.get(Path(path), {}) if inspected else {}
            if "streams" in metadata:
                validate_streams(metadata["streams"], (end - 1) / fps)
            else:
                check_streams(path, (end - 1) / fps)
    except (
        KeyError,
        TypeError,
        json.JSONDecodeError,
        OSError,
        subprocess.SubprocessError,
    ) as exc:
        raise ValueError("无法读取录屏信息，请检查录屏文件和 FFmpeg。") from exc


def check_streams(path, required):
    streams = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name,pix_fmt,start_time,duration,profile",
                "-of",
                "json",
                path,
            ],
            timeout=30,
        )
    )["streams"]
    validate_streams(streams, required)


def validate_streams(streams, required):
    videos = [s for s in streams if s["codec_type"] == "video"]
    audio = [s for s in streams if s["codec_type"] == "audio"]
    if len(videos) != 1 or len(audio) != 1:
        raise ValueError("每份录屏需要一条视频轨和一条音轨。")
    v, a = videos[0], audio[0]
    if (
        v.get("codec_name") != "h264"
        or v.get("pix_fmt") != "yuv420p"
        or a.get("codec_name") != "aac"
        or a.get("profile") != "LC"
    ):
        raise ValueError("录屏需要 H.264（YUV 4:2:0）视频和 AAC-LC 音频。")
    try:
        aligned = all(float(s["start_time"]) == 0 for s in (v, a))
        complete = all(float(s["duration"]) >= required for s in (v, a))
    except ValueError as exc:
        raise ValueError("无法读取录屏信息，请检查录屏文件和 FFmpeg。") from exc
    if not aligned:
        raise ValueError("录屏的音画需要均从零开始。")
    if not complete:
        raise ValueError("录屏音画长度不足，请检查工程中的片段范围。")


def run(task, args):
    with task.process(
        ["ffmpeg", "-nostdin", "-v", "error", "-n", *args],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    ) as child:
        child.communicate(timeout=180)
        if child.returncode:
            raise ValueError("预览准备失败，请检查录屏文件和可用空间。")


def cached_media(src, folder, jobs, task):
    with src.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    dest = folder / "source.mp4"
    for record in itertools.chain(
        jobs.glob("*/recording.json"), jobs.glob("*/media-*/recording.json")
    ):
        task.check()
        try:
            stamp = json.loads(record.read_bytes())
            prev = record.with_name("source.mp4")
            if (
                stamp.get("sha256") != digest
                or not prev.is_file()
                or prev.is_symlink()
                or stamp.get("size") != prev.stat().st_size
                or stamp.get("modified") != prev.stat().st_mtime_ns
            ):
                continue
            try:
                os.link(prev, dest)
            except OSError:
                shutil.copyfile(prev, dest)
            break
        except (ValueError, OSError):
            dest.unlink(missing_ok=True)
    else:
        run(
            task,
            [
                "-i",
                str(src),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                "-c",
                "copy",
                "-map_metadata",
                "-1",
                "-movflags",
                "+faststart",
                str(dest),
            ],
        )
    save(
        folder / "recording.json",
        {
            "sha256": digest,
            "size": dest.stat().st_size,
            "modified": dest.stat().st_mtime_ns,
        },
    )


def project_audio(parts, fps, folder, task):
    """Decode each source once, even for interleaved, repeated or reordered clips."""
    rate = 44100
    samples = rate // fps
    # Fill a seekable WAV in project order, writing each recording's samples
    # at its exact destinations. This avoids a second copy of the whole timeline.
    sources = {}
    for part in parts:
        sources.setdefault(part["path"], []).append(part)
    with (
        tempfile.TemporaryDirectory(dir=folder) as root,
        (folder / "voice.wav").open("w+b") as timeline,
        wave.open(timeline, "wb") as out,
    ):
        out.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        out.setnframes(sum(p["frames"] for p in parts) * samples)
        out.writeframesraw(b"")
        header = timeline.tell()
        for i, (src, clips) in enumerate(sources.items()):
            task.report("wave", int(100 * i / len(sources)))
            audio = Path(root) / "audio.pcm"
            run(
                task,
                [
                    "-i",
                    src,
                    "-map",
                    "0:a:0",
                    "-ac",
                    "1",
                    "-ar",
                    str(rate),
                    "-f",
                    "s16le",
                    str(audio),
                ],
            )
            with audio.open("rb") as inp:
                for part in clips:
                    inp.seek(part["offset"] * samples * 2)
                    timeline.seek(header + part["at"] * samples * 2)
                    remaining = part["frames"] * samples * 2
                    while remaining:
                        task.check()
                        block = inp.read(min(remaining, 1024 * 1024))
                        if not block:
                            if remaining >= samples * 2:
                                raise ValueError("预览音轨与工程长度不符")
                            block = bytes(remaining)
                        out.writeframesraw(block)
                        remaining -= len(block)
            audio.unlink()


def mapping(parts):
    slots = {key: i for i, key in enumerate(recordings(parts))}
    spans = [
        [p["at"], p["offset"], p["frames"], slots[p["path"], p["scale"]]] for p in parts
    ]
    return spans if len(slots) > 1 else [span[:3] for span in spans]


def prepare(parts, fps, folder, jobs, task):
    """Keep each original video clock. The waveform and voice track share project time."""
    slots = {key: i for i, key in enumerate(recordings(parts))}
    frames = {}
    for p in parts:
        frames[p["path"]] = max(
            frames.get(p["path"], 0), p["sourceFrames"], p["offset"] + p["frames"]
        )
    try:
        for (path, scale), i in slots.items():
            task.report("preview", int(100 * i / len(slots)))
            work = media_folder(folder, i)
            work.mkdir(exist_ok=True)
            src = Path(path)
            cached_media(src, work, jobs, task)
            if src.suffix.lower() != ".mp4":
                save(
                    work / "pointer.json",
                    pointer_table(src, scale, work, frames[path], fps),
                )
        project_audio(parts, fps, folder, task)
        with wave.open(str(folder / "voice.wav"), "rb") as audio:
            if audio.getnframes() != sum(p["frames"] for p in parts) * (44100 // fps):
                raise ValueError("预览音轨与工程长度不符")
        return mapping(parts)
    except (OSError, KeyError, subprocess.SubprocessError, wave.Error, EOFError) as exc:
        task.check()
        raise ValueError("预览准备失败，请检查录屏文件和可用空间。") from exc
