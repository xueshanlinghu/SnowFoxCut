"""Progressive linked-media preparation. No worker ever publishes an edit or a partial file."""

import json
import os
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from pathlib import Path

from . import cam, progressive, quick_preview
from .cursor import atlas, sections
from .media import HZ, envelope, pcm

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="preview")
_lock = threading.Lock()
_running = {}


def recording(folder, plan, slot):
    """Only serve the local TREC selected when this job was created."""
    sources = quick_preview.recordings(plan["parts"])
    if not 0 <= slot < len(sources):
        raise ValueError("录屏不存在")
    path = Path(sources[slot][0])
    link = cam.read_link(folder)
    if (
        not link
        or path.suffix.lower() != ".trec"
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
        src = recording(folder, plan, slot)
        work = quick_preview.media_folder(folder, slot)
        work.mkdir(exist_ok=True)
        if (work / "cursor.png").exists() and (work / "pointer.json").exists():
            continue
        frames = max(
            max(p["sourceFrames"], p["offset"] + p["frames"])
            for p in plan["parts"]
            if p["path"] == path
        )
        events = []
        with tempfile.TemporaryDirectory(dir=work) as temp:
            size, _ = atlas(
                sections(src), scale, Path(temp), frames, plan["fps"], events=events
            )
            recording(folder, plan, slot)
            os.replace(Path(temp) / "cursor.png", work / "cursor.png")
            # This path is private until the complete event table has been encoded.
            event_file = Path(temp) / "pointer.json"
            event_file.write_bytes(
                json.dumps(
                    {"size": size, "events": events}, separators=(",", ":")
                ).encode()
            )
            os.replace(event_file, work / "pointer.json")


def _finished(folder, plan, kind):
    if kind == "audio":
        return (folder / "voice.wav").exists() and (folder / "wave.json").exists()
    return all(
        (quick_preview.media_folder(folder, i) / name).is_file()
        for i in range(len(quick_preview.recordings(plan["parts"])))
        for name in ("cursor.png", "pointer.json")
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
        for kind in ("audio", "pointer"):
            schedule(folder, plan, kind)


def wait(folder, plan, kind, task=None):
    if not plan.get("direct"):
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
