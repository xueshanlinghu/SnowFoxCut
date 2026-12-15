"""Serve only completed byte ranges while a project is being decoded."""

import subprocess
import threading
import wave
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from .media import HZ, envelope

RATE = 44100
HEADER = 44
CHUNK = 128 * 1024
_readers = {}
_guard = threading.Lock()


def slices(parts, stride):
    """Group source sample intervals while preserving destination positions."""
    sources = {}
    for i, part in enumerate(parts):
        a = part["offset"] * stride
        size = part["frames"] * stride
        dest = HEADER + part["at"] * stride
        sources.setdefault(part["path"], []).append((a, a + size, dest, i))
    return sources


class Stream:
    def __init__(self, path, plan):
        self.path = path
        self.size = HEADER + plan["frames"] * (RATE // plan["fps"]) * 2
        self.condition = threading.Condition()
        self.available = 0
        self.done = False

    def progress(self, n):
        with self.condition:
            self.available = n
            self.condition.notify_all()

    def read(self, offset, count):
        with self.condition:
            if not self.condition.wait_for(
                lambda: self.available > offset or self.done, timeout=30
            ):
                return b""
            if self.available <= offset:
                return b""
            with self.path.open("rb") as f:
                f.seek(offset)
                return f.read(min(count, self.available - offset))

    def write(self, plan, feed):
        stride = 2 * (RATE // plan["fps"])
        parts = plan["parts"]
        written = [0] * len(parts)
        first = 0
        # Write each decoded block to all referenced clips, including later
        # repeats. Only a gap-free prefix may be consumed by a player.
        with self.path.open("wb") as f, wave.open(f, "wb") as out:
            out.setparams(
                (1, 2, RATE, plan["frames"] * stride // 2, "NONE", "not compressed")
            )
            out.writeframesraw(b"")
            if f.tell() != HEADER:
                raise ValueError("预览音轨与工程长度不符")
            for src, spans in slices(parts, stride).items():
                active = sorted(spans)
                offset = 0
                args = [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-i",
                    src,
                    "-map",
                    "0:a:0",
                    "-ac",
                    "1",
                    "-ar",
                    str(RATE),
                    "-f",
                    "s16le",
                    "pipe:1",
                ]
                with subprocess.Popen(
                    args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
                ) as child:
                    timeout = threading.Timer(180, child.kill)
                    timeout.daemon = True
                    timeout.start()
                    try:
                        while buf := child.stdout.read(CHUNK):
                            stop = offset + len(buf)
                            for a, b, dest, index in active:
                                if a >= stop:
                                    break
                                lo, hi = max(a, offset), min(b, stop)
                                if hi <= lo:
                                    continue
                                f.seek(dest + lo - a)
                                out.writeframesraw(buf[lo - offset : hi - offset])
                                written[index] += hi - lo
                            offset = stop
                            active = [x for x in active if x[1] > stop]
                            while (
                                first < len(parts)
                                and written[first] == parts[first]["frames"] * stride
                            ):
                                first += 1
                            available = (
                                self.size
                                if first == len(parts)
                                else HEADER
                                + parts[first]["at"] * stride
                                + written[first]
                            )
                            if available > self.available:
                                f.flush()
                                self.progress(available)
                                feed(available)
                        if child.wait(timeout=10):
                            raise ValueError("预览准备失败，请检查录屏文件和可用空间。")
                    finally:
                        timeout.cancel()
                        if child.poll() is None:
                            child.kill()
                for a, b, dest, index in active:
                    missing = b - a - written[index]
                    if missing >= stride:
                        raise ValueError("预览音轨与工程长度不符")
                    f.seek(dest + written[index])
                    out.writeframesraw(bytes(missing))
                    written[index] += missing
        if self.path.stat().st_size != self.size:
            raise ValueError("预览音轨与工程长度不符")
        self.progress(self.size)


@contextmanager
def resample(stream, tmp):
    """Feed contiguous samples in timeline order. File output prevents pipe deadlock."""
    output = Path(tmp) / "levels.f32"
    args = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-f",
        "s16le",
        "-ar",
        str(RATE),
        "-ac",
        "1",
        "-i",
        "pipe:0",
        "-ar",
        str(HZ),
        "-f",
        "f32le",
        str(output),
    ]
    with subprocess.Popen(
        args, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as child:
        offset = HEADER

        def feed(end):
            nonlocal offset
            if offset >= end:
                return
            with stream.path.open("rb") as src:
                src.seek(offset)
                while offset < end:
                    block = src.read(min(CHUNK, end - offset))
                    if not block:
                        raise ValueError("预览音轨与工程长度不符")
                    child.stdin.write(block)
                    offset += len(block)

        try:
            yield feed
            feed(stream.size)
            child.stdin.close()
            if child.wait(timeout=30):
                raise ValueError("预览音轨与工程长度不符")
        finally:
            if child.poll() is None:
                child.kill()


def levels(path, plan):
    audio = np.memmap(path, mode="r", dtype="<f4")
    if abs(len(audio) / HZ - plan["frames"] / plan["fps"]) > 0.08:
        raise ValueError("预览长度与工程不一致")
    result = []
    step = HZ * 60
    for i in range(0, len(audio), step):
        result.extend(envelope(audio[i : i + step]).round().astype(int).tolist())
    return result


def current(folder):
    with _guard:
        return _readers.get(folder.resolve())


def publish(folder, tmp, plan, check):
    """Rename only after validating all samples. Active readers follow the rename."""
    key = folder.resolve()
    stream = Stream(Path(tmp) / "voice.wav", plan)
    with _guard:
        _readers[key] = stream
    try:
        with resample(stream, tmp) as feed:
            stream.write(plan, feed)
        check()
        with stream.condition:
            stream.path = stream.path.replace(folder / "voice.wav")
        return levels(Path(tmp) / "levels.f32", plan)
    finally:
        with stream.condition:
            if stream.path.parent != folder:
                stream.available = 0
            stream.done = True
            stream.condition.notify_all()
        with _guard:
            _readers.pop(key, None)
