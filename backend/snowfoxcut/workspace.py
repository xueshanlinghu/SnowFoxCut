"""Local workspace and retained-time media used by the editor."""

import hashlib
import json
import tempfile
from pathlib import Path

from . import asr, background, cam, glossary, pauses, quick_preview, settings
from .detect import detect
from .library import save
from .media import HZ, envelope, pause_words, pcm, timeline_audio, transcribe
from .protection import inserts, locked, preserve_inserts
from .sources import click_times, inspect_sources, version_of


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
            needed = ["asr.json", "initial.json"]
            if not plan.get("direct"):
                needed += ["source.mp4", "wave.json"]
            if not all((folder / name).is_file() for name in needed):
                continue
            if not quick_preview.ready(folder, plan):
                continue
            cam.guard(folder, plan)
            task.commit()
            (folder / "edit.json").touch()
            background.start(folder, plan)
            return {"job": folder.name}
    inspected = {}
    _, parts, fps = inspect_sources(path, timeline=True, inspected=inspected)
    quick_preview.validate(parts, fps, inspected)
    stamps = cam.media_stamps(parts)
    direct = all(info.get("videoBytes") for info in inspected.values())
    # Linked projects are guarded by the project digest and source stat snapshots.
    # Full content hashes remain mandatory for standalone exports.
    version = (
        hashlib.sha256(raw + json.dumps(stamps, sort_keys=True).encode()).hexdigest()
        if direct
        else version_of(path, parts)
    )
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
        "clicks": [] if direct else click_times(parts, fps),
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
        if direct:
            task.report("preview")
            plan["direct"] = True
            plan["recordingMap"] = quick_preview.mapping(parts)
            plan["proxy"] = plan["source"]
            plan["mediaLimits"] = [
                inspected[Path(src)]["videoBytes"]
                for src, _ in quick_preview.recordings(parts)
            ]
            save(folder / "recording.json", {"direct": True})
        else:
            plan["recordingMap"] = quick_preview.prepare(parts, fps, folder, jobs, task)
            audio = pcm(*timeline_audio(folder))
            if abs(len(audio) / HZ - frames / fps) > 0.08:
                raise ValueError("预览长度与工程不一致")
            save(folder / "wave.json", envelope(audio).round().astype(int).tolist())
        save(folder / "asr.json", [])
        for file in ["saved", "initial", "edit"]:
            save(folder / (file + ".json"), plan)
        cam.guard(folder, plan)
        task.commit()
        folder.rename(dest)
    background.start(dest, plan)
    return {"job": key}


def prepare_review(folder, plan, task):
    """Defer transcription and local detection until explicit Auto edit."""
    if plan.get("linked"):
        cam.guard(folder, plan)
    if plan.get("direct"):
        task.report("wave")
        background.ensure_audio(folder, task)
        background.wait(folder, plan, "pointer", task)
        task.check()
        plan = {**plan, "clicks": click_times(plan["parts"], plan["fps"])}
    previous = plan.get(
        "detection",
        settings.detection(settings.BASE),
    )
    changed = previous != settings.detection()
    model = asr.current()
    changed = changed or model != plan.get("transcriber", "whisper")
    version = glossary.fingerprint(settings.current().get("glossary", []))
    changed = changed or version != plan.get("glossaryVersion", "")
    plan = {**plan, "transcriber": model, "glossaryVersion": version}
    cache = asr.transcript_path(folder, plan)
    rows = json.loads(cache.read_bytes()) if cache.is_file() else []
    if not plan.get("linked") and not changed:
        return plan
    if plan.get("analyzed") and rows and not changed:
        return plan
    task.report("transcribe", 0)
    audio = pcm(*timeline_audio(folder))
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
        save(cache, rows)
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
    if inserts(plan):
        candidates = pauses.after_inserts(plan, envelope(audio), candidates)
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
    draft = preserve_inserts(draft, plan["cuts"])
    save(folder / "machine.json", draft)
    return draft
