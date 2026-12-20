"""Local dependency health checks and explicit, offline-safe model management."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

MODEL = "mlx-community/whisper-large-v3-turbo"
DEFAULT_TRANSCRIBER = "qwen-large"
ALIGNER = "Qwen/Qwen3-ForcedAligner-0.6B"
MODELS = {
    "whisper": MODEL,
    "qwen-small": "Qwen/Qwen3-ASR-0.6B",
    "qwen-large": "Qwen/Qwen3-ASR-1.7B",
}


def repositories(key):
    if not isinstance(key, str) or key not in MODELS:
        raise ValueError("请选择有效的转写模型")
    return [MODELS[key]] if key == "whisper" else [MODELS[key], ALIGNER]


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


def _weights(path, repo):
    if repo == MODEL:
        return [path / "weights.safetensors"]
    index = path / "model.safetensors.index.json"
    if not index.exists():
        return [path / "model.safetensors"]
    names = set(json.loads(index.read_bytes())["weight_map"].values())
    if not names or any(
        Path(n).name != n or not n.endswith(".safetensors") for n in names
    ):
        raise ValueError("转写模型索引不完整")
    return [path / name for name in sorted(names)]


def find_model(repo=MODEL):
    snapshots = cache_root() / ("models--" + repo.replace("/", "--")) / "snapshots"
    for p in sorted(snapshots.glob("*"), key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            config = json.loads((p / "config.json").read_bytes())
            if repo == MODEL and not config.get("n_audio_ctx"):
                continue
            if repo != MODEL and (
                not config.get("model_type")
                or any(
                    not (p / name).stat().st_size
                    for name in ("vocab.json", "merges.txt", "tokenizer_config.json")
                )
            ):
                continue
            for weights in _weights(p, repo):
                info = weights.stat()
                if not _complete(weights, info.st_size, info.st_mtime_ns):
                    break
            else:
                return p
        except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
            continue
    return None


def require_model(repo=MODEL):
    model = find_model(repo)
    if not model:
        raise ValueError("缺少本地转写模型")
    return model


def catalog():
    result = {}
    for key in MODELS:
        files = [(repo, find_model(repo)) for repo in repositories(key)]
        result[key] = {
            "installed": all(folder for _, folder in files),
            "bytes": sum(
                file.stat().st_size
                for repo, folder in files
                if folder
                for file in _weights(folder, repo)
            ),
            "name": MODELS[key].split("/")[-1],
            "runtime": importlib.util.find_spec(
                "mlx_whisper" if key == "whisper" else "mlx_qwen3_asr"
            )
            is not None,
        }
    return result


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
    from . import codex, settings

    cli = version("codex", "--version")
    signed = False
    if cli:
        try:
            codex.connection()
            signed = True
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    options = catalog()
    selected = settings.current().get("transcriber", "whisper")
    for key, module in [("whisper", "mlx_whisper"), ("qwen-small", "mlx_qwen3_asr")]:
        try:
            available = (
                options[key]["runtime"]
                and subprocess.run(
                    [sys.executable, "-c", "import " + module],
                    timeout=30,
                    capture_output=True,
                    check=False,
                ).returncode
                == 0
            )
        except (OSError, subprocess.SubprocessError):
            available = False
        options[key]["runtime"] = available
    options["qwen-large"]["runtime"] = options["qwen-small"]["runtime"]
    info = options[selected]
    return {
        "cli": cli,
        "signed": signed,
        "ffmpeg": version("ffmpeg", "-version"),
        "ffprobe": version("ffprobe", "-version"),
        "runtime": info["runtime"],
        "model": MODELS[selected],
        "installed": info["installed"],
        "bytes": info["bytes"],
        "models": codex.models(),
        "transcribers": options,
    }


def download(task, key="whisper"):
    repos = repositories(key)
    task.report("download", name=MODELS[key])
    env = os.environ.copy()
    env.pop("HF_HUB_OFFLINE", None)
    env["HF_HUB_CACHE"] = str(cache_root())
    env.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "120")
    env.setdefault("HF_HUB_DISABLE_XET", "1")
    repair = all(find_model(repo) for repo in repos)
    for repo in repos:
        if not repair and find_model(repo):
            continue
        task.report("download", name=repo)
        cmd = [
            sys.executable,
            "-c",
            (
                "from huggingface_hub import snapshot_download; import sys; "
                "snapshot_download(sys.argv[1], allow_patterns=['*.json','*.txt','*.safetensors'], "
                "force_download=sys.argv[2]=='repair', max_workers=4)"
            ),
            repo,
            "repair" if repair else "install",
        ]
        with task.process(
            cmd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as child:
            if child.wait() or not find_model(repo):
                raise ValueError("转写模型下载失败，请检查网络和可用空间")
    return {"name": MODELS[key]}
