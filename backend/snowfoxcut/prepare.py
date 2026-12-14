import argparse
import json
import os
from pathlib import Path

from .detect import detect
from .library import LOCAL, save
from .media import envelope, pause_words, transcribe
from .render import export, kept, proxy
from .sources import assemble, click_times, inspect_sources, samples, version_of


def prepare(path, full=False):
    os.environ["HF_HUB_OFFLINE"] = "1"
    path, parts, fps = inspect_sources(path, full)
    version = version_of(path, parts)
    frames = sum(p["frames"] for p in parts)
    source = Path(parts[0]["path"])
    folder = LOCAL / "jobs" / version[:16]
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / "edit.json").exists():
        (folder / "edit.json").touch()
        return folder
    print("正在分析原录", source.name, flush=True)
    signal = samples(parts, fps)
    clicks = click_times(parts, fps)
    if len(signal) < 16000:
        raise ValueError("录音过短")
    rows_file = folder / "asr.json"
    if not rows_file.exists():
        save(rows_file, transcribe(signal))
    rows = json.loads(rows_file.read_bytes())
    cuts = detect(signal, rows, clicks, fps, frames, recheck=pause_words)
    waveform = envelope(signal).round().astype(int).tolist()
    save(folder / "wave.json", waveform)
    media = folder / "source.mp4"
    if not media.exists():
        (folder / "proxy.part.mp4").unlink(missing_ok=True)
        assemble(parts, fps, folder, proxy)
    plan = {
        "name": path.stem,
        "parts": parts,
        "clicks": clicks,
        "source": str(source),
        "template": str(path),
        "proxy": str(media),
        "version": version,
        "frames": frames,
        "fps": fps,
        "cuts": cuts,
        "revision": 0,
    }
    list(kept(plan))
    save(folder / "machine.json", plan)
    save(folder / "initial.json", plan)
    save(folder / "edit.json", plan)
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
