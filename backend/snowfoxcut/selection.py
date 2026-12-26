"""Bounded review of selected output frames. Speech context never extends the edit."""

import itertools
import math

import numpy as np

from . import asr, join, pauses, selection_history, selection_log, settings
from . import selection_speech as speech
from .library import save
from .media import HZ, envelope, pcm, spans, timeline_audio, transcribe
from .pacing import has_restart
from .protection import locked, overlaps
from .render import kept
from .review import cli_call, load, redact, snap

TYPES = (
    "吞咽口水",
    "咳嗽",
    "打嗝",
    "旁人说话",
    "开关门",
    "重录",
    "长停顿",
    "重复表达",
    speech.FRAGMENT,
)
NOISE = {"吞咽口水", "咳嗽", "打嗝", "开关门"}


def ranges(plan, left, right):
    if type(left) != int or type(right) != int or left < 0 or left >= right:
        raise ValueError("选区范围无效")
    offset = 0
    parts = []
    for a, b in kept(plan):
        end = offset + b - a
        if offset < right and left < end:
            parts.append(
                (a + max(0, left - offset), a + min(b - a, right - offset), a, b)
            )
        offset = end
    if right > offset or right - left >= offset:
        raise ValueError("请只选择部分成片")
    return parts


def noise_events(x, start, fps, left, right):
    """Return isolated low-level pulses in speech gaps, with local spectral evidence."""
    db = envelope(x)
    if len(db) < 12:
        return []
    threshold = float(np.clip(np.percentile(db, 90) - 18, -44, -35))
    events = []
    # Join nearby sound frames so a click cluster is reviewed as one event.
    for a, b in spans(db < threshold):
        if b - a < 20:
            continue
        buf = db[a:b]
        floor = float(np.percentile(buf, 12))
        parts = []
        for l, r in spans(buf > max(floor + 13, -70)):
            if parts and l - parts[-1][1] <= 2:
                parts[-1][1] = r
            else:
                parts.append([l, r])
        for l, r in parts:
            if l < 4 or r > len(buf) - 5 or r - l > 65:
                continue
            piece = x[(a + l) * 160 : (a + r) * 160]
            if not len(piece):
                continue
            peak = float(20 * np.log10(np.max(abs(piece)) + 1e-9))
            if peak < max(-60, floor + 17):
                continue
            power = abs(np.fft.rfft(piece * np.hanning(len(piece)))) ** 2
            frequencies = np.fft.rfftfreq(len(piece), 1 / HZ)
            low = round(
                float(power[frequencies < 500].sum() / (power.sum() + 1e-18)), 2
            )
            t0 = start + (a + l) / 100
            t1 = start + (a + r) / 100
            cut_left = max(left, math.floor((t0 - 0.035) * fps))
            cut_right = min(right, math.ceil((t1 + 0.045) * fps))
            if cut_left > t0 * fps or cut_right < t1 * fps or cut_right <= cut_left:
                continue
            lead = cut_left / fps - start - a / 100
            tail = start + b / 100 - cut_right / fps
            if min(lead, tail) < 0.015 or lead + tail < 0.12:
                continue
            events.append(
                {
                    "start": cut_left,
                    "end": cut_right,
                    "peakDb": round(peak, 1),
                    "floorDb": round(floor, 1),
                    "durationMs": int((r - l) * 10),
                    "lowFraction": low,
                    "remainingGap": round(float(lead + tail), 3),
                }
            )
    return events


def isolated_sounds(x, start, fps, left, right):
    """Stronger bursts bounded by quiet. Recognition needs a model decision as well."""
    db = envelope(x)
    gaps = [(a, b) for a, b in spans(db < -42) if b - a >= 10]
    events = []
    for (_, a), (b, _) in itertools.pairwise(gaps):
        if not 5 <= b - a <= 110:
            continue
        l = math.floor((start + a / 100 - 0.045) * fps)
        r = math.ceil((start + b / 100 + 0.045) * fps)
        if l < left or r > right:
            continue
        buf = db[a:b]
        events.append(
            {
                "start": l,
                "end": r,
                "peakDb": round(float(max(buf)), 1),
                "durationMs": int((b - a) * 10),
                "isolated": True,
            }
        )
    return events


def evidence(folder, plan, left, right, types):
    fps = plan["fps"]
    rows = load(asr.transcript_path(folder, plan))
    segments = []
    parts = ranges(plan, left, right)
    focus = bool(speech.SPEECH.intersection(types))
    for a, b, lo, hi in parts:
        # Context is bounded by existing joins: never transcribe already removed takes.
        start = max(lo, a - 5 * fps) / fps
        end = min(hi, b + 5 * fps) / fps
        x = pcm(*timeline_audio(folder), start, end - start)
        db = envelope(x)
        pulses = noise_events(x, start, fps, a, b) if NOISE.intersection(types) else []
        if {"咳嗽", "打嗝", "开关门"}.intersection(types):
            pulses += isolated_sounds(x, start, fps, a, b)
        quiet = []
        for l, r in spans(db < -39):
            if r - l >= 7:
                quiet.append([round(start + l / 100, 3), round(start + r / 100, 3)])
        # Use a fresh, bounded decode for speech even when the full transcript exists.
        local_rows = rows
        if (
            (focus or not rows and plan.get("linked"))
            and len(db)
            and np.max(db) > -39
            and np.ptp(db) > 1
        ):
            local_rows = [
                {
                    **r,
                    "start": round(start + r["start"], 3),
                    "end": round(start + r["end"], 3),
                }
                for r in transcribe(x)
            ]
        transcript = [
            [r["start"], r["end"], redact(r["text"])]
            for r in local_rows
            if start <= r["start"] < end and r["end"] <= end + 0.05
        ]
        segments.append(
            {
                "bounds": [a, b],
                "context": [round(start, 3), round(end, 3)],
                "rows": transcript,
                "quiet": quiet,
                "pulses": pulses,
                "actions": [
                    round(t, 3) for t in plan.get("clicks", []) if start <= t < end
                ],
            }
        )
    packet = {"stage": "selection", "fps": fps, "types": types, "segments": segments}
    if focus:
        packet["joins"] = speech.inspect(folder, plan, parts, rows, redact)
    return packet


def group_sounds(edits, packet):
    """Avoid one-frame fragments between confirmed pulses in the same quiet gap."""
    fps = packet["fps"]
    out = []
    for item in sorted(edits, key=lambda e: e["start"]):
        if out and item["kind"] in NOISE and out[-1]["kind"] == item["kind"]:
            prev = out[-1]
            l, r = prev["start"], item["end"]
            if item["start"] - prev["end"] <= 1 and any(
                s["bounds"][0] <= l < r <= s["bounds"][1]
                and not any(l <= t * fps < r for t in s["actions"])
                and any(
                    q <= l / fps and r / fps <= w and w - q - (r - l) / fps >= 0.12
                    for q, w in s["quiet"]
                )
                for s in packet["segments"]
            ):
                prev["end"] = r
                prev["after"] = item["after"]
                continue
        out.append(item)
    return out


def resolve(plan, packet, result, db, trace=None):
    if (
        not isinstance(result, dict)
        or not isinstance(result.get("cuts"), list)
        or len(result["cuts"]) > 100
    ):
        raise ValueError("复核返回格式异常")
    fps = plan["fps"]
    edits = []
    for item in result["cuts"]:
        kind = item["kind"]
        entry = {
            "kind": kind,
            "proposed": [item.get("start"), item.get("end")],
            "confirmed": item.get("confirmed"),
            "reason": redact(str(item.get("reason", "")))[:400],
        }
        if trace is not None:
            trace.append(entry)
        if kind not in packet["types"] or item["confirmed"] is not True:
            entry["decision"] = (
                "agent_unconfirmed" if kind in packet["types"] else "type_not_selected"
            )
            continue
        l, r = item["start"], item["end"]
        if type(l) != int or type(r) != int or r <= l:
            entry["decision"] = "invalid_frames"
            continue
        segment = next(
            (
                s
                for s in packet["segments"]
                if s["bounds"][0] <= l < r <= s["bounds"][1]
            ),
            None,
        )
        if segment is None:
            entry["decision"] = "outside_selection"
            continue
        if kind in NOISE:
            if not any(q["start"] == l and q["end"] == r for q in segment["pulses"]):
                entry["decision"] = "unknown_pulse"
                continue
            if kind == "吞咽口水" and not any(
                q["start"] == l and q["end"] == r and not q.get("isolated")
                for q in segment["pulses"]
            ):
                entry["decision"] = "isolated_sound"
                continue
            if any(
                q["start"] == l and q["end"] == r and q.get("isolated")
                for q in segment["pulses"]
            ) and any(a * fps < r and b * fps > l for a, b, _ in segment["rows"]):
                entry["decision"] = "contains_words"
                continue
            if any(l <= t * fps < r for t in segment["actions"]):
                entry["decision"] = "mouse_action"
                continue
        else:
            interruption = kind == "旁人说话" or (
                kind == "重录"
                and "旁人说话" in packet["types"]
                and not packet.get("scope")
            )
            if interruption and item.get("restart") is not True:
                entry["decision"] = "no_restart"
                continue
            if kind in speech.SPEECH and (
                speech.candidate_for(packet, l, r) or speech.retake_for(packet, l, r)
            ):
                a, b = l, r
            else:
                a = snap(db, l / fps, fps, plan["frames"], False)
                b = snap(
                    db,
                    r / fps,
                    fps,
                    plan["frames"],
                    kind in ("旁人说话", "重录", "重复表达"),
                )
            entry["adjusted"] = [a, b]
            if (
                a is None
                or b is None
                or not segment["bounds"][0] <= a < b <= segment["bounds"][1]
            ):
                entry["decision"] = (
                    "no_quiet_start"
                    if a is None
                    else "no_quiet_end"
                    if b is None
                    else "unsafe_bounds"
                )
                continue
            l, r = a, b
            if interruption and not has_restart(segment, l / fps, r / fps):
                entry["decision"] = "restart_not_verified"
                continue
            if kind == "长停顿":
                sound = db[round(l * 100 / fps) : round(r * 100 / fps)]
                if not len(sound) or np.max(sound) > -39:
                    entry["decision"] = "not_quiet"
                    continue
        if any(c["start"] < r and l < c["end"] for c in edits):
            entry["decision"] = "overlapping_proposal"
            continue
        if any(locked(c) and c["start"] < r and l < c["end"] for c in plan["cuts"]):
            entry["decision"] = "locked"
            continue
        bridge = speech.candidate_for(packet, l, r) if kind in speech.SPEECH else None
        entry["decision"] = "candidate"
        edits.append(
            {
                "start": l,
                "end": r,
                "kind": speech.FRAGMENT if bridge else kind,
                "note": str(item["reason"])[:400],
                "text": speech.FRAGMENT if bridge else str(item["before"])[:240],
                "after": str(item["after"])[:240],
            }
        )
    return [
        e
        for e in group_sounds(edits, packet)
        if not any(
            locked(c) and c["start"] < e["end"] and e["start"] < c["end"]
            for c in plan["cuts"]
        )
    ]


GROUPS = {
    "speech": speech.SPEECH,
    "pause": {"长停顿"},
    "noise": NOISE | {"旁人说话", "短杂音"},
}


def scope(data):
    """An explicit pause-only request stays entirely local."""
    mode = data.get("scope")
    if mode is None:
        return data
    groups = data.get("groups", [])
    if (
        mode not in ("all", "focus")
        or not isinstance(groups, list)
        or not all(isinstance(group, str) and group in GROUPS for group in groups)
        or (mode == "focus" and not groups)
    ):
        raise ValueError("请选择问题类型")
    keys = list(GROUPS) if mode == "all" else list(dict.fromkeys(groups))
    requested = set().union(*(GROUPS[k] for k in keys))
    return {
        **data,
        "groups": keys,
        "types": ["长停顿"] if keys == ["pause"] else list(TYPES),
        "priority": sorted(requested),
    }


def focused_trials(packet, result):
    """Confirm a full retake by listening to its actual join, even after a weak first vote."""
    priority = set(packet.get("priority", []))
    if (
        not priority.intersection(speech.SPEECH)
        or not isinstance(result, dict)
        or not isinstance(result.get("cuts"), list)
    ):
        return result
    items = []
    for c in result["cuts"]:
        if c.get("kind") in speech.SPEECH:
            matches = [
                r
                for r in packet.get("retakes", [])
                if (r.get("history") or c.get("restart") is True)
                and r["start"] <= c["start"] < c["end"] <= r["resume"]
            ]
            if len(matches) == 1:
                c = {
                    **c,
                    "start": matches[0]["start"],
                    "end": matches[0]["end"],
                    "kind": "重录" if matches[0].get("history") else c["kind"],
                    "confirmed": True,
                }
            elif c.get("restart") is True and not c.get("confirmed"):
                c = {**c, "confirmed": True}
        items.append(c)
    # A missed long restart still gets a second, independent join check.
    for r in packet.get("retakes", []):
        if not any(overlaps(r, c) for c in items):
            items.append(
                {
                    **r,
                    "kind": "重录",
                    "confirmed": True,
                    "restart": True,
                    "reason": "复核曾保留的重录范围，按当前接缝重新判断。"
                    if r.get("history")
                    else "长停顿后重新起句，已核对剪后衔接。",
                    "before": r["first"],
                    "after": r["again"],
                }
            )
    for bridge in packet.get("joins", []):
        c = bridge.get("candidate")
        if c and not any(overlaps(c, item) for item in items):
            items.append(
                {
                    **c,
                    "confirmed": True,
                    "kind": speech.FRAGMENT,
                    "restart": True,
                    "reason": "切点前有独立短声，按剪后衔接核对。",
                    "before": c["isolated"],
                    "after": bridge["right"],
                }
            )
    return {**result, "cuts": items}


def analyze(folder, plan, data, call=cli_call):
    data = scope(data)
    types = data["types"]
    if not isinstance(types, list) or not types or not all(t in TYPES for t in types):
        raise ValueError("请选择问题类型")
    if data["end"] - data["start"] > plan["fps"] * 90:
        raise ValueError("选区复核一次最多 90 秒，请缩小选区。")
    bounds = [(a, b) for a, b, _, _ in ranges(plan, data["start"], data["end"])]
    semantic = [t for t in types if t != "长停顿"]
    with selection_log.recording(folder, plan, data, bounds) as (
        directory,
        log,
        result,
    ):
        result.update(
            _review(folder, plan, data, call, semantic, bounds, directory, log)
        )
    return result


def _review(folder, plan, data, call, semantic, bounds, directory, log):
    types = data["types"]
    wave = np.asarray(load(folder / "wave.json"))
    edits = []
    checks = []
    result = {"summary": ""}
    packet = {}
    focused = data.get("scope") == "focus"
    priority = set(data.get("priority", [])) if focused else set()
    options = []
    if semantic:
        packet = evidence(folder, plan, data["start"], data["end"], semantic)
        if set(semantic) & speech.SPEECH:
            requested = bool(priority & speech.SPEECH)
            lookback = 20 if requested else 10
            local = speech.retakes(plan, packet, wave, lookback=lookback)
            history = (
                selection_history.candidates(folder, plan, packet, wave)
                if requested or data.get("scope") == "all"
                else []
            )
            packet["retakes"] = selection_history.combine(
                local, history, wave, plan["fps"]
            )
            log["reusedRanges"] = [
                [r["start"], r["end"]] for r in packet["retakes"] if r.get("history")
            ]
            log["retakeLookbackSeconds"] = lookback
            log["historicalRanges"] = [[r["start"], r["end"]] for r in history]
            log["localRetakeRanges"] = [[r["start"], r["end"]] for r in local]
        packet["transcriber"] = settings.current().get("transcriber", "whisper")
        log["stage"] = "agent"
        log["retakeRanges"] = [
            [c["start"], c["end"]] for c in packet.get("retakes", [])
        ]
        if data.get("scope"):
            packet.update(scope=data["scope"], priority=sorted(priority))
        result = call(packet, directory)
        log["stage"] = "resolve"
        trial_result = focused_trials(packet, result)
        if trial_result != result:
            log["initialRanges"] = [
                [c.get("start"), c.get("end"), c.get("confirmed")]
                for c in result["cuts"]
            ]
        if (
            focused
            and isinstance(trial_result, dict)
            and isinstance(trial_result.get("cuts"), list)
        ):
            trial_result = {
                **trial_result,
                "cuts": sorted(
                    trial_result["cuts"], key=lambda c: c["kind"] not in priority
                ),
            }
        edits = resolve(plan, packet, trial_result, wave, log["candidates"])
        if "短杂音" in priority:
            for pulse in pulse_options(plan, packet):
                if not any(overlaps(pulse, c) for c in edits):
                    edits.append(pulse)
        if focused:
            options = [e for e in edits if e["kind"] not in priority]
            edits = [e for e in edits if e["kind"] in priority]
    targets = {(e["start"], e["end"]) for e in edits if e["kind"] in join.SPEECH}
    summary = str(result["summary"])[:400]
    if targets:
        # The selection already excludes prior cuts. Simulate only the new joins.
        trial = {
            **plan,
            "cuts": sorted(
                [c for c in plan["cuts"] if c["enabled"]]
                + [
                    {
                        **e,
                        "enabled": True,
                        "selectionRetake": speech.retake_for(
                            packet, e["start"], e["end"]
                        ),
                        "selectionSeam": speech.candidate_for(
                            packet, e["start"], e["end"]
                        ),
                    }
                    for e in edits
                ],
                key=lambda c: c["start"],
            ),
        }
        # Retrieve context only for whole retakes. Never send the project
        # transcript or the previous Agent's verdict as part of a selection.
        transcript = None
        for c in trial["cuts"]:
            matched = c.get("selectionRetake")
            if not matched or not (
                matched.get("history") or c["end"] - c["start"] >= 10 * plan["fps"]
            ):
                continue
            if not (priority & speech.SPEECH or data.get("scope") == "all"):
                continue
            if transcript is None:
                transcript = load(asr.transcript_path(folder, plan))
            c["selectionPrior"] = join.prior_evidence(
                trial, transcript, c, matched["first"], redact
            )
        log["stage"] = "join"
        checks = join.verify(
            folder,
            trial,
            [
                {"start": a, "end": b, "text": text, "window": segment["context"][0]}
                for segment in packet["segments"]
                for a, b, text in segment["rows"]
            ],
            wave,
            directory,
            call,
            redact,
            lambda _: None,
            only=targets,
        )
        log["joinChecks"] = checks
        verified = {(c["start"], c["end"]): c["reason"] for c in checks if c["enabled"]}
        for edit in edits:
            key = edit["start"], edit["end"]
            if key in verified:
                edit["note"] = verified[key]
        if verified:
            summary = f"剪后校验通过 {len(verified)} 处口播剪口。"
        rejected = [c for c in checks if not c["enabled"]]
        if rejected:
            if data.get("scope"):
                reasons = {
                    (c["start"], c["end"]): c["reason"]
                    for c in rejected
                    if c["verdict"] == "unsure" or focused
                }
                options.extend(
                    {**c, "note": reasons[(c["start"], c["end"])]}
                    for c in edits
                    if (c["start"], c["end"]) in reasons
                )
            veto = {(c["start"], c["end"]) for c in rejected}
            edits = [e for e in edits if (e["start"], e["end"]) not in veto]
            summary = "剪后校验保留了部分口播。" + rejected[0]["reason"]
    detail = {}
    if semantic:
        # Keep separate issues even if another candidate has already passed.
        unconfirmed = [
            {**item, "confirmed": True}
            for item in result["cuts"]
            if item.get("confirmed") is False
        ]
        options.extend(
            resolve(
                plan,
                packet,
                {"cuts": unconfirmed},
                wave,
                log.setdefault("auditionCandidates", []),
            )
        )
        for retry in packet.get("retakes", []):
            if any(
                c["kind"] in speech.SPEECH
                and retry["start"]
                <= c["proposed"][0]
                < c["proposed"][1]
                <= retry["resume"]
                for c in log["candidates"]
                if c["decision"] in ("no_quiet_start", "no_quiet_end", "unsafe_bounds")
            ):
                options.append(
                    {
                        "start": retry["start"],
                        "end": retry["end"],
                        "kind": "重录",
                        "text": retry["first"],
                        "after": retry["again"],
                        "note": "原建议边界不清晰，按完整气口试听。",
                    }
                )
        for bridge in packet.get("joins", []):
            c = bridge.get("candidate")
            if c:
                options.append(
                    {
                        "start": c["start"],
                        "end": c["end"],
                        "kind": speech.FRAGMENT,
                        "text": speech.FRAGMENT,
                        "after": bridge["right"],
                        "note": "选区疑似残留半句，经试听确认。",
                    }
                )
        if "吞咽口水" in semantic:
            options.extend(pulse_options(plan, packet))
    vetoes = [c for c in checks if c["verdict"] in ("natural", "loss") and not focused]
    suggestions = []
    for option in options:
        if not any(overlaps(option, other) for other in edits + suggestions + vetoes):
            suggestions.append(option)
    if "长停顿" in types:
        log["stage"] = "pause"
        local, protected = pauses.trim(
            plan,
            wave,
            load(asr.transcript_path(folder, plan)),
            bounds,
            edits if "长停顿" in priority else edits + suggestions,
            focused="长停顿" in priority,
        )
        if focused and "长停顿" not in priority:
            suggestions.extend(local)
        else:
            edits.extend(local)
            suggestions = [
                e for e in suggestions if not any(overlaps(e, pause) for pause in local)
            ]
        timing = pauses.timing("长停顿" in priority)
        log["pauseSettings"] = {k: timing[k] for k in ("pause", "clause", "sentence")}
        detail.update(pauseThreshold=timing["pause"], protected=protected)
        save(directory / "pauses.json", {**detail, "bounds": bounds, "edits": local})
        if local and not (focused and "长停顿" not in priority):
            summary = f"已压缩 {len(local)} 处长停顿。" + summary
        elif not edits and not suggestions and (not focused or "长停顿" in priority):
            summary += (
                "停顿与锁定剪口重叠。"
                if protected
                else f"未找到可安全压缩的停顿（阈值 {detail['pauseThreshold']} 秒）。"
            )
    if data.get("scope"):
        for c in edits + suggestions:
            if c["kind"] in speech.SPEECH:
                # Use retained-window transcription instead of the Agent's paraphrase.
                spoken = [
                    text
                    for segment in packet["segments"]
                    for a, b, text in segment["rows"]
                    if a * plan["fps"] < c["end"] and b * plan["fps"] > c["start"]
                ]
                if spoken:
                    c["text"] = "".join(spoken)[:240]
    edits.sort(key=lambda c: c["start"])
    if suggestions:
        suggestions.sort(key=lambda c: c["start"])
        detail["suggestions"] = suggestions
        if not edits:
            detail["suggestion"] = suggestions[0]
            save(directory / "suggestion.json", suggestions[0])
        save(directory / "suggestions.json", suggestions)
    save(directory / "validated.json", edits)
    return {"edits": edits, "summary": summary, **detail}


def pulse_options(plan, packet):
    """Group short transients only in verified speech-free gaps."""
    fps = plan["fps"]
    options = []
    for s in packet["segments"]:
        bursts = [
            q
            for q in s["pulses"]
            if not q.get("isolated")
            and q["durationMs"] <= 40
            and q["peakDb"] >= max(-45, q["floorDb"] + 25)
        ]
        for one, two in itertools.pairwise(bursts):
            a, b = one["start"], two["end"]
            if two["start"] > one["end"] + 1 or b - a > 0.25 * fps:
                continue
            if not any(
                l + 0.12 <= a / fps and b / fps <= r - 0.05 and r - l >= 0.4
                for l, r in s["quiet"]
            ):
                continue
            if any(l * fps < b and a < r * fps for l, r, _ in s["rows"]) or any(
                a <= t * fps < b for t in s["actions"]
            ):
                continue
            if any(
                locked(c) and c["start"] < b and c["end"] > a for c in plan["cuts"]
            ) or any(a < p["at"] < b for p in plan.get("parts", [])):
                continue
            options.append(
                {
                    "start": a,
                    "end": b,
                    "kind": "短杂音",
                    "note": "句间有连续短响，声源未确认。",
                    "text": "短杂音",
                    "after": "",
                }
            )
    return options


def pulse_preview(plan, packet):
    options = pulse_options(plan, packet)
    return options[0] if len(options) == 1 else None
