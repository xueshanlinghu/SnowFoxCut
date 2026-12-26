"""Find intervening takes from independent speech onsets, never from ASR overlap alone."""

import re
from difflib import SequenceMatcher
from itertools import pairwise
from os.path import commonprefix

import numpy as np

from .detect import normalize
from .media import spans
from .pacing import defaults
from .paragraph import KIND
from .protection import locked

RETAKES = {"疑似重录", "重录", KIND}


def earlier_context(rows, cuts, fps, start, text, redact, *, following=3):
    """Retrieve a few earlier excerpts that are still present in the proposed edit."""
    # Repeated product names and version numbers alone cannot establish coverage.
    query = re.sub("[a-z0-9]+", " ", normalize(text))
    scored = []
    for i, row in enumerate(rows):
        if row["end"] > start - 2:
            continue
        match = SequenceMatcher(
            None,
            query,
            re.sub("[a-z0-9]+", "_", normalize(row["text"])),
            autojunk=False,
        ).find_longest_match()
        if match.size < 4:
            continue
        section = []
        for r in rows[max(0, i - 2) : i + following + 1]:
            if r["window"] != row["window"] or r["end"] > start - 2:
                continue
            if any(
                c["start"] < r["end"] * fps and c["end"] > r["start"] * fps
                for c in cuts
            ):
                if r is row:
                    section = []
                    break
                if r["start"] < row["start"]:
                    section = []
                else:
                    break
            else:
                section.append(r)
        if not section:
            continue
        scored.append(
            (
                match.size,
                row["start"],
                section[0]["start"],
                section[-1]["end"],
                redact("".join(r["text"] for r in section))[:240],
            )
        )
    result = []
    for _, _, a, b, quote in sorted(scored, reverse=True):
        if not any(a < end and begin < b for begin, end, _ in result):
            result.append([a, b, quote])
        if len(result) == 5:
            break
    return sorted(result)


def _speech(rows, left, right):
    # Prefer the most complete single window. Do not join two overlapping decodes.
    windows = {}
    for row in rows:
        if (
            row["end"] <= left + 0.05
            or row["end"] > right + 0.35
            or row["start"] >= right
        ):
            continue
        if row["window"] not in windows and row["start"] > left + 0.85:
            continue
        windows.setdefault(row["window"], []).append(row["text"])
    return max(("".join(v) for v in windows.values()), key=len, default="")


def nominate(plan, rows, wave):
    """Keep surrounding candidates independent so vetoing a bridge restores only it."""
    fps = plan["fps"]
    minimum = defaults()["restart"]
    gaps = [
        (a / 100, b / 100)
        for a, b in spans(wave < -39)
        if b - a >= round(minimum * 100)
    ]
    cuts = plan["cuts"]
    extra = []
    for prev, nxt in pairwise(cuts):
        if (
            locked(prev)
            or locked(nxt)
            or prev["kind"] not in RETAKES
            or nxt["kind"] not in RETAKES
        ):
            continue
        if any("recordingCue" in c or "restartGap" in c for c in (prev, nxt)):
            continue
        a, b = prev["end"], nxt["start"]
        if not 1.2 * fps <= b - a <= 40 * fps or nxt["end"] - prev["start"] > 90 * fps:
            continue
        if any(
            prev["start"] < part["at"] < nxt["end"] for part in plan.get("parts", [])
        ):
            continue
        before = next(
            (r for l, r in gaps if l <= a / fps <= r and r - a / fps <= 0.55), None
        )
        after = next(
            (r for l, r in gaps if l <= b / fps <= r and b / fps - l <= 0.65), None
        )
        if (
            before is None
            or after is None
            or not any(
                l <= nxt["end"] / fps <= r and r - nxt["end"] / fps <= 0.55
                for l, r in gaps
            )
        ):
            continue
        take = _speech(rows, before, b / fps)
        later = _speech(rows, after, nxt["end"] / fps)
        limit = min(
            [plan["frames"] / fps, nxt["end"] / fps + 18]
            + [cut["start"] / fps for cut in cuts if cut["start"] >= nxt["end"]]
            + [
                part["at"] / fps
                for part in plan.get("parts", [])
                if part["at"] >= nxt["end"]
            ]
        )
        final = _speech(rows, nxt["end"] / fps, limit)
        if not take or not later or not final:
            continue
        shared = commonprefix([normalize(v) for v in (take, later, final)])
        if (
            len(shared) < 5
            or min(len(normalize(v)) for v in (take, later, final)) < len(shared) + 2
        ):
            continue
        if (
            np.count_nonzero(wave[round(before * 100) : round(b / fps * 100)] >= -39)
            < 100
        ):
            continue
        extra.append(
            {
                "start": a,
                "end": b,
                "kind": KIND,
                "enabled": False,
                "review": True,
                "text": take,
                "after": final,
                "clicks": sum(a <= t * fps < b for t in plan.get("clicks", [])),
                "takeSeries": {
                    "middle": take,
                    "following": later,
                    "final": final,
                    "finalStart": round(nxt["end"] / fps, 3),
                },
            }
        )
    # Multiple bridges can belong to one sequence. Compare all with its last take.
    for first, second in reversed(list(pairwise(extra))):
        if any(
            m["start"] == first["end"] and m["end"] == second["start"] for m in cuts
        ):
            first["takeSeries"].update(
                {k: second["takeSeries"][k] for k in ("final", "finalStart")}
            )
            first["after"] = second["after"]
    return {**plan, "cuts": sorted(cuts + extra, key=lambda c: c["start"])}


def evidence(c, plan, rows, redact):
    series = c.get("takeSeries")
    if not series:
        return {}
    data = {
        key: redact(value) if isinstance(value, str) else value
        for key, value in series.items()
    }
    data["earlierRetained"] = earlier_context(
        rows,
        plan["cuts"],
        plan["fps"],
        c["start"] / plan["fps"],
        series["middle"],
        redact,
    )
    return {"takeSeries": data}


def enforce(plan, checks=()):
    """Only cut an intermediate take if the same chain still reaches the final take."""
    cuts = plan["cuts"]
    for i in reversed(range(len(cuts))):
        c = cuts[i]
        series = c.get("takeSeries")
        if not series or locked(c):
            continue
        c["listen"] = True
        if not c["enabled"]:
            continue
        target = round(series["finalStart"] * plan["fps"])
        end = c["end"]
        for following in cuts[i + 1 :]:
            if following["start"] != end or not following["enabled"]:
                break
            if locked(following) or following["kind"] not in RETAKES:
                end = None
                break
            end = following["end"]
        if (
            not i
            or not cuts[i - 1]["enabled"]
            or locked(cuts[i - 1])
            or cuts[i - 1]["kind"] not in RETAKES
            or cuts[i - 1]["end"] != c["start"]
            or end != target
        ):
            reason = "相邻重录剪口已变化，保留中间一遍供试听。"
            c.update(enabled=False, agent="keep", note=reason)
            for check in checks:
                if (check["start"], check["end"]) == (c["start"], c["end"]):
                    check.update(enabled=False, verdict="unsure", reason=reason)


def finish(plan, checks):
    """Coalesce verified, contiguous takes for one seek, listen and undo operation."""
    enforce(plan, checks)
    result = []
    remaining = iter(plan["cuts"])
    for cut in remaining:
        if locked(cut):
            result.append(cut)
            continue
        c = cut.copy()
        c.pop("priorEnding", None)
        if c.pop("thirdTake", False) and c["enabled"] and result:
            prev = result[-1]
            if (
                prev["end"] == c["start"]
                and prev["enabled"]
                and not locked(prev)
                and prev["kind"] in RETAKES
                and "leadFor" not in prev
            ):
                result.pop()
                c.update(
                    start=prev["start"],
                    clicks=c["clicks"] + prev.get("clicks", 0),
                    text=(prev.get("text", "") + " … " + c["text"])[:3900],
                )
        series = c.pop("takeSeries", None)
        if not series or not c["enabled"]:
            result.append(c)
            continue
        # enforce() checked both neighbours and the complete suffix of this chain.
        left, right = result.pop(), next(remaining)
        group = (left, c, right)
        result.append(
            {
                **c,
                "start": left["start"],
                "end": right["end"],
                "agent": "cut",
                "text": " … ".join(part.get("text", "") for part in group)[:3900],
                "note": "连续重讲，保留最后一遍。" + c.get("note", ""),
                "clicks": sum(part.get("clicks", 0) for part in group),
            }
        )
    return {**plan, "cuts": result}


def trailing_take(plan, rows, wave, backups):
    """Three attempts separated by long pauses. The last gap may be marked as silence only."""
    fps = plan["fps"]
    minimum = round(defaults()["restart"] * 100)
    gaps = [(a / 100, b / 100) for a, b in spans(wave < -39) if b - a >= minimum]
    cuts = list(plan["cuts"])
    for i, (prev, pause) in enumerate(pairwise(plan["cuts"]), 1):
        if (
            locked(prev)
            or locked(pause)
            or prev["kind"] not in ("重录", "疑似重录")
            or prev.get("recordingCue")
            or "restartGap" in prev
            or pause["kind"] != "停顿"
            or not (pause["enabled"] or pause["review"])
        ):
            continue
        start, end = prev["end"], pause["end"]
        if not 3 * fps < end - start < 45 * fps:
            continue
        first = next(
            (
                (a, b)
                for a, b in gaps
                if a <= start / fps <= b and b - start / fps < 0.55
            ),
            None,
        )
        second = next(
            (
                (a, b)
                for a, b in gaps
                if a <= pause["start"] / fps < end / fps <= b and b - end / fps < 0.55
            ),
            None,
        )
        if not first or not second or first[1] + 2 > second[0]:
            continue
        limit = min(
            plan["frames"],
            end + 30 * fps,
            cuts[i + 1]["start"] if i + 1 < len(cuts) else plan["frames"],
        )
        if any(prev["start"] < p["at"] <= end for p in plan.get("parts", [])):
            continue
        limit = min([limit] + [p["at"] for p in plan.get("parts", []) if p["at"] > end])
        before = _speech(rows, prev["start"] / fps, first[0])
        middle = _speech(rows, first[1], second[0])
        final = _speech(rows, second[1], limit / fps)
        x, y, z = map(normalize, (before, middle, final))
        if len(commonprefix([x, y, z])) < 4 or min(len(y), len(z)) < 12:
            continue
        match = SequenceMatcher(None, y, z, autojunk=False)
        if sum(
            block.size for block in match.get_matching_blocks() if block.size >= 3
        ) < max(10, len(y) * 0.45):
            continue
        if (
            np.count_nonzero(
                wave[round(first[1] * 100) : round(second[0] * 100)] >= -39
            )
            < 180
        ):
            continue
        backups[start, end] = [pause]
        cuts[i] = {
            "kind": KIND,
            "enabled": False,
            "review": True,
            "start": start,
            "end": end,
            "text": middle,
            "after": final,
            "restartGap": round(second[1] - second[0], 2),
            "thirdTake": True,
            "clicks": sum(start <= t * fps < end for t in plan.get("clicks", [])),
        }
    return {**plan, "cuts": cuts}
