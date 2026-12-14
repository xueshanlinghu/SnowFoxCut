"""Map the continuous review clock to original TREC clips (integer project frames)."""

import hashlib
import json
import re
import subprocess
from pathlib import Path

import numpy as np

from .cursor import events, sections
from .library import probe
from .media import HZ, pcm


def inspect_sources(path, full=False, *, timeline=False):
    if path.is_dir():
        candidates = list(path.glob("*.tscproj"))
        if len(candidates) != 1:
            raise ValueError("目录内需要一份 Camtasia 工程")
        path = candidates[0]
    path = path.resolve()
    doc = json.loads(path.read_bytes())
    fps = doc["videoFormatFrameRate"]
    if fps != 30 or doc["editRate"] % fps:
        raise ValueError("目前只处理 30 fps 工程")
    unit = doc["editRate"] // fps
    scenes = doc["timeline"]["sceneTrack"]["scenes"]
    if len(scenes) != 1:
        raise ValueError("暂不支持多场景")
    tracks = [t for t in scenes[0]["csml"]["tracks"] if t["medias"]]
    if len(tracks) != 1:
        raise ValueError("仅支持单轨连续的音画一体录制")
    attr = doc["timeline"]["trackAttributes"][tracks[0]["trackIndex"]]
    if attr.get("audioMuted") or attr.get("videoHidden"):
        raise ValueError("音轨或画面已禁用")
    clips = sorted(tracks[0]["medias"], key=lambda m: m["start"])
    sources = {s["id"]: s for s in doc["sourceBin"]}
    if full and len(sources) != 1:
        raise ValueError("多素材项目保留工程顺序，不能还原整段原录")
    if not full and not timeline and len(sources) != len(clips):
        raise ValueError("请提供每份录制仅使用一次的连续工程")
    media_info = {}
    parts = []
    at = 0
    seen = set()
    for index, m in enumerate(clips):
        if m["_type"] != "UnifiedMedia" or not m.get("audio") or not m.get("video"):
            raise ValueError("仅支持音画一体片段")
        audio, video = m["audio"], m["video"]
        if any(
            x.get("scalar", 1) != 1
            or x.get("effects")
            or x.get("animationTracks")
            or x["duration"] != x["mediaDuration"]
            for x in (audio, video, m)
        ):
            raise ValueError("暂不支持变速、动画或特效")
        if (
            any(
                m[k] != audio[k] or m[k] != video[k]
                for k in ("start", "duration", "mediaStart", "mediaDuration")
            )
            or audio["src"] != video["src"]
            or audio["attributes"].get("sourceFileOffset", 0)
        ):
            raise ValueError("音画偏移，需另行核对")
        if full and index:
            continue
        sid = video["src"]
        if (
            (sid in seen and not timeline)
            or sid not in sources
            or (not full and m["start"] != at * unit)
        ):
            raise ValueError("素材重复、重叠或时间线存在空隙")
        seen.add(sid)
        item = sources[sid]
        src = path.parent / re.split(r"[/\\]", item["src"])[-1]
        if (
            src.suffix.lower() != ".trec"
            or not src.is_file()
            or src.resolve().parent != path.parent
        ):
            raise ValueError("工程目录内缺少原录")
        if src.is_symlink():
            raise ValueError("请将原录放在工程目录中")
        if src not in media_info:
            media_info[src] = probe(src)
        info = media_info[src]
        if not info["video"] or len(info["audio"]) != 1:
            raise ValueError("仅支持单音轨 TREC")
        duration = min(
            [info["duration"]]
            + [t["range"][1] / t["editRate"] for t in item["sourceTracks"][:2]]
        )
        length = int(duration * fps)
        if timeline:
            if (
                any(
                    type(m[k]) != int or m[k] % unit
                    for k in ("start", "duration", "mediaStart")
                )
                or m["mediaStart"] < 0
                or m["mediaStart"] + m["duration"] > (length + 1) * unit
            ):
                raise ValueError("时间线非整帧或越过原录边界")
            retained = m["duration"] // unit
        elif not full:
            if (
                m["mediaStart"]
                or m["duration"] % unit
                or abs(m["duration"] / unit - length) > 0.25 * fps
            ):
                raise ValueError("工程已经剪过，请保留原录，勿覆盖已有剪辑")
            length = m["duration"] // unit
        scale = video["parameters"].get("cursorScale", {}).get("defaultValue", 1)
        if length <= 0 or (timeline and retained <= 0) or not 0 < scale <= 5:
            raise ValueError("时长或光标设置异常")
        parts.append(
            {
                "src": sid,
                "path": str(src),
                "at": at,
                "frames": retained if timeline else length,
                **(
                    {
                        "clip": index,
                        "offset": m["mediaStart"] // unit,
                        "sourceFrames": length,
                    }
                    if timeline
                    else {}
                ),
                "stream": info["audio"][0],
                "scale": scale,
            }
        )
        at += parts[-1]["frames"]
    if not parts or (not timeline and set(sources) != seen):
        raise ValueError("存在未使用素材，请先整理工程")
    return path, parts, fps


def version_of(template, parts):
    digest = hashlib.sha256(Path(template).read_bytes())
    for path in dict.fromkeys(p["path"] for p in parts):
        with Path(path).open("rb") as f:
            while block := f.read(1 << 20):
                digest.update(block)
    return digest.hexdigest()


def parts_of(plan):
    if plan.get("parts"):
        return plan["parts"]
    sid = json.loads(Path(plan["template"]).read_bytes())["sourceBin"][0].get("id", 1)
    return [
        {
            "src": sid,
            "path": plan["source"],
            "at": 0,
            "frames": plan["frames"],
            "stream": 1,
        }
    ]


def split_intervals(parts, intervals):
    """(source, local start, local end) for each nonempty intersection."""
    for left, right in intervals:
        for part in parts:
            a = max(0, left - part["at"])
            b = min(part["frames"], right - part["at"])
            if a < b:
                yield part, a, b


def samples(parts, fps):
    result = []
    for part in parts:
        a = round(part["at"] * HZ / fps)
        b = round((part["at"] + part["frames"]) * HZ / fps)
        audio = (
            pcm(
                part["path"], part["stream"], part["offset"] / fps, part["frames"] / fps
            )
            if "offset" in part
            else pcm(part["path"], part["stream"])
        )
        if len(audio) < b - a - HZ / fps:
            raise ValueError("音轨比画面短，需手工核对")
        result.append(np.pad(audio[: b - a], (0, max(0, b - a - len(audio)))))
    return np.concatenate(result)


def click_times(parts, fps):
    cache = {}
    result = []
    for p in parts:
        path = Path(p["path"])
        if path not in cache:
            cache[path] = events(sections(path))
        first = p.get("offset", 0)
        for t in cache[path]:
            if first <= t * fps < first + p["frames"]:
                result.append(round((p["at"] - first) / fps + t, 5))
    return result


def assemble(parts, fps, folder, render_part):
    if len(parts) == 1:
        p = parts[0]
        return render_part(Path(p["path"]), p["scale"], p["frames"], fps, folder)
    args = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    filters = []
    for i, p in enumerate(parts):
        work = folder / f"part-{i}"
        work.mkdir(exist_ok=True)
        if not (work / "source.mp4").exists():
            (work / "proxy.part.mp4").unlink(missing_ok=True)
            render_part(Path(p["path"]), p["scale"], p["frames"], fps, work)
        args += ["-i", str(work / "source.mp4")]
        n = p["frames"]
        filters.extend(
            [
                f"[{i}:v]trim=end_frame={n},setpts=N/({fps}*TB),setsar=1[v{i}]",
                f"[{i}:a]aresample=44100,apad,atrim=end_sample={n * 44100 // fps},asetpts=N/SR/TB[a{i}]",
            ]
        )
    filters.append(
        "".join(f"[v{i}][a{i}]" for i in range(len(parts)))
        + f"concat=n={len(parts)}:v=1:a=1[v][a]"
    )
    tmp = folder / "proxy.part.mp4"
    subprocess.run(
        args
        + [
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-crf",
            "15",
            "-threads",
            "6",
            "-preset",
            "veryfast",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(tmp),
        ],
        check=True,
    )
    if abs(probe(tmp)["duration"] - sum(p["frames"] for p in parts) / fps) > 0.08:
        raise ValueError("合并预览时长异常")
    tmp.replace(folder / "source.mp4")
