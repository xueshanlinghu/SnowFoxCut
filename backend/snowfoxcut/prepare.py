import argparse
import json
import os
import tempfile
from pathlib import Path

from . import asr, glossary, pauses, quick_preview, settings
from .detect import detect
from .library import LOCAL, save
from .media import envelope, pause_words, pcm, timeline_audio, transcribe
from .protection import preserve_inserts
from .render import export, kept
from .sources import click_times, inspect_sources, version_of
from .tasks import Task


def prepare(path, full=False):
    os.environ["HF_HUB_OFFLINE"] = "1"
    path, parts, fps = inspect_sources(path, full)
    parts = [{**part, "offset": 0, "sourceFrames": part["frames"]} for part in parts]
    quick_preview.validate(parts, fps)
    version = version_of(path, parts)
    frames = sum(p["frames"] for p in parts)
    source = Path(parts[0]["path"])
    folder = LOCAL / "jobs" / version[:16]
    folder.parent.mkdir(parents=True, exist_ok=True)
    if (folder / "edit.json").exists():
        (folder / "edit.json").touch()
        return folder
    print("正在分析原录", source.name, flush=True)
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".prepare-") as root:
        work = Path(root) / "project"
        work.mkdir()
        mapping = quick_preview.prepare(parts, fps, work, folder.parent, Task("open"))
        signal = pcm(*timeline_audio(work))
        clicks = click_times(parts, fps)
        if len(signal) < 16000:
            raise ValueError("录音过短")
        rows = transcribe(signal)
        model = asr.current()
        vocabulary = glossary.fingerprint(settings.current().get("glossary", []))
        save(
            asr.transcript_path(
                work, {"transcriber": model, "glossaryVersion": vocabulary}
            ),
            rows,
        )
        if model != "whisper" or vocabulary:
            save(work / "asr.json", [])
        cuts = detect(signal, rows, clicks, fps, frames, recheck=pause_words)
        levels = envelope(signal)
        waveform = levels.round().astype(int).tolist()
        save(work / "wave.json", waveform)
        plan = {
            "name": path.stem,
            "transcriber": model,
            "glossaryVersion": vocabulary,
            "parts": parts,
            "clicks": clicks,
            "source": str(source),
            "template": str(path),
            "proxy": str(folder / "source.mp4"),
            "recordingMap": mapping,
            "version": version,
            "frames": frames,
            "fps": fps,
            "cuts": cuts,
            "revision": 0,
        }
        plan["cuts"] = pauses.after_inserts(plan, levels, cuts)
        plan = preserve_inserts(plan, [])
        list(kept(plan))
        save(work / "machine.json", plan)
        save(work / "initial.json", plan)
        save(work / "edit.json", plan)
        if folder.exists():
            # A partial import from a previous version can contain useful local data.
            for item in sorted(work.iterdir(), key=lambda p: p.name == "edit.json"):
                item.replace(folder / item.name)
        else:
            work.rename(folder)
    return folder


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project", type=Path)
    parser.add_argument("--full-source", action="store_true")
    parser.add_argument("--export", action="store_true")
    args = parser.parse_args()
    folder = prepare(args.project, args.full_source)
    print(folder)
    if args.export:
        from datetime import datetime

        print(
            export(
                json.loads((folder / "edit.json").read_bytes()),
                folder / datetime.now().strftime("%Y%m%d-%H%M%S"),
            )
        )
