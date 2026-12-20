"""Validated, machine-local preferences. A review uses one immutable snapshot."""

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import RLock

from . import environment, glossary
from .library import LOCAL, save

FILE = LOCAL / "preferences.json"
BASE = json.loads(Path(__file__).with_name("pacing.json").read_bytes())
PRESETS = {
    "screen": BASE,
    "speech": {**BASE, "clause": 0.1, "sentence": 0.4, "pause": 0.7, "leading": 0.1},
    "demo": {
        **BASE,
        "clause": 0.3,
        "sentence": 0.7,
        "pause": 1.2,
        "leading": 0.3,
        "trailing": 0.3,
    },
    "interview": {
        **BASE,
        "clause": 0.4,
        "sentence": 0.9,
        "pause": 1.6,
        "restart": 2.5,
        "paragraph": 5,
        "leading": 0.4,
        "trailing": 0.5,
    },
}
# Inclusive bounds and number of decimal places. Shared with the UI.
LIMITS = {
    **{k: (0.1, 3, 1) for k in ("clause", "sentence", "leading", "trailing")},
    "retake_extra_frames": (0, 15, 0),
    "retake_tight_extra_frames": (0, 15, 0),
    "pause": (0.3, 10, 2),
    "restart": (0.5, 10, 1),
    "paragraph": (1, 30, 1),
    "priority": (1, 60, 0),
    "audition": (1, 10, 1),
}
AGENT = {"provider": "codex", "model": "", "effort": ""}
EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent")
_snapshot = ContextVar("preferences", default=None)
_lock = RLock()


def validate_values(raw):
    if not isinstance(raw, dict) or raw.keys() != LIMITS.keys():
        raise ValueError("剪辑参数不完整")
    values = {}
    for k, (lo, hi, places) in LIMITS.items():
        n = raw[k]
        if type(n) not in (float, int) or not lo <= n <= hi or round(n, places) != n:
            raise ValueError("剪辑参数超出范围")
        values[k] = n if places else int(n)
    return values


def validate_agent(raw):
    if (
        not isinstance(raw, dict)
        or raw.get("provider") != "codex"
        or raw.get("effort") not in ("", *EFFORTS)
    ):
        raise ValueError("剪辑 Agent 配置无效")
    model = raw.get("model")
    if not isinstance(model, str) or (
        model and not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,95}", model)
    ):
        raise ValueError("模型名称无效")
    return {k: raw[k] for k in AGENT}


def validate(raw):
    custom = raw.get("custom")
    if not isinstance(custom, dict) or len(custom) > 30:
        raise ValueError("自定义预设无效")
    profiles = {}
    for name, values in custom.items():
        if (
            not isinstance(name, str)
            or not name
            or name.strip() != name
            or not name.isprintable()
            or len(name) > 40
            or name in PRESETS
            or name in {"__proto__", "constructor", "prototype"}
        ):
            raise ValueError("预设名称无效")
        profiles[name] = validate_values(values)
    active = raw.get("active")
    if not isinstance(active, str) or active not in {**PRESETS, **profiles}:
        raise ValueError("请选择剪辑预设")
    transcriber = raw.get("transcriber", "whisper")
    environment.repositories(transcriber)
    return {
        "transcriber": transcriber,
        "glossary": glossary.validate(raw.get("glossary", [])),
        "active": active,
        "custom": profiles,
        "agent": validate_agent(raw.get("agent")),
    }


def read():
    with _lock:
        if not FILE.exists():
            return {
                "active": "screen",
                "transcriber": environment.DEFAULT_TRANSCRIBER,
                "glossary": [],
                "custom": {},
                "agent": AGENT.copy(),
                "revision": 0,
            }
        data = json.loads(FILE.read_bytes())
        return {**validate(data), "revision": data["revision"]}


def update(raw):
    with _lock:
        current = read()
        if raw.get("revision") != current["revision"]:
            raise ValueError("设置已在其他窗口更新，请重新打开")
        data = {
            **validate(
                {
                    **raw,
                    "transcriber": raw.get("transcriber", current["transcriber"]),
                    "glossary": raw.get("glossary", current["glossary"]),
                }
            ),
            "revision": current["revision"] + 1,
        }
        if data["transcriber"] != current["transcriber"]:
            model = environment.catalog()[data["transcriber"]]
            if not model["installed"] or not model["runtime"]:
                raise ValueError("请先安装所选转写模型和运行环境")
        save(FILE, data)
        return data


def confirmed_review(request):
    """Resolve the confirmed preset once, without changing saved preferences."""
    if request.get("confirmed") is not True:
        raise ValueError("请先确认自动剪辑")
    config = read()
    if (
        type(request.get("settingsRevision")) is not int
        or request["settingsRevision"] != config["revision"]
    ):
        raise ValueError("设置已在其他窗口更新，请重新打开")
    name = request.get("preset")
    if not isinstance(name, str) or (
        name not in PRESETS and name not in config["custom"]
    ):
        raise ValueError("请选择剪辑预设")
    return {**config, "active": name}


@contextmanager
def using(data):
    token = _snapshot.set(data)
    try:
        yield
    finally:
        _snapshot.reset(token)


def current():
    return _snapshot.get() or read()


def values(config=None):
    data = config or current()
    return {**PRESETS, **data["custom"]}[data["active"]].copy()


def detection(profile=None):
    source = values() if profile is None else profile
    return {k: v for k, v in source.items() if k not in ("priority", "audition")}
