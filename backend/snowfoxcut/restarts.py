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
            or prev.get("recordingCue")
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
        c.pop("opening", None)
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


def _valley(wave, time, fps, radius=0.09):
    """Locate a narrow dip between syllables if no room tone is nearby."""
    choices = []
    for frame in range(round((time - radius) * fps), round((time + radius) * fps) + 1):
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


def phrase(rows, gaps, left, right, fps, *, lookback=10):
    """Try a full breath group before a restart, even if ASR joined two clauses.

    Approximate a split inside a row only for matching. The frame comes from
    the waveform and the Agent must check the actual trial before application.
    """

    def text(start, stop):
        windows = {}
        for row in rows:
            a, b = row["start"], row["end"]
            if (
                b <= start + 0.04
                or a >= stop - 0.04
                or b <= a
                or (b > stop + 0.15 and stop == left)
            ):
                continue
            value = normalize(row["text"])
            if not windows.get(row["window"]) and a > start + 0.48:
                continue
            if a < start - 0.1:
                value = value[round((start - a) / (b - a) * len(value)) :]
            if b > stop + 0.1:
                value = value[
                    : round((stop - max(a, start)) / (b - max(a, start)) * len(value))
                ]
            windows.setdefault(row["window"], []).append(value)
        return max(("".join(v) for v in windows.values()), key=len, default="")

    following = text(right, right + 12)
    if len(following) < 7:
        return None
    for a, b in reversed(gaps):
        if b - a < 0.18 or not 0.5 <= left - b <= lookback:
            continue
        first = text(b, left)
        if len(first) < 7:
            continue
        blocks = [
            m
            for m in SequenceMatcher(
                None, first, following[: len(first) + 12], autojunk=False
            ).get_matching_blocks()
            if m.size >= 2
        ]
        if len(blocks) < 2 or blocks[0].b > 5 or max(m.size for m in blocks) < 4:
            continue
        if sum(m.size for m in blocks) < max(7, len(first) * 0.42):
            continue
        previous = text(max(0, a - 4), a)
        if previous:
            return round((b - 0.06) * fps), first, following, previous
    return None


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
            match = _opening(rows, wave, gaps, l, r, fps) or phrase(
                rows, gaps, l, r, fps
            )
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


def abandoned_leads(plan, rows, wave):
    """Nominate an incomplete lead immediately before an already repeated opening."""
    fps = plan["fps"]
    minimum = values()["restart"]
    cuts = list(plan["cuts"])
    extra = []
    gaps = [(l, h) for l, h in spans(wave < -39) if h - l >= round(100 * minimum)]
    for index, c in enumerate(cuts):
        if (
            locked(c)
            or c["kind"] != "疑似重录"
            or c.get("restartGap")
            or (index + 1 < len(cuts) and "takeSeries" in cuts[index + 1])
        ):
            continue
        first, again = normalize(c.get("text", "")), normalize(c.get("after", ""))
        if len(first) < 4 or first[:4] != again[:4]:
            continue
        a, b = c["start"], c["end"]
        if not any(l <= round(b * 100 / fps) <= h for l, h in gaps):
            continue
        for prev, lead, opening_row in zip(rows, rows[1:], rows[2:], strict=False):
            if not prev["window"] == lead["window"] == opening_row["window"]:
                continue
            text = normalize(lead["text"])
            if not (
                4 <= len(text) <= 10
                and 0.4 <= lead["end"] - lead["start"] <= 2.5
                and abs(lead["end"] - a / fps) <= 0.18
                and abs(lead["end"] - opening_row["start"]) < 0.12
                and abs(prev["end"] - lead["start"]) <= 0.10
                and normalize(opening_row["text"]).startswith(first)
                and text[-2:] in first
                and text[-2:] in again
                and not any(
                    w in text for w in ("不", "没", "别", "仅", "只", "必须", "不能")
                )
                and not any(ch.isdigit() for ch in text)
            ):
                continue
            start = _valley(wave, lead["start"], fps, radius=0.14)
            if (
                start is None
                or start >= a
                or (index and cuts[index - 1]["end"] >= start)
                or any(start <= part["at"] < b for part in plan.get("parts", []))
            ):
                continue
            # The additional fragment is a separate vote. A veto must never erase
            # the original retake or move a locked boundary.
            extra.append(
                {
                    "kind": "重录",
                    "start": start,
                    "end": a,
                    "enabled": False,
                    "review": True,
                    "text": lead["text"],
                    "after": c["after"],
                    "priorEnding": prev["text"],
                    "leadFor": b,
                    "clicks": sum(start <= t * fps < a for t in plan.get("clicks", [])),
                }
            )
            break
    return {**plan, "cuts": sorted(cuts + extra, key=lambda c: c["start"])}


def guard_leads(plan, checks=()):
    cuts = plan["cuts"]
    for i, c in enumerate(cuts):
        if "leadFor" not in c or locked(c):
            continue
        c["listen"] = True
        nxt = cuts[i + 1] if i + 1 < len(cuts) else None
        if c["enabled"] and not (
            nxt
            and nxt["enabled"]
            and not locked(nxt)
            and nxt["kind"] in ("重录", "疑似重录")
            and (nxt["start"], nxt["end"]) == (c["end"], c["leadFor"])
        ):
            c.update(enabled=False, agent="keep", note="相邻重讲未确认，保留起句。")
            for check in checks:
                if (check["start"], check["end"]) == (c["start"], c["end"]):
                    check.update(enabled=False, verdict="unsure", reason=c["note"])


def finish_leads(plan, checks):
    guard_leads(plan, checks)
    result = []
    remaining = iter(plan["cuts"])
    for cut in remaining:
        if locked(cut) or "leadFor" not in cut:
            result.append(cut)
            continue
        c = cut.copy()
        c.pop("leadFor")
        if c["enabled"]:
            nxt = next(remaining)
            c.update(
                end=nxt["end"],
                text=c["text"] + " … " + nxt.get("text", ""),
                after=nxt.get("after", ""),
                clicks=c["clicks"] + nxt.get("clicks", 0),
            )
        result.append(c)
    return {**plan, "cuts": result}
