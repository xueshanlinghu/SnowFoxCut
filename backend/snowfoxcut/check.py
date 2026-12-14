"""Verify a rendered edit against the source, not just its overall duration."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

from .library import save
from .media import HZ, pcm
from .render import kept
from .sources import parts_of, samples, split_intervals


def verify(folder):
    plan = json.loads((folder / "edit.json").read_bytes())
    output = folder / "SnowFoxCut.mp4"
    intervals = list(kept(plan))
    expected = sum(b - a for a, b in intervals)
    (docpath,) = folder.glob("*.tscproj/*.tscproj")
    doc = json.loads(docpath.read_bytes())
    root = docpath.parent
    originals = parts_of(plan)
    hashes = {}
    for part in originals:
        sid = part["src"]
        entry = next(v for v in doc["sourceBin"] if v["id"] == sid)
        trec = root / entry["src"]
        with trec.open("rb") as f:
            hashes[sid] = hashlib.file_digest(f, "sha256").hexdigest()
        with Path(part["path"]).open("rb") as f:
            if hashes[sid] != hashlib.file_digest(f, "sha256").hexdigest():
                raise ValueError("TREC hash mismatch")
    clips = [
        m
        for t in doc["timeline"]["sceneTrack"]["scenes"][0]["csml"]["tracks"]
        for m in t["medias"]
    ]
    unit = doc["editRate"] // plan["fps"]
    off = 0
    ids = set()
    for c, (part, a, b) in zip(
        clips, split_intervals(originals, intervals), strict=True
    ):
        if c["audio"]["src"] != part["src"] or c["video"]["src"] != part["src"]:
            raise ValueError("Incorrect source id")
        for node in [c, c["video"], c["audio"]]:
            if node["id"] in ids or (
                node["start"],
                node["duration"],
                node["mediaStart"],
                node["mediaDuration"],
            ) != (off * unit, (b - a) * unit, a * unit, (b - a) * unit):
                raise ValueError("Incorrect clip geometry")
            ids.add(node["id"])
        off += b - a
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(output),
            "-f",
            "null",
            "-",
        ],
        check=True,
    )
    actual = int(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=nb_frames",
                "-of",
                "csv=p=0",
                str(output),
            ]
        )
    )
    if actual != expected:
        raise ValueError(f"帧数不符 {actual} vs {expected}")
    x, y = samples(originals, plan["fps"]), pcm(output, 1)
    tests = []
    off = 0
    for part, start_local, end_local in split_intervals(originals, intervals):
        a, b = part["at"] + start_local, part["at"] + end_local
        length = round((b - a) * HZ / plan["fps"])
        for start in {800, max(800, length - 16800)}:
            n = min(length - start - 800, 16000)
            if n < 2000:
                continue
            l = round(a * HZ / plan["fps"]) + start
            r = round(off * HZ / plan["fps"]) + start
            ref = x[l : l + n]
            if np.max(np.abs(ref)) < 0.02:
                continue
            window = y[r - 640 : r + n + 640]
            corr = np.correlate(window, ref, "valid")
            energy = np.r_[0.0, np.cumsum(window.astype(float) ** 2)]
            similarity = corr / (
                np.linalg.norm(ref) * np.sqrt(energy[n:] - energy[:-n]) + 1e-10
            )
            best = int(similarity.argmax())
            score = similarity[best]
            tests.append(
                {
                    "second": round(r / HZ, 3),
                    "similarity": round(float(score), 4),
                    "lag_ms": (best - 640) * 1000 / HZ,
                }
            )
        off += b - a
    report = {
        "frames": actual,
        "segments": len(clips),
        "source_sha256": hashes,
        "checks": tests,
    }
    save(folder / "verification.json", report)
    if not tests:
        raise ValueError("无可用语音采样")
    print(
        "frames",
        actual,
        "segments",
        len(intervals),
        "audio checks",
        len(tests),
        "min correlation",
        min(x["similarity"] for x in tests),
        "max lag ms",
        max(abs(x["lag_ms"]) for x in tests),
    )


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
