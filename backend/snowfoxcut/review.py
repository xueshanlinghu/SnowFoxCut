"""Read-only semantic review. The CLI receives text, never a path to the recording."""

import copy
import hashlib
import json
import math
import re
from datetime import datetime

import numpy as np

from . import (
    PROJECT_ROOT,
    asr,
    codex,
    join,
    openings,
    paragraph,
    pauses,
    repair,
    restarts,
    retake_cues,
    settings,
    takes,
)
from .detect import normalize
from .library import save
from .media import pcm, spans, timeline_audio
from .pacing import has_restart
from .protection import ensure_preserved, inserts, locked, preserve_inserts
from .render import kept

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
                "locked": locked(c),
                **takes.evidence(c, plan, rows, redact),
                **retake_cues.evidence(c, redact),
                **({"abandonedLead": True} if "leadFor" in c else {}),
                **(
                    {"priorEnding": redact(c["priorEnding"])}
                    if c.get("priorEnding")
                    else {}
                ),
                **({"restartGap": c["restartGap"]} if "restartGap" in c else {}),
                **({"opening": c["opening"]} if "opening" in c else {}),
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
    if protected := inserts(plan):
        data["keepInserts"] = [[a / fps, b / fps] for a, b in protected]
    return data


def cli_call(data, directory, *, task=None):
    stage = data["stage"]
    # Inline the repository skill so this works in an untrusted, non-git task directory too.
    skill = SKILL.read_text()
    prompt = (
        "请执行 $snowfoxcut-review。以下为随程序提供的完整技能规则。直接按规则完成，不要调用任何工具。\n"
        + skill
        + "\nrows 各行是 [窗口起点,起秒,止秒,原话]。boundaries 为各段补录开始的全局秒数。"
        "quiet 是低音量区间，actions 为鼠标动作秒数。decisions 覆盖每一个已有 id；若保持原边界则原样返回起止秒。"
        "additions 只列漏剪，id 固定为 0，action 用 cut 或 review。before 指应移除的原话，after 是保留的下一句。"
        "locked 为 true 表示已由用户确认，保留其当前状态和边界，仍返回对应 id，禁止新增与其重叠的剪口。\n"
        "检查完整视频，逐项给出简短中文理由。下方只包含待分析数据。\n"
        + json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    )
    if data.get("keepInserts"):
        prompt = (
            "keepInserts 中的时间段是已编排好的插入视频，必须完整保留，禁止跨越这些区间提议剪口。\n"
            + prompt
        )
    schema = SCHEMA
    if stage in ("selection", "paragraph", "join", "repair"):
        template = "join" if stage == "repair" else stage
        skill = SKILL.with_name(template + ".md").read_text()
        if stage == "repair":
            skill += "\n" + SKILL.with_name("repair.md").read_text()
        if template == "join" and any(
            "retainedContinuation" in x for x in data["items"]
        ):
            skill += "\n" + SKILL.with_name("join-paragraph.md").read_text()
        schema = SKILL.with_name(template + ".schema.json")
        prompt = (
            skill + "\n" + json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        )
    save(directory / (stage + "-input.json"), data)
    config = settings.current()["agent"]
    proc, last, usage, errors = codex.invoke(
        config, prompt, schema, directory, task=task
    )
    save(
        directory / (stage + "-run.json"),
        {
            "auth": "ChatGPT",
            "agent": config,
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


def _empty_marker(item, limit):
    return (
        item["action"] == "review"
        and not item["before"]
        and not item["after"]
        and type(item.get("start")) in (int, float)
        and type(item.get("end")) in (int, float)
        and 0 <= item["start"] == item["end"] <= limit
    )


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
    valid_additions = []
    for index, item in enumerate(items + additions):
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
        # An empty optional review marker cannot describe an edit. Keep the raw
        # receipt but never treat it as an overlapping flag or a speech cut.
        if index >= len(items):
            if _empty_marker(item, limit):
                continue
            valid_additions.append(item)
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
    return valid_additions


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
    additions = validate(result, plan)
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
        if locked(c):
            continue
        if (
            c["kind"] == paragraph.KIND
            or "restartGap" in c
            or "leadFor" in c
            or "recordingCue" in c
        ):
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
            if (
                not confirmed
                or "restartGap" in c
                or "recordingCue" in c
                or "takeSeries" in c
                or "leadFor" in c
            ):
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
    for item in additions:
        r = region(item)
        if (
            item["kind"] == paragraph.KIND
            or not r
            or any(r[0] <= c["end"] and r[1] >= c["start"] for c in cuts)
        ):
            flags.append(item)
            for c in cuts:
                if locked(c):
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
        if locked(c) or c["kind"] != "旁人说话" or c["agent"] == "keep":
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
        if locked(c):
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
            or locked(c)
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
        if not check or locked(c) or c["enabled"] or "restartGap" in c:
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


def reconcile_series(plan, flags, scan_flags, baseline, wave):
    """Accept identical two-pass expansions over a pause and a redundant inner suggestion.

    Only existing outer boundaries qualify. A veto at the audio join restores the
    baseline pause, so a failed expansion cannot erase either spoken take.
    """
    fps = plan["fps"]
    for first in scan_flags:
        if first["action"] != "replace" or first["kind"] != "重录":
            continue
        start, end = (round(first[k] * fps) for k in ("start", "end"))
        if not 0 < start < end < plan["frames"] or end - start > 45 * fps:
            continue
        matches = [
            f
            for f in flags
            if f["start"] * fps < end - 0.5 and f["end"] * fps > start + 0.5
        ]
        if (
            len(matches) != 2
            or matches[0] is not first
            or any(matches[1] is f for f in scan_flags)
        ):
            continue
        last = matches[1]
        if any(
            first[k] != last[k] for k in ("start", "end", "action", "id", "kind")
        ) or any(
            not normalize(first[k]) or normalize(first[k]) != normalize(last[k])
            for k in ("before", "after")
        ):
            continue
        group = [c for c in plan["cuts"] if c["start"] < end and c["end"] > start]
        if (
            len(group) not in (2, 3)
            or group[0]["start"] != start
            or group[-1]["end"] != end
            or group[0]["kind"] != "疑似重录"
            or not normalize(group[0].get("text", ""))
            or not normalize(last["before"]).startswith(normalize(group[0]["text"]))
            or group[0].get("agent") != "replace"
            or group[-1]["kind"] != "停顿"
            or not any(
                (c["start"], c["end"]) == (group[-1]["start"], end) for c in baseline
            )
            or any(
                locked(c)
                or c.get("editId")
                or c.get("restartGap")
                or c.get("takeSeries")
                for c in group
            )
            or any(start <= p["at"] < end for p in plan.get("parts", []))
            or min(join.quiet_near(wave, f, fps) for f in (start, end)) < 180
        ):
            continue
        if len(group) == 3:
            middle = group[1]
            if not (
                middle.get("added")
                and middle["kind"] == "重录"
                and middle["agent"] in ("review", "cut")
                and bool(normalize(middle["text"]))
                and normalize(middle["text"]) in normalize(last["before"])
                and normalize(middle["after"]) == normalize(last["after"])
            ):
                continue
        merged = {
            **group[0],
            "kind": "重录",
            "end": end,
            "text": last["before"],
            "after": last["after"],
            "note": last["reason"],
            "clicks": sum(start <= t * fps < end for t in plan.get("clicks", [])),
        }
        merged.pop("blocked", None)
        i = plan["cuts"].index(group[0])
        plan["cuts"][i : i + len(group)] = [merged]
        for item in matches:
            flags.remove(item)


def reconcile_expansion(plan, flags, baseline, wave, scan_flags):
    """Resolve only a duplicate speech addition reissued as a pause expansion on audit."""
    fps = plan["fps"]
    for c in plan["cuts"]:
        if (
            not c.get("blocked")
            or c.get("agent") != "replace"
            or c["kind"] != "重录"
            or locked(c)
        ):
            continue
        overlaps = [
            f
            for f in flags
            if f["start"] * fps < c["end"] and f["end"] * fps > c["start"]
        ]
        if len(overlaps) != 1:
            continue
        flag = overlaps[0]
        if (
            flag not in scan_flags
            or flag["id"] != 0
            or flag["kind"] != c["kind"]
            or len(normalize(c.get("text", ""))) < 3
            or any(
                normalize(flag[k]) != normalize(c.get(v, ""))
                for k, v in [("before", "text"), ("after", "after")]
            )
            or not normalize(flag["after"])
            or abs(flag["end"] * fps - c["end"]) > 0.51
            or abs(flag["start"] - c["start"] / fps) > 0.2
        ):
            continue
        if not any(p["end"] == c["end"] and p["start"] > c["start"] for p in baseline):
            continue
        raw = round(flag["start"] * fps)
        if any(
            min(raw, c["start"]) < p["at"] < c["end"] for p in plan.get("parts", [])
        ):
            continue
        if any(
            other is not c and other["end"] > raw and other["start"] < c["end"]
            for other in plan["cuts"]
        ):
            continue
        # Keep the more conservative start. The two boundaries must lie in one breath.
        low, high = sorted((raw, c["start"]))
        samples = wave[round(low * 100 / fps) - 1 : round(high * 100 / fps) + 1]
        if not len(samples) or np.max(samples) >= -39:
            continue
        c.update(
            start=high,
            clicks=sum(high <= t * fps < c["end"] for t in plan.get("clicks", [])),
        )
        c.pop("blocked", None)
        flags.remove(flag)


def review(folder, plan, progress, call=cli_call):
    archive = folder / "reviews" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    archive.mkdir(parents=True)
    save(archive / "before.json", plan)
    wave = np.asarray(load(folder / "wave.json"))
    rows = load(asr.transcript_path(folder, plan))
    if not rows:
        raise ValueError("缺少转写，无法复核")
    original = plan["cuts"]
    plan = copy.deepcopy(plan)

    for c in plan["cuts"]:
        if locked(c):
            continue
        for key in ("blocked", "added", "listen"):
            c.pop(key, None)
    baseline = pause_baseline(plan, wave)
    audio, stream = timeline_audio(folder)
    if audio.is_file():
        plan = retake_cues.nominate(
            plan,
            rows,
            wave,
            lambda a, b: join.transcribe_clip(pcm(audio, stream, a, b - a)),
        )
    attempts = [c["recordingCue"] for c in plan["cuts"] if c.get("recordingCue")]
    groups = paragraph.windows(packet(plan, rows, wave, "paragraph"), wave)
    backups = {}
    if groups:
        progress(f"对照 {len(groups)} 处长停顿前后的口播内容")
        response = call({"stage": "paragraph", "windows": groups}, archive)
        plan, backups = paragraph.propose(plan, wave, groups, response)
        save(archive / "paragraph-proposal.json", plan)
    plan, restart_backups = restarts.group(plan, rows, wave)
    plan = restarts.extend(plan, rows, wave, restart_backups)
    plan = openings.nominate(plan, rows, wave, restart_backups)
    if timeline_audio(folder)[0].is_file():
        plan = openings.bridge(
            plan,
            wave,
            restart_backups,
            lambda a, b: join.transcribe_clip(pcm(*timeline_audio(folder), a, b - a)),
        )
    plan = takes.trailing_take(plan, rows, wave, restart_backups)
    plan = takes.nominate(plan, rows, wave)
    plan = restarts.abandoned_leads(plan, rows, wave)
    plan = preserve_inserts(plan, original)
    if restart_backups:
        save(archive / "restarts.json", plan)
    summaries = []
    flags = []
    scan_flags = []
    for stage, message in [
        ("scan", "通读全片，查找漏剪"),
        ("audit", "复查语义和补录衔接"),
    ]:
        progress(message)
        data = packet(plan, rows, wave, stage)
        response = call(data, archive)
        if stage == "audit":
            scan_flags = flags.copy()
            scanned = {
                (c["start"], c["end"])
                for c in plan["cuts"]
                if c.get("agent") in ("cut", "review", "replace")
            }
        plan, blocked = merge(plan, response, wave, rows)
        plan = preserve_inserts(plan, original)
        flags.extend(blocked)
        summaries.append(response["summary"])
        save(archive / (stage + "-proposal.json"), plan)
    reconcile_series(plan, flags, scan_flags, baseline, wave)
    reconcile_expansion(plan, flags, baseline, wave, scan_flags)
    plan = join.isolated_phrases(plan, rows, wave)
    plan = paragraph.reconcile(trial_cut(plan, flags, wave), backups)
    plan = preserve_inserts(plan, original)
    # A locally detected restart with a clear break can be difficult to judge
    # from coarse timestamps alone. Resolve a split vote on the actual audio.
    disputed = set()
    for c in plan["cuts"]:
        key = (c["start"], c["end"])
        if (
            key in scanned
            and c["kind"] == "疑似重录"
            and c.get("agent") == "keep"
            and not locked(c)
            and not c.get("blocked")
            and not c.get("listen")
            and join.quiet_near(wave, c["start"], plan["fps"]) >= 180
            and join.quiet_near(wave, c["end"], plan["fps"]) >= 600
        ):
            c.update(enabled=True, listen=True)
            disputed.add(key)
    takes.enforce(plan)
    restarts.guard_leads(plan)
    late = {
        (c["start"], c["end"]) for c in plan["cuts"] if c["enabled"] and not locked(c)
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
    repair.retry(
        folder, plan, rows, wave, archive, call, redact, progress, checks, backups
    )
    retake_cues.finish(plan, checks)
    plan = restore_pauses(plan, baseline, checks)
    plan = restarts.finish(plan, restart_backups, wave)
    plan = takes.finish(plan, checks)
    plan = restarts.finish_leads(plan, checks)
    plan = pauses.after_review(plan, wave, rows)
    plan = preserve_inserts(plan, original)
    flags.extend(retake_cues.remaining(plan, rows, wave, attempts))
    if checks:
        save(archive / "join-validated.json", checks)
    list(kept(plan))
    ensure_preserved(original, plan["cuts"])
    save(archive / "automatic.json", plan)
    report = {"run": archive.name, "summary": summaries, "flags": flags}
    if checks:
        report["joins"] = checks
    if groups:
        report["paragraphs"] = {
            "checked": len(groups),
            "applied": sum(
                c["enabled"]
                and c["kind"] == paragraph.KIND
                and not locked(c)
                and any(c["end"] == b and c["start"] >= a for a, b in backups)
                for c in plan["cuts"]
            ),
        }
    save(archive / "report.json", report)
    return plan, report
