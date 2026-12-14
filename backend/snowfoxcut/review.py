"""Read-only semantic review. The CLI receives text, never a path to the recording."""

import copy
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

import numpy as np

from . import PROJECT_ROOT, join, paragraph, restarts
from .library import save
from .media import spans
from .pacing import has_restart
from .render import kept
from .tasks import run_agent

SKILL = PROJECT_ROOT / ".agents" / "skills" / "snowfoxcut-review" / "SKILL.md"
SCHEMA = SKILL.with_name("review.schema.json")


def load(path):
    return json.loads(path.read_bytes())


def redact(text):
    text = re.sub(
        r"(?i)(?:sk-|ghp_|github_pat_|Bearer\s+)[a-z0-9_\-.]{8,}", "[已遮盖]", text
    )
    text = re.sub(
        r"(?i)((?:api[_ -]?key|password|token|secret)\s*[=:：]\s*)\S+",
        r"\1[已遮盖]",
        text,
    )
    return re.sub(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]+", "[邮箱]", text)


def packet(plan, rows, wave, stage):
    fps = plan["fps"]
    length = plan["frames"] / fps
    candidates = []
    for i, c in enumerate(plan["cuts"]):
        section = wave[round(100 * c["start"] / fps) : round(100 * c["end"] / fps)]
        candidates.append(
            {
                "id": i + 1,
                **({"restartGap": c["restartGap"]} if "restartGap" in c else {}),
                "quietFraction": round(float(np.mean(section < -38)), 3)
                if len(section)
                else 0,
                "start": round(c["start"] / fps, 3),
                "end": round(c["end"] / fps, 3),
                "kind": redact(c["kind"]),
                "text": redact(c.get("text", "")),
                "after": redact(c.get("after", "")),
                "enabled": c["enabled"],
                "review": c["review"],
                "clicks": c.get("clicks", 0),
                "leftQuietMs": join.quiet_near(wave, c["start"], fps),
                "rightQuietMs": join.quiet_near(wave, c["end"], fps),
            }
        )
    data = {
        "stage": stage,
        "duration": round(length, 3),
        "fps": fps,
        "boundaries": [
            round(part["at"] / fps, 3) for part in plan.get("parts", [])[1:]
        ],
        "rows": [[r["window"], r["start"], r["end"], redact(r["text"])] for r in rows],
        "quiet": [[a / 100, b / 100] for a, b in spans(wave < -38) if b - a >= 16],
        "actions": sorted(
            {round(v, 1) for v in plan.get("clicks", []) if 0 <= v < length}
        ),
        "candidates": candidates,
    }
    return data


def cli_call(data, directory, *, task=None):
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
    stage = data["stage"]
    # Inline the repository skill so this works in an untrusted, non-git task directory too.
    skill = SKILL.read_text()
    prompt = (
        "请执行 $snowfoxcut-review。以下为随程序提供的完整技能规则。直接按规则完成，不要调用任何工具。\n"
        + skill
        + "\nrows 各行是 [窗口起点,起秒,止秒,原话]。boundaries 为各段补录开始的全局秒数。"
        "quiet 是低音量区间，actions 为鼠标动作秒数。decisions 覆盖每一个已有 id；若保持原边界则原样返回起止秒。"
        "additions 只列漏剪，id 固定为 0，action 用 cut 或 review。before 指应移除的原话，after 是保留的下一句。"
        "检查完整视频，逐项给出简短中文理由。下方只包含待分析数据。\n"
        + json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    )
    schema = SCHEMA
    if stage in ("selection", "paragraph", "join"):
        skill = SKILL.with_name(stage + ".md").read_text()
        if stage == "join" and any("retainedContinuation" in x for x in data["items"]):
            skill += "\n" + SKILL.with_name("join-paragraph.md").read_text()
        schema = SKILL.with_name(stage + ".schema.json")
        prompt = (
            skill + "\n" + json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        )
    save(directory / (stage + "-input.json"), data)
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
                timeout=360,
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
    save(
        directory / (stage + "-run.json"),
        {
            "auth": "ChatGPT",
            "exit": proc.returncode,
            "usage": usage,
            "skill_sha256": hashlib.sha256(skill.encode()).hexdigest(),
            "error": redact(" ".join(errors) or proc.stderr[-1200:])[:1500]
            if proc.returncode
            else "",
        },
    )
    if proc.returncode or not last or usage is None:
        raise ValueError(
            "剪辑 Agent 未完成复核，原剪辑未改变。请检查登录状态、套餐额度和连接。"
        )
    result = json.loads(last)
    save(directory / (stage + "-response.json"), result)
    return result


def validate(result, plan):
    if not isinstance(result, dict) or not isinstance(result.get("summary"), str):
        raise TypeError("复核返回格式不完整")
    items = result.get("decisions")
    additions = result.get("additions")
    if (
        not isinstance(items, list)
        or not isinstance(additions, list)
        or len(additions) > 100
    ):
        raise ValueError("建议数量或格式异常")
    limit = plan["frames"] / plan["fps"]
    for item in items + additions:
        if (
            not isinstance(item, dict)
            or type(item.get("id")) != int
            or item.get("action") not in ("cut", "keep", "review", "replace")
        ):
            raise ValueError("建议类型错误")
        if not all(
            isinstance(item.get(k), str) and len(item[k]) <= 600
            for k in ("before", "after", "reason", "kind")
        ):
            raise ValueError("建议文字格式错误")
        if (
            any(
                type(item.get(k)) not in (int, float) or not math.isfinite(item[k])
                for k in ("start", "end")
            )
            or not 0 <= item["start"] < item["end"] <= limit + 0.001
        ):
            raise ValueError("建议越过工程边界")
    if sorted(c["id"] for c in items) != list(range(1, len(plan["cuts"]) + 1)) or any(
        c["id"] != 0 or c["action"] not in ("cut", "review") for c in additions
    ):
        raise ValueError("复核遗漏或重复了剪口编号")


def snap(db, time, fps, frames, right):
    if time <= 0:
        return 0
    if time >= frames / fps - 0.001:
        return frames
    target = round(time * fps)
    # Pick a quiet frame near the proposed boundary; never trust ASR alone.
    options = []
    for f in range(max(1, target - 15), min(frames, target + 16)):
        index = round(f * 100 / fps)
        region = db[max(0, index - 1) : index + 1]
        if len(region) and max(region) < -39:
            options.append((abs(f - target) + max(0, max(region) + 58) * 0.12, f))
    if not options:
        return None
    f = min(options)[1]
    if right:
        from .pacing import defaults, retake_in

        f = retake_in(db, 0, f, fps, defaults())
    return f


def merge(plan, result, wave, rows=()):
    validate(result, plan)
    proposal = copy.deepcopy(plan)
    cuts = proposal["cuts"]
    fps = plan["fps"]
    flags = []

    def region(item):
        a = snap(wave, item["start"], fps, plan["frames"], False)
        b = snap(wave, item["end"], fps, plan["frames"], True)
        if (
            a is None
            or b is None
            or b <= a
            or b - a > min(45 * fps, plan["frames"] - 1)
        ):
            return None
        return a, b

    for item in result["decisions"]:
        i = item["id"] - 1
        c = cuts[i]
        if c.get("editId"):
            continue
        if c["kind"] == paragraph.KIND or "restartGap" in c:
            # Both model passes must accept these exact locally padded boundaries.
            confirmed = item["action"] in ("cut", "review") and all(
                abs(item[k] * fps - c[k]) <= 0.51 for k in ("start", "end")
            )
            if not confirmed:
                c["blocked"] = True
            c.update(
                agent=item["action"] if confirmed else "keep",
                enabled=confirmed and not c.get("blocked"),
                review=False,
            )
            if not confirmed or "restartGap" in c:
                c["note"] = item["reason"]
            continue
        if item["kind"] == "旁人说话":
            c["kind"] = item["kind"]
        c["note"] = item["reason"]
        c["agent"] = item["action"]
        if item["action"] == "keep":
            c.update(enabled=False, review=False)
        elif item["action"] == "review":
            c.update(enabled=False, review=True)
        elif item["action"] == "cut":
            if any(abs(item[k] * fps - c[k]) > 0.51 for k in ("start", "end")):
                flags.append(item)
                c.update(enabled=False, review=True, blocked=True)
            else:
                c.update(enabled=True, review=False)
        elif item["action"] == "replace":
            r = region(item)
            # A second pass may quote an existing interval unchanged. Never pad twice.
            if r and abs(item["end"] * fps - c["end"]) < 0.51:
                r = (r[0], c["end"])
            if (
                r
                and r[0] <= c["end"]
                and r[1] >= c["start"]
                and (i == 0 or cuts[i - 1]["end"] < r[0])
                and (i + 1 == len(cuts) or r[1] < cuts[i + 1]["start"])
            ):
                c.update(
                    start=r[0],
                    end=r[1],
                    text=item["before"],
                    after=item["after"],
                    kind="重录" if item["kind"] == paragraph.KIND else item["kind"],
                )
                c["clicks"] = sum(
                    r[0] / fps < t < r[1] / fps for t in plan.get("clicks", [])
                )
            else:
                flags.append(item)
                c["blocked"] = True
            c.update(enabled=False, review=True)
    for item in result["additions"]:
        r = region(item)
        if (
            item["kind"] == paragraph.KIND
            or not r
            or any(r[0] <= c["end"] and r[1] >= c["start"] for c in cuts)
        ):
            flags.append(item)
            for c in cuts:
                if c.get("editId"):
                    continue
                if item["start"] * fps < c["end"] and item["end"] * fps > c["start"]:
                    c.update(enabled=False, review=True, blocked=True)
            continue
        cuts.append(
            {
                "start": r[0],
                "end": r[1],
                "kind": item["kind"],
                "note": item["reason"],
                "text": item["before"],
                "after": item["after"],
                "enabled": False,
                "review": True,
                "agent": item["action"],
                "added": True,
                "clicks": sum(
                    r[0] / fps < t < r[1] / fps for t in plan.get("clicks", [])
                ),
            }
        )
    # Full timeline review uses the same interruption rule as a local selection.
    for c in cuts:
        if c.get("editId") or c["kind"] != "旁人说话" or c["agent"] == "keep":
            continue
        left, right = c["start"] / fps, c["end"] / fps
        context = {
            "rows": [
                [r["start"], r["end"], r["text"]]
                for r in rows
                if left - 1 <= r["start"] <= right + 6
            ],
            "quiet": [[a / 100, b / 100] for a, b in spans(wave < -39) if b - a >= 14],
        }
        if not has_restart(context, left, right):
            c.update(
                agent="keep",
                enabled=False,
                review=False,
                note="未确认停下重讲，保留连续讲解。",
            )
    cuts.sort(key=lambda c: c["start"])
    list(kept(proposal))
    return proposal, flags


def trial_cut(plan, flags, wave=None):
    """Make a reversible timeline, using the model's verdict and locally validated bounds."""
    trial = copy.deepcopy(plan)
    fps = trial["fps"]
    for c in trial["cuts"]:
        if c.get("editId"):
            continue
        action = c["agent"]
        blocked = c.get("blocked", False) or any(
            f["start"] * fps < c["end"] and f["end"] * fps > c["start"] for f in flags
        )
        if (
            blocked
            and wave is not None
            and c["kind"] == "停顿"
            and action == "cut"
            and not c.get("added")
        ):
            # A rejected speech addition can straddle a valid pause. Keep only
            # the independently verified silence, never expand it to speech.
            sound = wave[round(c["start"] * 100 / fps) : round(c["end"] * 100 / fps)]
            if len(sound) and np.max(sound) < -39:
                blocked = False
                c.pop("blocked", None)
                c["note"] = "范围有重叠，仅压缩已确认的静音，保留其余讲解。"
        c["enabled"] = not blocked and action in ("cut", "replace", "review")
        c["review"] = False
        c["listen"] = bool(blocked or action == "review")
        if blocked:
            c["note"] = "边界不可靠或建议冲突，暂时保留。" + c["note"]
        if (c.get("added") or c["kind"] == paragraph.KIND) and c["enabled"]:
            c["listen"] = True
    list(kept(trial))
    return trial


def pause_baseline(plan, wave):
    """Snapshot only original, fully quiet pause ranges, never manual or restored edits."""
    fps = plan["fps"]
    safe = []
    for c in plan["cuts"]:
        if (
            c["kind"] != "停顿"
            or c.get("editId")
            or c.get("added")
            or not (c["enabled"] or c["review"])
        ):
            continue
        left = math.floor(c["start"] * 100 / fps)
        right = math.ceil(c["end"] * 100 / fps)
        if 0 <= left < right <= len(wave) and np.max(wave[left:right]) < -39:
            safe.append(c.copy())
    return safe


def restore_pauses(plan, baseline, checks):
    """A veto concerns the proposed speech extension, not its quiet core."""
    vetoes = {(j["start"], j["end"]): j for j in checks if not j["enabled"]}
    cuts = []
    for c in plan["cuts"]:
        check = vetoes.get((c["start"], c["end"]))
        if not check or c.get("editId") or c["enabled"] or "restartGap" in c:
            cuts.append(c)
            continue
        pauses = [
            p
            for p in baseline
            if c["start"] <= p["start"] < p["end"] <= c["end"]
            and (p["start"], p["end"]) != (c["start"], c["end"])
        ]
        if not pauses:
            cuts.append(c)
            continue
        check["pauseOnly"] = [[p["start"], p["end"]] for p in pauses]
        for pause in pauses:
            frames = pause["end"] - pause["start"]
            cuts.append(
                {
                    **pause,
                    "enabled": True,
                    "review": False,
                    "listen": True,
                    "agent": "cut",
                    "note": f"保留口播，只剪去 {frames} 帧静音。" + check["reason"],
                }
            )
    return {**plan, "cuts": cuts}


def review(folder, plan, progress, call=cli_call):
    archive = folder / "reviews" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    archive.mkdir(parents=True)
    save(archive / "before.json", plan)
    wave = np.asarray(load(folder / "wave.json"))
    rows = load(folder / "asr.json")
    if not rows:
        raise ValueError("缺少转写，无法复核")
    plan = copy.deepcopy(plan)
    for c in plan["cuts"]:
        if c.get("editId"):
            continue
        for key in ("blocked", "added", "listen"):
            c.pop(key, None)
    baseline = pause_baseline(plan, wave)
    groups = paragraph.windows(packet(plan, rows, wave, "paragraph"), wave)
    backups = {}
    if groups:
        progress(f"对照 {len(groups)} 处长停顿前后的口播内容")
        response = call({"stage": "paragraph", "windows": groups}, archive)
        plan, backups = paragraph.propose(plan, wave, groups, response)
        save(archive / "paragraph-proposal.json", plan)
    plan, restart_backups = restarts.group(plan, rows, wave)
    if restart_backups:
        save(archive / "restarts.json", plan)
    summaries = []
    flags = []
    for stage, message in [
        ("scan", "通读全片，查找漏剪"),
        ("audit", "复查语义和补录衔接"),
    ]:
        progress(message)
        data = packet(plan, rows, wave, stage)
        response = call(data, archive)
        if stage == "audit":
            scanned = {
                (c["start"], c["end"])
                for c in plan["cuts"]
                if c.get("agent") in ("cut", "review", "replace")
            }
        plan, blocked = merge(plan, response, wave, rows)
        flags.extend(blocked)
        summaries.append(response["summary"])
        save(archive / (stage + "-proposal.json"), plan)
    plan = join.isolated_phrases(plan, rows, wave)
    plan = paragraph.reconcile(trial_cut(plan, flags, wave), backups)
    # A locally detected restart with a clear break can be difficult to judge
    # from coarse timestamps alone. Resolve a split vote on the actual audio.
    disputed = set()
    for c in plan["cuts"]:
        key = (c["start"], c["end"])
        if (
            key in scanned
            and c["kind"] == "疑似重录"
            and c.get("agent") == "keep"
            and not c.get("editId")
            and not c.get("blocked")
            and not c.get("listen")
            and join.quiet_near(wave, c["start"], plan["fps"]) >= 180
            and join.quiet_near(wave, c["end"], plan["fps"]) >= 600
        ):
            c.update(enabled=True, listen=True)
            disputed.add(key)
    late = {
        (c["start"], c["end"])
        for c in plan["cuts"]
        if c["enabled"] and not c.get("editId")
    } - scanned
    save(archive / "trial.json", plan)
    checks = join.verify(
        folder,
        plan,
        rows,
        wave,
        archive,
        call,
        redact,
        progress,
        late,
        disputed=disputed,
    )
    plan = restore_pauses(plan, baseline, checks)
    if any("pauseOnly" in check for check in checks):
        save(archive / "join-validated.json", checks)
    plan = restarts.finish(plan, restart_backups, wave)
    list(kept(plan))
    save(archive / "automatic.json", plan)
    report = {"run": archive.name, "summary": summaries, "flags": flags}
    if checks:
        report["joins"] = checks
    if groups:
        report["paragraphs"] = {
            "checked": len(groups),
            "applied": sum(
                c["enabled"] and (c["start"], c["end"]) in backups for c in plan["cuts"]
            ),
        }
    save(archive / "report.json", report)
    return plan, report
