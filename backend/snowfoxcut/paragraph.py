"""Find long restarts by teaching content, with local boundaries and evidence checks."""

import math

import numpy as np

from .detect import normalize
from .media import spans
from .pacing import defaults, padding, retake_in
from .protection import locked

# Short false starts are already handled by the standard passes.
LOOK_BACK = 60
LOOK_AHEAD = 90
MIN_TAKE = 5
KIND = "整段重录"


def windows(data, wave):
    """Anchor the two takes to separate speech intervals, not ASR timestamps alone."""
    minimum = defaults()["paragraph"]
    groups = []
    valleys = [(a / 100, b / 100) for a, b in spans(wave < -39) if b - a >= 18]
    for l, r in valleys:
        if r - l < minimum or l < MIN_TAKE or r > data["duration"] - 1:
            continue
        if any(
            (c["kind"] == KIND and c["start"] < l and c["end"] >= r - 0.55)
            or (c.get("attempts") and c["start"] < r and c["end"] > l)
            for c in data["candidates"]
        ):
            continue
        start = max(l - LOOK_BACK, 0)
        end = min(r + LOOK_AHEAD, data["duration"])
        # Restrict this detector to a single continuous recording.
        if any(l <= t <= r for t in data["boundaries"]):
            continue
        start = max([start] + [v for v in data["boundaries"] if v < l])
        end = min([end] + [v for v in data["boundaries"] if v > r])
        options = [(a, b) for a, b in valleys if start <= a < b <= l - MIN_TAKE]
        if not options:
            continue
        # Give the model a concrete removable unit, separate from the preceding setup.
        # Prefer a clean phrase break over tiny intra-sentence valleys.
        pivot = next(
            ((a, b) for a, b in reversed(options) if b - a >= 0.65), options[-1]
        )
        rows = [row for row in data["rows"] if row[1] < end and row[2] > start]
        before = [
            row
            for row in rows
            if row[1] >= pivot[0] - 0.18 and row[2] > pivot[1] and row[2] <= l + 0.25
        ]
        following = [row for row in rows if row[1] >= l - 0.25 and row[2] > r]
        if not before or not any(row[1] < r + 6 for row in following):
            continue
        intro = [row for row in rows if row[2] <= pivot[0] + 0.18 and row[1] < pivot[0]]
        groups.append(
            {
                "id": len(groups) + 1,
                "gap": [l, r],
                "starts": [
                    {"id": i, "quiet": [a, b]} for i, (a, b) in enumerate(options, 1)
                ],
                "focusId": options.index(pivot) + 1,
                "setup": intro,
                "firstTake": before,
                "secondTake": following,
            }
        )
    return groups


def quote(rows, phrase, left, right):
    """Match one transcript window at a time so duplicate ASR windows cannot create evidence."""
    token = normalize(phrase)
    if len(token) < 4:
        return False
    windows = {}
    for window, start, end, words in rows:
        if (
            start >= left - 0.25
            and end <= right + 0.25
            and end > left
            and start < right
        ):
            windows.setdefault(window, []).append(normalize(words))
    return any(token in "".join(parts) for parts in windows.values())


def candidate(group, decision, plan, wave):
    if (
        decision["action"] != "retake"
        or decision["coverage"] != "full"
        or decision["unique"].strip()
    ):
        return None
    option = next((v for v in group["starts"] if v["id"] == decision["startId"]), None)
    if not option:
        return None
    a, b = option["quiet"]
    l, r = group["gap"]
    fps = plan["fps"]
    if not quote(group["setup"] + group["firstTake"], decision["before"], a, l):
        return None
    if not quote(group["secondTake"], decision["after"], l, r + LOOK_AHEAD):
        return None
    if np.count_nonzero(wave[round(b * 100) : round(l * 100)] >= -39) < 150:
        return None
    settings = defaults()
    head, _ = padding(wave, a, b, settings["sentence"])
    left = round((a + min(head, (b - a) * 0.65)) * fps)
    # The second take must begin in the quiet gap, with room for its onset.
    right = retake_in(wave, left, math.floor((r - 0.10) * fps), fps, settings)
    if (
        not a < left / fps < b
        or not l < right / fps < r
        or not 0 < left < right < plan["frames"]
    ):
        return None
    if any(left < t["at"] < right for t in plan.get("parts", [])):
        return None
    if any(locked(c) and c["start"] < right and c["end"] > left for c in plan["cuts"]):
        return None
    return {
        "kind": KIND,
        "start": left,
        "end": right,
        "enabled": False,
        "review": True,
        "text": decision["before"],
        "after": decision["after"],
        "note": decision["reason"],
        "clicks": sum(left / fps <= t < right / fps for t in plan.get("clicks", [])),
    }


def propose(plan, wave, groups, result):
    decisions = result["decisions"]
    if not isinstance(decisions, list) or sorted(v["id"] for v in decisions) != [
        v["id"] for v in groups
    ]:
        raise ValueError("整段复核的编号有遗漏或重复")
    cuts = list(plan["cuts"])
    backups = {}
    for v in sorted(decisions, key=lambda v: v["id"]):
        if any(
            not isinstance(v[k], str) or len(v[k]) > 600
            for k in ("before", "after", "reason", "unique")
        ):
            raise ValueError("整段复核的证据格式有误")
        group = groups[v["id"] - 1]
        item = candidate(group, v, plan, wave)
        if item is None:
            continue
        a = group["starts"][v["startId"] - 1]["quiet"][0]
        r = group["gap"][1]
        # Absorb the two pause candidates and all automatic cuts between them.
        # Never extend the spoken deletion beyond the selected quiet boundaries.
        inside = [
            c for c in cuts if c["start"] < item["end"] and c["end"] > item["start"]
        ]
        if any(
            locked(c)
            or c.get("recordingCue")
            or c["kind"] == KIND
            or c["start"] / plan["fps"] < a - 0.10
            or c["end"] / plan["fps"] > r
            for c in inside
        ):
            continue
        if any(
            c["start"] / plan["fps"] >= r
            and c["start"] / plan["fps"] < r + 1
            and c["enabled"]
            for c in cuts
        ):
            continue
        backups[(item["start"], item["end"])] = inside
        cuts = [c for c in cuts if c not in inside] + [item]
    return {**plan, "cuts": sorted(cuts, key=lambda c: c["start"])}, backups


def reconcile(plan, backups):
    """If either pass vetoes a new paragraph, keep the speech and only trim quiet pauses."""
    restored = []
    for c in plan["cuts"]:
        key = (c["start"], c["end"])
        if c["kind"] != KIND or key not in backups or c["enabled"]:
            restored.append(c)
            continue
        for old in backups[key]:
            # Only reinstate an original automatic pause, never a rejected speech deletion.
            if (
                old["kind"] == "停顿"
                and c["start"] <= old["end"]
                and old["start"] <= c["end"]
            ):
                if any(
                    t is not c and t["start"] < old["end"] and old["start"] < t["end"]
                    for t in plan["cuts"]
                ):
                    continue
                restored.append(
                    {
                        **old,
                        "review": False,
                        "enabled": True,
                        "agent": "cut",
                        "note": "保留讲解，只压缩停顿。",
                    }
                )
    return {**plan, "cuts": sorted(restored, key=lambda t: t["start"])}


def stats(groups, plan):
    """A merged retake can start earlier yet resolve the same reviewed gap."""
    endings = [
        c["end"] / plan["fps"]
        for c in plan["cuts"]
        if c["kind"] == KIND and c["enabled"] and not locked(c)
    ]
    return {
        "checked": len(groups),
        "applied": sum(
            any(g["gap"][0] <= end <= g["gap"][1] for end in endings) for g in groups
        ),
    }
