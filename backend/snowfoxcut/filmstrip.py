"""Sparse, real video thumbnails shared between zoom levels."""

import json
import math
import subprocess
from pathlib import Path

from PIL import Image

from .library import LOCAL

WIDTH, HEIGHT, COLUMNS = 176, 99, 12


def strip(folder: Path):
    target = folder / "filmstrip.jpg"
    if target.exists():
        return target
    plan = json.loads((folder / "edit.json").read_bytes())
    # Exactly one tile per four seconds. Limit the final frame so it belongs to the source.
    duration = plan["frames"] / plan["fps"]
    count = math.ceil(duration / 4)
    data = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(folder / "source.mp4"),
            "-vf",
            f"fps=1/4:start_time=0:round=up,scale={WIDTH}:{HEIGHT}:flags=lanczos",
            "-an",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        timeout=240,
    )
    stride = WIDTH * HEIGHT * 3
    if len(data) < stride:
        raise ValueError("生成缩略图失败")
    sheet = Image.new("RGB", (COLUMNS * WIDTH, HEIGHT * math.ceil(count / COLUMNS)))
    for i in range(count):
        offset = min(i, len(data) // stride - 1) * stride
        thumb = Image.frombytes("RGB", (WIDTH, HEIGHT), data[offset : offset + stride])
        sheet.paste(thumb, ((i % COLUMNS) * WIDTH, (i // COLUMNS) * HEIGHT))
    tmp = folder / "filmstrip.part.jpg"
    sheet.save(tmp, quality=90)
    tmp.replace(target)
    return target


if __name__ == "__main__":
    for path in (LOCAL / "jobs").glob("*/edit.json"):
        print(strip(path.parent))
