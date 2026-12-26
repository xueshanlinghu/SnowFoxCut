"""Inspect speech at existing joins on the retained timeline, using source frame bounds."""

import itertools

import numpy as np

from . import join, restarts
from .media import HZ, envelope, pcm, spans, timeline_audio
from .protection import locked
from .render import kept
from .settings import values

FRAGMENT = "残留半句"
SPEECH = {FRAGMENT, "重录", "重复表达"}


def tail(signal, start, end, fps):
    """An isolated voiced ending with quiet on both sides, right up to a cut."""
    db = envelope(signal)
    gaps = [(int(l), int(r)) for l, r in spans(db < -39) if r - l >= 12]
    if len(gaps) < 2 or gaps[-1][1] != len(db):
        return None
    (l, a), (b, r) = gaps[-2:]
    if not (
        a - l >= 18
        and 10 <= b - a <= 150
        and r - b <= 100
        and np.count_nonzero(db[a:b] >= -39) >= 8
        and np.max(db[a:b]) >= -33
    ):
        return None
    # Keep room for the preceding sentence ending, without adding another pause.
    frame = round(start + min((l + a) / 200, l / 100 + 0.3) * fps)
    if frame >= end or frame <= start:
        return None
    return {
        "start": frame,
        "end": end,
        "onset": round(start / fps + a / 100, 3),
        "offset": round(start / fps + b / 100, 3),
        "leftQuietMs": (a - l) * 10,
        "rightQuietMs": (r - b) * 10,
    }


def inspect(folder, plan, parts, rows, redact):
    """Use the other side for comparison even when the selection ends on a seam."""
    fps = plan["fps"]
    pieces = list(kept(plan))
    selected = {(lo, hi): (a, b) for a, b, lo, hi in parts}
    joins = []

    def clip(a, b):
        return pcm(*timeline_audio(folder), a / fps, (b - a) / fps)

    def text(x):
        return redact(join.transcribe_clip(x))[:400]

    for (lo, end), (resume, hi) in itertools.pairwise(pieces):
        left = selected.get((lo, end))
        right = selected.get((resume, hi))
        if not (left and left[1] == end or right and right[0] == resume):
            continue
        first = max(lo, end - 5 * fps)
        last = min(hi, resume + 5 * fps)
        before = clip(first, end)
        after = clip(resume, last)
        bridge = {
            "seam": [end, resume],
            "left": text(before),
            "right": text(after),
            "edited": text(np.concatenate([before, after])),
        }
        # Never send deleted speech. Reconstruct the original pause only if quiet.
        if resume - end <= 6 * fps:
            gap = clip(end, resume)
            level = envelope(gap)
            if len(level) and np.max(level) < -39:
                bridge["crossingRows"] = [
                    redact(r["text"])
                    for r in rows
                    if first / fps <= r["start"] < end / fps
                    and resume / fps < r["end"] <= last / fps
                ]
                bridge["originalQuietMs"] = round((resume - end) * 1000 / fps)
                bridge["beforeCompression"] = text(np.concatenate([before, gap, after]))
        candidate = tail(before, first, end, fps)
        if (
            candidate
            and left
            and candidate["start"] >= left[0]
            and not any(
                locked(c) and c["start"] < end and c["end"] > candidate["start"]
                for c in plan["cuts"]
            )
            and not any(
                candidate["start"] < p["at"] < end for p in plan.get("parts", [])
            )
        ):
            split = round((candidate["start"] - first) * HZ / fps)
            candidate["isolated"] = text(before[split:])
            candidate["retainedLeft"] = text(before[:split])
            candidate["trial"] = text(np.concatenate([before[:split], after]))
            if candidate["retainedLeft"] and bridge["right"] and candidate["trial"]:
                bridge["candidate"] = candidate
        joins.append(bridge)
    return joins


def candidate_for(packet, start, end):
    for bridge in packet.get("joins", []):
        candidate = bridge.get("candidate")
        if candidate and (start, end) == (candidate["start"], candidate["end"]):
            return bridge
    return None


def retakes(plan, packet, wave, *, lookback=10):
    """Find a breath for the complete first take, including an already shortened gap."""
    fps = plan["fps"]
    profile = values()
    segments = packet["segments"]
    rows = [
        {"start": a, "end": b, "text": t, "window": i}
        for i, s in enumerate(segments)
        for a, b, t in s["rows"]
    ]
    gaps = [(int(a) / 100, int(b) / 100) for a, b in spans(wave < -39) if b - a >= 18]
    found = []
    for left, right in gaps:
        if right - left < profile["restart"]:
            continue
        for segment in segments:
            lo, hi = segment["bounds"]
            if not lo < left * fps < hi:
                continue
            bridge = next(
                (
                    j
                    for j in packet.get("joins", [])
                    if j.get("originalQuietMs")
                    and j["seam"][0] == hi
                    and j["seam"][1] <= right * fps
                ),
                None,
            )
            if not bridge and right * fps > hi:
                continue
            match = restarts.phrase(rows, gaps, left, right, fps, lookback=lookback)
            if not match:
                continue
            start, first, again, previous = match
            end = hi if bridge else int(right * fps) - profile["retake_extra_frames"]
            resume = bridge["seam"][1] if bridge else end
            if (
                not lo <= start < left * fps < end <= hi
                or any(
                    locked(c) and c["start"] < end and c["end"] > start
                    for c in plan["cuts"]
                )
                or any(
                    start < part["at"] <= right * fps for part in plan.get("parts", [])
                )
            ):
                continue
            found.append(
                {
                    "start": start,
                    "end": end,
                    "priorEnding": previous,
                    "first": first,
                    "again": again,
                    "restartGap": round(right - left, 2),
                    "resume": resume,
                }
            )
    return found


def retake_for(packet, start, end):
    return next(
        (
            c
            for c in packet.get("retakes", [])
            if (start, end) == (c["start"], c["end"])
        ),
        None,
    )
