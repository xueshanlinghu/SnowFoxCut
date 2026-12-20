"""Bounded review of selected output frames. Speech context never extends the edit."""

import itertools
import math
from datetime import datetime

import numpy as np

from . import asr, join, pauses, settings
from . import selection_speech as speech
from .library import save
from .media import HZ, envelope, pcm, spans, timeline_audio, transcribe
from .pacing import has_restart
from .protection import locked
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


def resolve(plan, packet, result, db):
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
        if kind not in packet["types"] or item["confirmed"] is not True:
            continue
        l, r = item["start"], item["end"]
        if type(l) != int or type(r) != int or r <= l:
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
            continue
        if kind in NOISE:
            if not any(q["start"] == l and q["end"] == r for q in segment["pulses"]):
                continue
            if kind == "吞咽口水" and not any(
                q["start"] == l and q["end"] == r and not q.get("isolated")
                for q in segment["pulses"]
            ):
                continue
            if any(
                q["start"] == l and q["end"] == r and q.get("isolated")
                for q in segment["pulses"]
            ) and any(a * fps < r and b * fps > l for a, b, _ in segment["rows"]):
                continue
            if any(l <= t * fps < r for t in segment["actions"]):
                continue
        else:
            interruption = kind == "旁人说话" or (
                kind == "重录" and "旁人说话" in packet["types"]
            )
            if interruption and item.get("restart") is not True:
                continue
            if kind in speech.SPEECH and speech.candidate_for(packet, l, r):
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
            if (
                a is None
                or b is None
                or not segment["bounds"][0] <= a < b <= segment["bounds"][1]
            ):
                continue
            l, r = a, b
            if interruption and not has_restart(segment, l / fps, r / fps):
                continue
            if kind == "长停顿":
                sound = db[round(l * 100 / fps) : round(r * 100 / fps)]
                if not len(sound) or np.max(sound) > -39:
                    continue
        if any(c["start"] < r and l < c["end"] for c in edits):
            continue
        if any(locked(c) and c["start"] < r and l < c["end"] for c in plan["cuts"]):
            continue
        bridge = speech.candidate_for(packet, l, r) if kind in speech.SPEECH else None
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


def analyze(folder, plan, data, call=cli_call):
    types = data["types"]
    if not isinstance(types, list) or not types or not all(t in TYPES for t in types):
        raise ValueError("请选择问题类型")
    if data["end"] - data["start"] > plan["fps"] * 90:
        raise ValueError("选区复核一次最多 90 秒，请缩小选区。")
    bounds = [(a, b) for a, b, _, _ in ranges(plan, data["start"], data["end"])]
    semantic = [t for t in types if t != "长停顿"]
    directory = folder / "selections" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    directory.mkdir(parents=True)
    wave = np.asarray(load(folder / "wave.json"))
    edits = []
    checks = []
    result = {"summary": ""}
    if semantic:
        packet = evidence(folder, plan, data["start"], data["end"], semantic)
        packet["transcriber"] = settings.current().get("transcriber", "whisper")
        result = call(packet, directory)
        edits = resolve(plan, packet, result, wave)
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
                        "selectionSeam": speech.candidate_for(
                            packet, e["start"], e["end"]
                        ),
                    }
                    for e in edits
                ],
                key=lambda c: c["start"],
            ),
        }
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
        rejected = [c for c in checks if not c["enabled"]]
        if rejected:
            veto = {(c["start"], c["end"]) for c in rejected}
            edits = [e for e in edits if (e["start"], e["end"]) not in veto]
            summary = "剪后校验保留了部分口播。" + rejected[0]["reason"]
    detail = {}
    if semantic and not edits and set(semantic) & speech.SPEECH:
        # Also allow audition of a model-localized but unconfirmed take away
        # from an existing seam. Apply all normal range and lock checks first.
        unconfirmed = [
            {**item, "confirmed": True}
            for item in result["cuts"]
            if item.get("confirmed") is False and item.get("kind") in speech.SPEECH
        ]
        options = resolve(plan, packet, {"cuts": unconfirmed}, wave)
        if options:
            detail["suggestion"] = options[0]
        # An uncertain candidate can be auditioned, but never applied without consent.
        for bridge in packet.get("joins", []):
            c = bridge.get("candidate")
            if not c:
                continue
            if any(
                v["start"] == c["start"] and v["verdict"] in ("loss", "natural")
                for v in checks
            ):
                continue
            detail["suggestion"] = {
                "start": c["start"],
                "end": c["end"],
                "kind": speech.FRAGMENT,
                "text": speech.FRAGMENT,
                "after": bridge["right"],
                "note": "选区疑似残留半句，经试听确认。",
            }
            break
    if "长停顿" in types:
        local, protected = pauses.trim(
            plan, wave, load(asr.transcript_path(folder, plan)), bounds, edits
        )
        edits = sorted(edits + local, key=lambda e: e["start"])
        detail.update(pauseThreshold=settings.values()["pause"], protected=protected)
        save(directory / "pauses.json", {**detail, "bounds": bounds, "edits": local})
        if local:
            summary = f"已压缩 {len(local)} 处长停顿。" + summary
        elif not edits:
            summary += (
                "停顿与锁定剪口重叠。"
                if protected
                else f"未找到可安全压缩的停顿（阈值 {detail['pauseThreshold']} 秒）。"
            )
    if edits:
        detail.pop("suggestion", None)
    elif "suggestion" in detail:
        save(directory / "suggestion.json", detail["suggestion"])
    save(directory / "validated.json", edits)
    return {"edits": edits, "summary": summary, **detail}
