"""Local workspace and retained-time media used by the editor."""

import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from . import cam, settings
from .detect import detect
from .library import save
from .media import HZ, envelope, pause_words, pcm, transcribe
from .protection import locked
from .render import proxy
from .sources import click_times, inspect_sources, version_of
from .tasks import encode


def preview(parts, fps, folder, task):
    # Sequential ranges share a decoder. Split on reordered or repeated ranges
    # so a presentation order such as A, B, A remains intact.
    groups = []
    for part in parts:
        start = part["offset"]
        if (
            not groups
            or groups[-1][0]["src"] != part["src"]
            or groups[-1][0]["scale"] != part["scale"]
            or groups[-1][1][-1][1] > start
        ):
            groups.append((part, []))
        groups[-1][1].append((start, start + part["frames"]))
    total = sum(p["frames"] for p in parts)
    args = ["ffmpeg", "-nostdin", "-v", "error", "-n"]
    graph = []
    offset = 0
    for i, (part, segments) in enumerate(groups):
        work = folder if len(groups) == 1 else folder / f"part-{i}"
        work.mkdir(exist_ok=True)
        task.report("preview", int(offset * 100 / total), total=total, frame=offset)
        proxy(
            Path(part["path"]),
            part["scale"],
            part["sourceFrames"],
            fps,
            work,
            intervals=segments,
            task=task,
            offset=offset,
            total=total,
        )
        if len(groups) == 1:
            return
        args += ["-i", str(work / "source.mp4")]
        n = sum(b - a for a, b in segments)
        offset += n
        graph.extend(
            [
                f"[{i}:v]trim=end_frame={n},setpts=N/({fps}*TB),setsar=1[v{i}]",
                f"[{i}:a]aresample=44100,apad,atrim=end_sample={n * 44100 // fps},asetpts=N/SR/TB[a{i}]",
            ]
        )
    graph.append(
        "".join(f"[v{i}][a{i}]" for i in range(len(groups)))
        + f"concat=n={len(groups)}:v=1:a=1[v][a]"
    )
    encode(
        args
        + [
            "-filter_complex",
            ";".join(graph),
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "15",
            "-threads",
            "6",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(folder / "source.mp4"),
        ],
        task,
        total,
        "combine",
    )
    for i in range(len(groups)):
        shutil.rmtree(folder / f"part-{i}")


def open_project(path, jobs, task, *, fresh=False):
    """Parse and cache only the timeline on disk. No analysis or writes to input."""
    path = cam.project_file(path)
    task.report("inspect", name=path.stem)
    raw = path.read_bytes()
    jobs.mkdir(parents=True, exist_ok=True)
    digest = cam.digest(raw)
    if not fresh:
        # Reuse the saved revision, including its undo history, even after writing
        # a new hash. Never reuse an externally modified source or a different path.
        for entry in sorted(
            jobs.glob("*/link.json"), key=lambda p: p.stat().st_mtime, reverse=True
        ):
            task.check()
            folder = entry.parent
            link = cam.read_link(folder)
            if link["path"] != str(path) or link["hash"] != digest:
                continue
            plan = json.loads((folder / "edit.json").read_bytes())
            if link["media"] != cam.media_stamps(plan["parts"]):
                continue
            if not all(
                (folder / n).is_file()
                for n in ("source.mp4", "asr.json", "wave.json", "initial.json")
            ):
                continue
            cam.guard(folder, plan)
            task.commit()
            (folder / "edit.json").touch()
            return {"job": folder.name}
    _, parts, fps = inspect_sources(path, timeline=True)
    stamps = cam.media_stamps(parts)
    version = version_of(path, parts)
    key = hashlib.sha256((str(path) + version).encode()).hexdigest()[:16]
    if fresh or (jobs / key).exists():
        key = task.data["id"][:16]
    dest = jobs / key
    task.report("timeline", clips=len(parts), sources=len(stamps))
    frames = sum(p["frames"] for p in parts)
    backup = cam.backup_for(path)
    plan = {
        "name": path.stem,
        "parts": parts,
        "clicks": click_times(parts, fps),
        "source": parts[0]["path"],
        "template": str(path),
        "proxy": str(dest / "source.mp4"),
        "version": version,
        "frames": frames,
        "fps": fps,
        "cuts": [],
        "revision": 0,
        "linked": True,
    }
    with tempfile.TemporaryDirectory(dir=jobs, prefix=".open-") as root:
        folder = Path(root) / "project"
        folder.mkdir()
        (folder / "baseline.json").write_bytes(raw)
        link = {
            "path": str(path),
            "baseline": cam.digest(raw),
            "hash": cam.digest(raw),
            "media": stamps,
            "savedRevision": 0,
        }
        if backup:
            link.update(backup=str(backup), backupHash=cam.digest(backup.read_bytes()))
        save(folder / "link.json", link)
        preview(parts, fps, folder, task)
        task.report("wave")
        audio = pcm(folder / "source.mp4", 1)
        if abs(len(audio) / HZ - frames / fps) > 0.08:
            raise ValueError("预览长度与工程不一致")
        save(folder / "wave.json", envelope(audio).round().astype(int).tolist())
        save(folder / "asr.json", [])
        for file in ["saved", "initial", "edit"]:
            save(folder / (file + ".json"), plan)
        cam.guard(folder, plan)
        task.commit()
        folder.rename(dest)
    return {"job": key}


def prepare_review(folder, plan, task):
    """Defer transcription and local detection until explicit Auto edit."""
    if plan.get("linked"):
        cam.guard(folder, plan)
    previous = plan.get(
        "detection",
        settings.detection(settings.BASE),
    )
    changed = previous != settings.detection()
    if not plan.get("linked") and not changed:
        return plan
    rows = json.loads((folder / "asr.json").read_bytes())
    if plan.get("analyzed") and rows and not changed:
        return plan
    task.report("transcribe", 0)
    audio = pcm(folder / "source.mp4", 1)
    if len(audio) < HZ:
        raise ValueError("录音过短")
    if not rows:
        rows = transcribe(
            audio,
            progress=lambda a, b: task.report(
                "transcribe", int(100 * a / b), frame=a // HZ, total=b // HZ
            ),
        )
        if not rows:
            raise ValueError("没有识别到讲解")
        save(folder / "asr.json", rows)
    task.report("detect")

    def recheck(x, l, r):
        task.check()
        return pause_words(x, l, r)

    candidates = detect(
        audio,
        rows,
        plan.get("clicks", []),
        plan["fps"],
        plan["frames"],
        recheck=recheck,
    )
    retained = [c for c in plan["cuts"] if not changed or locked(c) or c.get("editId")]
    extra = [
        c
        for c in candidates
        if not any(c["start"] < m["end"] and m["start"] < c["end"] for m in retained)
    ]
    draft = {
        **plan,
        "analyzed": True,
        "cuts": sorted(retained + extra, key=lambda c: c["start"]),
    }
    save(folder / "machine.json", draft)
    return draft
