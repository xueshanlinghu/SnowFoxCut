"""The only CLI adapter. No user-supplied commands or API keys."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .settings import EFFORTS, validate_agent
from .tasks import run_agent


def models():
    cache = (
        Path(os.getenv("CODEX_HOME") or Path.home() / ".codex") / "models_cache.json"
    )
    try:
        rows = json.loads(cache.read_bytes())["models"]
        return {
            m["slug"]: [
                v["effort"]
                for v in m.get("supported_reasoning_levels", [])
                if v.get("effort") in EFFORTS
            ]
            for m in rows
            if m.get("visibility") == "list"
            and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}", m["slug"])
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def connection():
    exe = shutil.which("codex") or str(Path.home() / ".local/bin/codex")
    if not Path(exe).is_file():
        raise ValueError("未找到剪辑 Agent，请检查本机安装。")
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        in (
            "HOME",
            "USER",
            "LOGNAME",
            "PATH",
            "LANG",
            "LC_ALL",
            "TMPDIR",
            "CODEX_HOME",
            "HTTPS_PROXY",
            "HTTP_PROXY",
            "NO_PROXY",
            "ALL_PROXY",
            "SSL_CERT_FILE",
            "NODE_EXTRA_CA_CERTS",
        )
    }
    env["PATH"] = str(Path(exe).parent) + os.pathsep + env.get("PATH", "")
    status = subprocess.run(
        [exe, "login", "status"],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if (
        status.returncode
        or "using chatgpt" not in (status.stdout + status.stderr).lower()
    ):
        raise ValueError("请先登录本机剪辑 Agent。")
    return exe, env


def invoke(config, prompt, schema, directory=None, *, task=None, timeout=360):
    config = validate_agent(config)
    exe, env = connection()
    args = []
    if config["model"]:
        args.extend(["--model", config["model"]])
    if config["effort"]:
        args.extend(["-c", "model_reasoning_effort=" + json.dumps(config["effort"])])
    with tempfile.TemporaryDirectory(dir=directory) as cwd:
        cmd = [
            exe,
            "exec",
            "--ignore-user-config",
            "--skip-git-repo-check",
            "--ephemeral",
            "--sandbox",
            "read-only",
            "--disable",
            "shell_tool",
            "--disable",
            "multi_agent",
            "--disable",
            "apps",
            "--disable",
            "plugins",
            "-c",
            'web_search="disabled"',
            *args,
            "--json",
            "--output-schema",
            str(schema),
            "-",
        ]
        try:
            proc = run_agent(
                task,
                cmd,
                cwd=cwd,
                input=prompt,
                text=True,
                encoding="utf-8",
                env=env,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise ValueError("剪辑 Agent 复核超时，原剪辑未改变。") from exc
    last = None
    usage = None
    errors = []
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "turn.completed":
            usage = event.get("usage", {})
        if event.get("type") in ("turn.failed", "error"):
            errors.append(str(event.get("message") or event.get("error")))
        item = event.get("item", {})
        if item.get("type") == "agent_message":
            last = item.get("text")
    return proc, last, usage, errors


def test(config):
    # Deliberately no project, transcript, settings or file paths in the prompt.
    with tempfile.TemporaryDirectory() as tmp:
        schema = Path(tmp) / "ping.json"
        schema.write_text(
            json.dumps(
                {
                    "type": "object",
                    "properties": {"ok": {"type": "boolean"}},
                    "required": ["ok"],
                    "additionalProperties": False,
                }
            )
        )
        proc, last, usage, _ = invoke(
            config, 'Return {"ok":true}. Do not use tools.', schema, timeout=60
        )
    if (
        proc.returncode
        or not last
        or not isinstance(usage, dict)
        or json.loads(last) != {"ok": True}
    ):
        raise ValueError("连接测试失败，请检查模型、推理强度或账号额度")
    return usage
