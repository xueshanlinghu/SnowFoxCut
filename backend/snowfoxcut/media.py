import subprocess

import numpy as np

from . import asr

HZ = 16000


def pcm(path, stream, start=None, length=None):
    args = ["ffmpeg", "-nostdin", "-v", "error"]
    if start is not None:
        args += ["-ss", f"{start:.8f}"]
    args += ["-i", str(path)]
    if length is not None:
        args += ["-t", f"{length:.8f}"]
    args += ["-map", f"0:{stream}", "-ac", "1", "-ar", str(HZ), "-f", "f32le", "-"]
    return np.frombuffer(subprocess.check_output(args, timeout=180), dtype="<f4").copy()


def timeline_audio(folder):
    """Quick previews store audio in project time and pictures in recording time."""
    if (folder / "recording.json").exists():
        return folder / "voice.wav", 0
    return folder / "source.mp4", 1


def envelope(x):
    windows = x[: len(x) // 160 * 160].reshape(-1, 160)
    return 10 * np.log10(np.mean(windows**2, axis=1) + 1e-10)


def spans(mask):
    edges = np.flatnonzero(np.diff(np.r_[0, mask.astype(int), 0]))
    return edges.reshape(-1, 2)


def transcribe(signal, progress=None):
    rows = []
    # Keep overlapping windows for reviewing false starts, never splice words by ASR time.
    for offset in range(0, (len(signal) + HZ - 1) // HZ, 22):
        if progress:
            progress(offset * HZ, len(signal))
        clip = signal[offset * HZ : (offset + 26) * HZ]
        if len(clip) < HZ // 2:
            break
        for seg in asr.decode(clip):
            rows.append(
                {
                    "start": round(offset + seg["start"], 3),
                    "end": round(offset + seg["end"], 3),
                    "text": seg["text"].strip(),
                    "window": offset,
                }
            )
        if (offset + 26) * HZ >= len(signal):
            break
    return rows


def pause_words(signal, left, right):
    """Decode a short independent window so the model is less likely to collapse a restart."""
    start = max(0, int(left) - 3)
    words = asr.decode(signal[start * HZ : (int(right) + 10) * HZ], "words")
    return [(round(start + w["start"], 3), w["text"]) for w in words]
