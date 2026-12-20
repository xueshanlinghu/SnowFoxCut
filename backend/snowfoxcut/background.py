"""Progressive linked-media preparation. No worker ever publishes an edit or a partial file."""

import json
import os
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from pathlib import Path

from . import cam, cursor, legacy_preview, progressive, quick_preview
from .media import HZ, envelope, pcm
from .sources import MEDIA_SUFFIXES

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="preview")
_lock = threading.Lock()
_running = {}


def recording(folder, plan, slot):
    """Only serve the local media selected when this job was created."""
    sources = quick_preview.recordings(plan["parts"])
    if not 0 <= slot < len(sources):
        raise ValueError("录屏不存在")
    path = Path(sources[slot][0])
    link = cam.read_link(folder)
    if not link and not plan.get("linked") and plan.get("version"):
        # Standalone imports have a content digest instead of a link file.
        link = {
            "path": plan["template"],
            "media": legacy_preview.standalone_media(plan),
        }
    if (
        not link
        or path.suffix.lower() not in MEDIA_SUFFIXES
        or path.is_symlink()
        or path.resolve().parent != Path(link["path"]).parent
        or str(path) not in link["media"]
    ):
        raise ValueError(cam.CONFLICT)
    stat = path.stat()
    if [stat.st_size, stat.st_mtime_ns] != link["media"][str(path)]:
        raise ValueError(cam.CONFLICT)
    return path


def _check(folder, plan):
    for slot in range(len(quick_preview.recordings(plan["parts"]))):
        recording(folder, plan, slot)


def _audio(folder, plan):
    _check(folder, plan)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".sound-") as temp:
        tmp = Path(temp)
        voice = folder / "voice.wav"
        if not voice.exists():
            levels = progressive.publish(
                folder, tmp, plan, lambda: _check(folder, plan)
            )
        else:
            signal = pcm(voice, 0)
            if abs(len(signal) / HZ - plan["frames"] / plan["fps"]) > 0.08:
                raise ValueError("预览长度与工程不一致")
            levels = envelope(signal).round().astype(int).tolist()
        _check(folder, plan)
        (tmp / "wave.json").write_bytes(
            json.dumps(levels, separators=(",", ":")).encode()
        )
        os.replace(tmp / "wave.json", folder / "wave.json")


def _pointers(folder, plan):
    for slot, (path, scale) in enumerate(quick_preview.recordings(plan["parts"])):
        if Path(path).suffix.lower() == ".mp4":
            continue
        work = quick_preview.media_folder(folder, slot)
        work.mkdir(exist_ok=True)
        if cursor.cached(work):
            continue
        src = recording(folder, plan, slot)
        frames = max(
            max(p["sourceFrames"], p["offset"] + p["frames"])
            for p in plan["parts"]
            if p["path"] == path
        )
        with tempfile.TemporaryDirectory(dir=work) as temp:
            table = cursor.pointer_table(src, scale, Path(temp), frames, plan["fps"])
            recording(folder, plan, slot)
            event_file = Path(temp) / "pointer.json"
            event_file.write_bytes(json.dumps(table, separators=(",", ":")).encode())
            # Publish the versioned table last, after the complete sprite sheet.
            os.replace(Path(temp) / "cursor.png", work / "cursor.png")
            os.replace(event_file, work / "pointer.json")


def _finished(folder, plan, kind):
    if kind == "audio":
        return (folder / "voice.wav").exists() and (folder / "wave.json").exists()
    return all(
        cursor.cached(quick_preview.media_folder(folder, i))
        for i, (path, _) in enumerate(quick_preview.recordings(plan["parts"]))
        if Path(path).suffix.lower() != ".mp4"
    )


def schedule(folder, plan, kind):
    key = (folder.resolve(), kind)
    with _lock:
        future = _running.get(key)
        if future and not future.done():
            return future
        if _finished(folder, plan, kind):
            _running.pop(key, None)
            return None
        for old in list(_running):
            if _running[old].done():
                del _running[old]
        future = _pool.submit(_audio if kind == "audio" else _pointers, folder, plan)
        _running[key] = future
        return future


def start(folder, plan):
    if plan.get("direct"):
        if not plan.get("_legacyPreview"):
            schedule(folder, plan, "audio")
        schedule(folder, plan, "pointer")


def wait(folder, plan, kind, task=None):
    if kind == "audio" and plan.get("_legacyPreview"):
        return
    if not plan.get("direct") and not (kind == "pointer" and plan.get("recordingMap")):
        return
    future = schedule(folder, plan, kind)
    if not future:
        return
    while not future.done():
        if task:
            task.check()
        try:
            future.result(timeout=0.15)
        except TimeoutError:
            continue
    future.result()
    if task:
        task.check()


def ensure_voice(folder):
    """Playback can start as soon as PCM is complete, before downsampling for analysis."""
    plan = json.loads((folder / "edit.json").read_bytes())
    if not plan.get("direct"):
        return
    future = schedule(folder, plan, "audio")
    while future and not (folder / "voice.wav").exists():
        try:
            future.result(timeout=0.025)
            break
        except TimeoutError:
            if future.done():
                future.result()


def ensure_audio(folder, task=None):
    wait(folder, json.loads((folder / "edit.json").read_bytes()), "audio", task)
