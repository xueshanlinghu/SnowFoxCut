"""Group interrupted openings before the model reviews individual pause cuts."""

from difflib import SequenceMatcher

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


def _valley(wave, time, fps):
    """Locate a narrow dip between syllables if no room tone is nearby."""
    choices = []
    for frame in range(round((time - 0.09) * fps), round((time + 0.09) * fps) + 1):
        k = round(frame * 100 / fps)
        if k < 14 or k + 14 > len(wave):
            continue
        core = wave[k - 2 : k + 2]
        if max(core) < -39:
            return None
        shoulder = min(max(wave[k - 14 : k - 3]), max(wave[k + 2 : k + 14]))
        if max(core) <= -31 and shoulder - max(core) >= 7 and min(core) <= -36:
            choices.append((np.mean(core), abs(frame / fps - time), frame))
    return min(choices)[2] if choices else None


def _opening(rows, wave, gaps, left, right, fps):
    for i, row in enumerate(rows):
        start = row["start"]
        if not i or not 0.35 <= left - start <= 6:
            continue
        prev = rows[i - 1]
        if prev["window"] != row["window"] or not 0 <= start - prev["end"] <= 0.45:
            continue
        window = [r for r in rows[i:] if r["window"] == row["window"]]
        before = [r for r in window if r["end"] <= left + 0.2]
        after = [
            r
            for r in window
            if r["end"] > right and r["start"] >= left - 0.2 and r["end"] <= right + 7
        ]
        if (
            not before
            or not after
            or left - before[-1]["end"] > 0.35
            or after[0]["start"] > right + 0.45
        ):
            continue
        first = "".join(r["text"] for r in before)
        again = "".join(r["text"] for r in after)
        x, y = normalize(first), normalize(again)
        blocks = SequenceMatcher(
            None, x, y[: len(x) + 5], autojunk=False
        ).get_matching_blocks()
        if len(y) <= len(x) or sum(m.size for m in blocks if m.size >= 2) < max(
            5, len(x) * 0.42
        ):
            continue
        head, tail = normalize(row["text"]), normalize(after[0]["text"])
        frame = None
        if (
            len(before) > 1
            and 2 <= len(head) <= 4
            and 2 <= len(tail) <= 4
            and head[-1] == tail[-1]
            and head[-1] in "呢呀啊嘛"
        ):
            # Only a separated short lead-in, never an ending within the previous sentence.
            if not any(l <= row["end"] + 0.04 <= r and r - l >= 0.18 for l, r in gaps):
                continue
            for l, r in gaps:
                if (
                    l + 0.10 <= start <= r + 0.04
                    and r - l >= 0.18
                    and r < row["end"] - 0.10
                ):
                    frame = round((r - 0.05) * fps)
                    break
        elif len(head) >= 5 and x[:2] == y[:2] and abs(prev["end"] - start) < 0.06:
            frame = _valley(wave, start, fps)
        if frame is not None:
            return frame, first, again, prev["text"]


def extend(plan, rows, wave, backups):
    """Promote a pause to a reversible restart candidate before either agent vote."""
    fps = plan["fps"]
    gaps = [(l / 100, r / 100) for l, r in spans(wave < -39) if r - l >= 18]
    minimum = values()["restart"]
    cuts = list(plan["cuts"])
    for i, c in enumerate(cuts):
        if locked(c) or c["kind"] != "停顿":
            continue
        for l, r in gaps:
            if r - l < minimum or not l <= c["start"] / fps < c["end"] / fps <= r:
                continue
            match = _opening(rows, wave, gaps, l, r, fps)
            if not match:
                break
            start, first, again, previous = match
            end = c["end"]
            if (
                start <= 0
                or (i and start <= cuts[i - 1]["end"])
                or end - start > 45 * fps
                or any(start <= p["at"] < end for p in plan.get("parts", []))
            ):
                break
            backups[start, end] = [c]
            cuts[i] = {
                "kind": "重录",
                "start": start,
                "end": end,
                "enabled": False,
                "review": True,
                "text": first,
                "after": again,
                "restartGap": round(r - l, 2),
                "priorEnding": previous,
                "clicks": sum(start <= t * fps < end for t in plan.get("clicks", [])),
            }
            break
    return {**plan, "cuts": cuts}
