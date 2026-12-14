"""Frame decisions from source speech only. No access to existing timeline cuts."""

import difflib
import itertools
import math
import re

import numpy as np

from .media import envelope, spans
from .pacing import classify, defaults, edge_cuts, padding, retake_in, short_restart


def normalize(text):
    return re.sub(r"[^0-9a-z一-龥]", "", text.lower())


def find_restarts(rows, gaps):
    """Search for repeated starts, allowing partial takes across overlapping ASR windows."""
    choices = []
    for i, a in enumerate(rows):
        for b in rows[i + 1 : i + 12]:
            delta = b["start"] - a["start"]
            if not 0.65 < delta < 12 or b["start"] < a["end"] - 0.24:
                continue
            if a["window"] != b["window"] and a["end"] > b["window"] + 1:
                continue
            x, y = normalize(a["text"]), normalize(b["text"])
            if min(len(x), len(y)) < 3:
                continue
            match = difflib.SequenceMatcher(None, x, y, autojunk=False)
            prefix = match.get_matching_blocks()[0]
            shared = sum(block.size for block in match.get_matching_blocks())
            if prefix.a + prefix.b or prefix.size < 3:
                # A short abandoned phrase and a restart on the same discourse marker.
                if not (
                    x[0] == y[0] and x[0] in "那好这" and len(x) <= 9 and delta <= 4
                ):
                    continue
                shared = 0
            if shared and shared / len(x) < 0.8 and prefix.size < 4:
                continue
            # End of first take may be reported at the *beginning* of a pause.
            candidates = [
                (l, r)
                for l, r in gaps
                if l > a["start"] + 0.35
                and l <= b["start"] + 0.65
                and r <= b["end"] + 0.05
                and r > b["start"] - 0.55
            ]
            if not candidates or (
                not shared and candidates[-1][1] - candidates[-1][0] < 2.5
            ):
                continue
            _l, r = candidates[-1]
            for l2, r2 in gaps:
                if 0 <= l2 - r < 0.34 and r2 < b["end"] - 0.45:
                    r = r2
            choices.append(
                (a["start"], r, a["text"], b["text"], shared >= 7 and prefix.size >= 4)
            )
    return choices


def contextual_restarts(rows, gaps):
    """Review-only, fuzzy phrase repeats across ASR fragments, plus spoken corrections."""
    clean = []
    for row in sorted(rows, key=lambda x: (x["start"], -x["window"])):
        if row["end"] - row["start"] > 14 or not normalize(row["text"]):
            continue
        if clean and (
            row["start"] < clean[-1]["end"] - 0.4 or row["start"] == clean[-1]["start"]
        ):
            continue
        clean.append(row)
    proposals = []
    for i, a in enumerate(clean):
        x = normalize(a["text"])
        if (
            any(
                word in x
                for word in (
                    "这句话不要",
                    "这段不要",
                    "这句重来",
                    "刚才说错",
                    "再来一遍",
                )
            )
            and i > 0
        ):
            near = [(l, r) for l, r in gaps if a["end"] - 0.5 < l < a["end"] + 0.6]
            if near and a["start"] - clean[i - 1]["start"] < 5:
                proposals.append(
                    (
                        clean[i - 1]["start"],
                        near[0][1],
                        clean[i - 1]["text"] + " " + a["text"],
                        "",
                        False,
                    )
                )
        for j in range(i + 1, min(i + 7, len(clean))):
            b = clean[j]
            if not 0.7 < b["start"] - a["start"] < 10:
                continue
            left = "".join(r["text"] for r in clean[i:j])
            right = "".join(r["text"] for r in clean[j : j + 4])
            ltext = normalize(left)
            rtext = normalize(right)[: len(ltext) + 6]
            if not ltext or not rtext or ltext[0] != rtext[0]:
                continue
            matches = difflib.SequenceMatcher(
                None, ltext, rtext, autojunk=False
            ).get_matching_blocks()
            count = sum(m.size for m in matches)
            if not (
                count >= 8
                and count >= len(ltext) * 0.53
                or ltext.startswith("好的")
                and rtext.startswith("好的")
                and len(ltext) < 7
                or count >= 5
                and len(ltext) <= 14
                and any(
                    len(term) >= 3 and term in rtext
                    for term in re.findall("[a-z]+", ltext)
                )
            ):
                continue
            boundary = [
                (l, r)
                for l, r in gaps
                if l > a["start"] + 0.75
                and l <= b["start"] + 0.5
                and b["start"] - 0.45 < r < b["start"] + 5
            ]
            if boundary:
                proposals.append(
                    (a["start"], boundary[-1][1], left, right[: len(left) + 6], False)
                )
                break
    return proposals


def detect(x, rows, actions, fps, frames, *, recheck=None):
    settings = defaults()
    db = envelope(x)
    if np.percentile(db, 95) < -45:
        raise ValueError("未检测到可靠的讲解音量")
    threshold = float(np.clip(np.percentile(db, 95) - 24, -52, -39))
    quiet = db < threshold
    for l, r in spans(~quiet):
        if r - l <= 3 and np.max(db[l:r]) < threshold + 7:
            quiet[l:r] = True
    valleys = [(float(a) / 100, float(b) / 100) for a, b in spans(quiet) if b - a >= 7]
    pauses = [
        (a, b)
        for a, b in valleys
        if b - a >= settings["pause"] and a > 0.1 and b < frames / fps - 0.1
    ]
    out = []

    def add(a, b, kind, text="", after="", use=True):
        left = math.ceil(a * fps)
        right = math.floor(b * fps)
        if kind == "疑似重录" and 0 < left < right < frames:
            right = retake_in(db, left, right, fps, settings)
        if not 0 < left < right < frames or any(
            left <= c["end"] and right >= c["start"] for c in out
        ):
            return
        clicks = sum(left / fps < t < right / fps for t in actions)
        if kind != "停顿" and (clicks > 0 or b - a > 6):
            use = False
        out.append(
            {
                "start": left,
                "end": right,
                "kind": kind,
                "text": text,
                "after": after,
                "clicks": clicks,
                "enabled": bool(use),
                "review": not use,
            }
        )

    base = find_restarts(rows, pauses)
    extra = contextual_restarts(rows, pauses)
    # A spoken rejection can precede another false start. Keep both as one reviewable range.
    merged = []
    for a, b, t, u, sure in extra:
        if not u:
            for start, end, old, new, _ in base:
                if a < start < b < end < b + 8:
                    b, t, u = end, t + " " + old, new
            merged.append((a, b, t, u, False))
    for start, stop, t, u, sure in merged + base + extra:
        windows = [
            (l, r)
            for l, r in valleys
            if l - 0.40 <= start <= r + 0.13 and r < stop - 0.5
        ]
        if not windows:
            # Joined speech without a reliable boundary always requires review.
            i = round(start * 100)
            if i < 15 or i + 15 >= len(db):
                continue
            valley = i - 12 + int(np.argmin(db[i - 12 : i + 13]))
            if db[valley] < threshold:
                add(valley / 100, stop - 0.065, "疑似重录", t, u, False)
            continue
        l, r = min(
            windows,
            key=lambda q: (
                abs(q[0] - start)
                - min(0.3, q[1] - q[0])
                + (0.25 if q[0] > start + 0.1 and q[1] - q[0] < 0.75 else 0)
            ),
        )
        # Retain an initial inhale and land just before the new attack. Short valley -> midpoint.
        left = min(r - 0.06, l + 0.28) if r - l > 0.18 else (l + r) / 2
        add(left, stop - 0.065, "疑似重录", t, u, sure)
    # A full-length transcript can omit the first take altogether. A local pass
    # is optional for pure signal processing and cannot authorize speech deletion.
    if recheck is not None:
        for a, b in valleys:
            if not 0.65 <= b - a <= 5 or a < 0.4 or b > frames / fps - 0.35:
                continue
            if any(a < c["end"] / fps and b > c["start"] / fps for c in out):
                continue
            found = short_restart(recheck(x, a, b), a, b, valleys)
            if found:
                left, right, t, u, _ = found
                add(left, right, "疑似重录", t, u, False)

    # Flag adjacent pause pairs enclosing a possible abandoned short phrase.
    for (a, b), (l, r) in itertools.pairwise(pauses):
        if l - b < 0.32:
            add(a + 0.26, r - 0.27, "短声待查", use=False)
    for a, b in pauses:
        if any(a < c["end"] / fps and b > c["start"] / fps for c in out):
            continue
        before = max(
            (row for row in rows if row["end"] <= a + 0.3),
            key=lambda row: row["end"],
            default={},
        ).get("text", "")
        context = [
            row for row in rows if row["start"] < b + 0.25 and row["end"] > b - 0.15
        ]
        after = context[-1]["text"] if context else ""
        boundary = classify(before, after)
        # Silent operations use the same breath allowance as other pauses.
        left, right = padding(db, a, b, settings[boundary])
        if b - a - left - right < 0.15:
            continue
        add(
            a + left,
            b - right,
            "停顿",
            after=context[-1]["text"] if context else "",
            use=True,
        )
    for edge in edge_cuts(db, frames, fps, settings):
        if not any(
            edge["start"] <= c["end"] and edge["end"] >= c["start"] for c in out
        ):
            edge["clicks"] = sum(
                edge["start"] / fps < t < edge["end"] / fps for t in actions
            )
            out.append(edge)
    ordered = sorted(out, key=lambda c: c["start"])
    for prev, cur in itertools.pairwise(ordered):
        if cur["start"] - prev["end"] < 3 * fps:
            for c in (prev, cur):
                c.update(enabled=False, review=True)
    return ordered
