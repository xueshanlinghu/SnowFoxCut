"""Local dependency health checks and explicit, offline-safe model management."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

from . import codex

MODEL = "mlx-community/whisper-large-v3-turbo"


def cache_root():
    home = Path(
        os.environ.get("HF_HOME")
        or Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        / "huggingface"
    )
    return Path(
        os.environ.get("HF_HUB_CACHE")
        or os.environ.get("HUGGINGFACE_HUB_CACHE")
        or home / "hub"
    ).expanduser()


@lru_cache(maxsize=8)
def _complete(weights, size, mtime):
    # Recheck when replaced, without rereading the header at every pause.
    with weights.open("rb") as f:
        n = int.from_bytes(f.read(8), "little")
        if not 0 < n < min(size, 16_000_000):
            return False
        data = json.loads(f.read(n))
    end = max(v["data_offsets"][1] for k, v in data.items() if k != "__metadata__")
    return end + 8 + n == size


def find_model():
    snapshots = cache_root() / ("models--" + MODEL.replace("/", "--")) / "snapshots"
    for p in sorted(snapshots.glob("*"), key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            weights = p / "weights.safetensors"
            info = weights.stat()
            if _complete(weights, info.st_size, info.st_mtime_ns) and json.loads(
                (p / "config.json").read_bytes()
            ).get("n_audio_ctx"):
                return p
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
            continue
    return None


def require_model():
    model = find_model()
    if not model:
        raise ValueError("缺少本地转写模型")
    return model


def version(name, flag):
    exe = shutil.which(name)
    if not exe and name == "codex":
        exe = str(Path.home() / ".local/bin/codex")
    if not exe:
        return ""
    try:
        result = subprocess.run(
            [exe, flag], timeout=6, capture_output=True, text=True, check=True
        )
        return result.stdout.splitlines()[0].split(" Copyright")[0][:80]
    except (OSError, subprocess.SubprocessError, IndexError):
        return ""


def inspect():
    cli = version("codex", "--version")
    signed = False
    if cli:
        try:
            codex.connection()
            signed = True
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    runtime = False
    if importlib.util.find_spec("mlx_whisper"):
        try:
            runtime = (
                subprocess.run(
                    [sys.executable, "-c", "import mlx_whisper"],
                    timeout=30,
                    capture_output=True,
                    check=False,
                ).returncode
                == 0
            )
        except (OSError, subprocess.SubprocessError):
            pass
    model = find_model()
    return {
        "cli": cli,
        "signed": signed,
        "ffmpeg": version("ffmpeg", "-version"),
        "ffprobe": version("ffprobe", "-version"),
        "runtime": runtime,
        "model": MODEL,
        "installed": bool(model),
        "bytes": (model / "weights.safetensors").stat().st_size if model else 0,
        "models": codex.models(),
    }


def download(task):
    task.report("download", name=MODEL)
    env = os.environ.copy()
    env.pop("HF_HUB_OFFLINE", None)
    env["HF_HUB_CACHE"] = str(cache_root())
    cmd = [
        sys.executable,
        "-c",
        (
            "from huggingface_hub import snapshot_download; import sys; "
            "snapshot_download(sys.argv[1], allow_patterns=['config.json','weights.safetensors'], "
            "force_download=sys.argv[2]=='repair')"
        ),
        MODEL,
        "repair" if find_model() else "install",
    ]
    with task.process(
        cmd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as child:
        if child.wait() or not find_model():
            raise ValueError("转写模型下载失败，请检查网络和可用空间")
    return {"name": MODEL}
