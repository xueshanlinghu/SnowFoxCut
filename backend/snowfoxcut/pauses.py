"""Bounded silence compression shared by manual requests and speech vetoes."""

import math

import numpy as np

from . import pacing, settings
from .media import spans
from .protection import locked, overlaps


def trim(plan, wave, rows, bounds, avoid=()):
    """Measure complete gaps, then intersect padded edits with retained source frames."""
    fps = plan["fps"]
    profile = settings.values()
    blocked = [c for c in plan["cuts"] if locked(c) or c["enabled"]] + list(avoid)
    seams = [p["at"] for p in plan.get("parts", [])]
    edits = []
    protected = False
    # Follow quieter microphones down, never raise the ceiling above -39 dB.
    if not len(wave) or np.max(wave) < -45:
        return [], False
    threshold = min(-39, max(-55, float(np.percentile(wave, 95)) - 19))
    for lo, hi in spans(wave < threshold):
        if hi - lo < round(profile["pause"] * 100):
            continue
        a, b = int(lo) / 100, int(hi) / 100
        if not any(start < b * fps and end > a * fps for start, end in bounds):
            continue
        # A join is not a continuous silence. Never shorten the same pause twice.
        if any(a * fps < t < b * fps for t in seams):
            continue
        if any(
            c["enabled"] and c["start"] < b * fps and c["end"] > a * fps
            for c in plan["cuts"]
        ):
            continue
        before = max(
            (r for r in rows if a - 1 <= r["end"] <= a + 0.3),
            key=lambda r: r["end"],
            default={},
        ).get("text", "")
        after = next(
            (
                r["text"]
                for r in rows
                if r["start"] < b + 0.25 and b - 0.15 < r["end"] <= b + 10
            ),
            "",
        )
        target = profile[pacing.classify(before, after)]
        head, tail = pacing.padding(wave, a, b, target)
        margin = min(0.15, target / 2)
        for start, end in bounds:
            left = max(start, math.ceil((a + max(head, margin)) * fps))
            right = min(end, math.floor((b - max(tail, margin)) * fps))
            if right - left < math.ceil(0.15 * fps):
                continue
            edit = {
                "start": left,
                "end": right,
                "kind": "长停顿",
                "text": before,
                "after": after,
                "note": f"停顿 {b - a:.2f} 秒，压缩 {(right - left) / fps:.2f} 秒。",
            }
            if any(overlaps(c, edit) for c in blocked):
                protected |= any(locked(c) and overlaps(c, edit) for c in blocked)
                continue
            edits.append(edit)
    return edits, protected


def after_review(plan, wave, rows):
    """A retained retake can still contain long silence omitted by local detection."""
    cuts = []
    for c in plan["cuts"]:
        if (
            c["enabled"]
            or locked(c)
            or c.get("editId")
            or c.get("added")
            or c["kind"] not in ("疑似重录", "短声待查")
        ):
            cuts.append(c)
            continue
        edits, _ = trim(plan, wave, rows, [(c["start"], c["end"])])
        if not edits:
            cuts.append(c)
            continue
        for e in edits:
            cuts.append(
                dict(
                    e,
                    kind="停顿",
                    enabled=True,
                    review=False,
                    listen=True,
                    agent="cut",
                    clicks=sum(
                        e["start"] <= t * plan["fps"] < e["end"]
                        for t in plan.get("clicks", [])
                    ),
                    note="保留口播。" + e["note"],
                )
            )
    return {**plan, "cuts": cuts}
