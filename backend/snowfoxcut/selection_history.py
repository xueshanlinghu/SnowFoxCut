"""Recover rejected full-review boundaries in the current, retained selection."""

import json
import re

import numpy as np

from . import takes
from .detect import normalize
from .protection import inserts, locked, overlaps
from .render import kept


def _rejected(folder, plan):
    """Read only the accepted run for this recording and timebase. Old caches are optional."""
    run = plan.get("reviewRun")
    if not isinstance(run, str) or not re.fullmatch(r"\d{8}-\d{6}-\d{6}", run):
        return []
    archive = folder / "reviews" / run
    try:
        accepted = json.loads((archive / "accepted.json").read_bytes())
        trial = json.loads((archive / "trial.json").read_bytes())
        checks = json.loads((archive / "join-validated.json").read_bytes())
        if (
            not plan.get("version")
            or accepted.get("reviewRun") != run
            or any(
                record[k] != plan[k]
                for record in (trial, accepted)
                for k in ("version", "frames", "fps")
            )
        ):
            return []
        rejected = {
            (v["start"], v["end"])
            for v in checks
            if v["enabled"] is False and v["verdict"] in ("loss", "unsure")
        }
        return [
            c
            for c in trial["cuts"]
            if c["enabled"]
            and c["kind"] in takes.RETAKES
            and not locked(c)
            and not c.get("editId")
            and (c["start"], c["end"]) in rejected
            and type(c["start"]) is int
            and type(c["end"]) is int
            and 0 <= c["start"] < c["end"] < plan["frames"]
        ]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []


def candidates(folder, plan, packet, wave):
    """Only a complete remaining take can be retried. Never clip speech to fit a selection."""
    rejected = _rejected(folder, plan)
    if not rejected:
        return []
    fps = plan["fps"]
    pieces = list(kept(plan))
    result = []
    for cut in rejected:
        a, resume = cut["start"], cut["end"]
        if any(a < p["at"] <= resume for p in plan.get("parts", [])) or any(
            a < end and resume > start for start, end in inserts(plan)
        ):
            continue
        if any(
            (locked(c) or c.get("editId")) and overlaps(c, cut) for c in plan["cuts"]
        ):
            continue
        visible = [
            (max(a, l), min(resume, r)) for l, r in pieces if l < resume and r > a
        ]
        if len(visible) != 1 or not any(l <= resume < r for l, r in pieces):
            continue
        left, right = visible[0]
        if left != a or not any(
            s["bounds"][0] <= left < right <= s["bounds"][1] for s in packet["segments"]
        ):
            continue
        # An existing automatic pause may already cover the tail of the old trial.
        # Reject changed joins, hidden words and any evidence from deleted speech.
        if right != resume:
            if not any(
                c["enabled"]
                and c["kind"] in ("停顿", "长停顿")
                and c["start"] == right
                and c["end"] == resume
                for c in plan["cuts"]
            ):
                continue
            gap = wave[round(right * 100 / fps) : round(resume * 100 / fps)]
            if not len(gap) or np.max(gap) >= -39:
                continue

        def words(lo, hi):
            return "".join(
                text
                for s in packet["segments"]
                for start, end, text in s["rows"]
                if start * fps >= lo - 1 and end * fps <= hi + 1
            )[:400]

        first = words(left, right)
        again = words(resume, resume + 20 * fps)
        if not normalize(again):
            # A selection may stop on the join. In this case only the
            # five-second right context of that join is available.
            again = next(
                (
                    j["right"]
                    for j in packet.get("joins", [])
                    if j["seam"] == [right, resume]
                    and j.get("originalQuietMs")
                    and j.get("right")
                ),
                "",
            )
        if not normalize(first) or not normalize(again):
            continue
        if not _quiet(wave, fps, left, left) or not _quiet(wave, fps, right, right):
            continue
        result.append(
            {
                "start": left,
                "end": right,
                "resume": resume,
                "first": first,
                "again": again,
                "priorEnding": words(max(0, left - 5 * fps), left),
                "history": True,
                **({"restartGap": cut["restartGap"]} if "restartGap" in cut else {}),
            }
        )
    return result


def _quiet(wave, fps, a, b):
    lo, hi = sorted((a, b))
    start = max(0, round(lo * 100 / fps) - 1)
    stop = round(hi * 100 / fps) + 1
    return stop <= len(wave) and stop > start and np.max(wave[start:stop]) < -39


def combine(local, history, wave, fps):
    """Prefer a precise archived edge only when the fresh take spans the same speech."""
    usable = []
    for prior in history:
        matches = [c for c in local if overlaps(c, prior)]
        if not matches or (
            len(matches) == 1
            and all(
                _quiet(wave, fps, matches[0][edge], prior[edge])
                for edge in ("start", "end", "resume")
            )
        ):
            usable.append(prior)
    return sorted(
        usable + [c for c in local if not any(overlaps(c, prior) for prior in usable)],
        key=lambda c: c["start"],
    )
