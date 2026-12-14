"""Group interrupted openings before the model reviews individual pause cuts."""

import numpy as np

from .detect import normalize
from .media import spans
from .protection import locked
from .settings import values


def opening(rows, first, last, onset):
    # One ASR window at a time. The following phrase often starts at the
    # beginning of the silence according to Whisper, not at acoustic onset.
    groups = {}
    for row in rows:
        if (
            row["start"] < first - 0.35
            or row["end"] <= onset
            or row["end"] > last + 0.25
        ):
            continue
        if row["window"] not in groups and row["start"] > onset + 0.6:
            continue
        groups.setdefault(row["window"], []).append(row["text"])
    return ["".join(values) for values in groups.values()]


def match(rows, before, gap, limit):
    a, b = before
    l, r = gap
    choices = []
    for x in opening(rows, a, l, b):
        for y in opening(rows, l, min(r + 10, limit), r):
            left, right = normalize(x), normalize(y)
            if not (
                3 <= len(left) and len(right) > len(left) and left[:2] == right[:2]
            ):
                continue
            choices.append((x, y))
    return max(choices, key=lambda pair: len(pair[0]) + len(pair[1]), default=None)


def group(plan, rows, wave):
    """Propose one reversible cut from the start of a failed take to the final take."""
    fps = plan["fps"]
    valleys = [
        (float(a) / 100, float(b) / 100) for a, b in spans(wave < -39) if b - a >= 40
    ]
    minimum = values()["restart"]
    cuts = []
    backups = {}
    for current in plan["cuts"]:
        prev = cuts[-1] if cuts else None
        if (
            not prev
            or locked(prev)
            or locked(current)
            or prev["kind"] not in ("停顿", "疑似重录", "重录")
            or current["kind"] != "停顿"
        ):
            cuts.append(current)
            continue
        start, end = prev["start"], current["end"]
        left = next((v for v in valleys if v[0] <= prev["end"] / fps <= v[1]), None)
        right = next(
            (v for v in valleys if v[0] <= current["start"] / fps < end / fps <= v[1]),
            None,
        )
        if (
            not left
            or not right
            or right[1] - right[0] < minimum
            or not 0.2 <= right[0] - left[1] < 5
            or (end - start) / fps > 45
        ):
            cuts.append(current)
            continue
        if any(
            start / fps < t["at"] / fps < end / fps
            and not any(a <= t["at"] / fps <= b for a, b in (left, right))
            for t in plan.get("parts", [])
        ):
            cuts.append(current)
            continue
        pair = match(rows, left, right, plan["frames"] / fps)
        if not pair:
            cuts.append(current)
            continue
        first, again = pair
        # Use previously padded edges. A provisional retake can stop at an
        # intermediate false start, so test the whole chain against the last take.
        prior = backups.pop((prev["start"], prev["end"]), [prev])
        backups[start, end] = prior + [current]
        cuts[-1] = {
            "kind": "重录",
            "start": start,
            "end": end,
            "enabled": False,
            "review": True,
            "text": first,
            "after": again,
            "restartGap": round(right[1] - right[0], 2),
            "clicks": sum(start <= t * fps < end for t in plan.get("clicks", [])),
        }
    return {**plan, "cuts": cuts}, backups


def finish(plan, backups, wave):
    """On veto keep the speech. Only restore pre-existing cuts proven silent."""
    cuts = []
    for c in plan["cuts"]:
        original = backups.get((c["start"], c["end"]))
        if not original:
            cuts.append(c)
            continue
        c.pop("restartGap", None)
        if c["enabled"]:
            c["listen"] = True
            cuts.append(c)
            continue
        for old in original:
            first, last = old["start"], old["end"]
            section = wave[
                round(first * 100 / plan["fps"]) : round(last * 100 / plan["fps"])
            ]
            quiet = (
                old["kind"] == "停顿"
                and len(section) > 0
                and bool(np.max(section) < -39)
            )
            cuts.append(
                {
                    **old,
                    "enabled": quiet,
                    "review": False,
                    "listen": not quiet,
                    "agent": "cut" if quiet else "keep",
                    "note": "保留口播，仅压缩静音。"
                    if quiet
                    else "连续重录未获确认，保留原录。",
                }
            )
    return {**plan, "cuts": cuts}
