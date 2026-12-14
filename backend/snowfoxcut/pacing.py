"""Conservative speech pacing. Durations are total pauses, not per-side padding."""

import json
import math
import re
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

from .media import spans


def defaults():
    values = json.loads(Path(__file__).with_suffix(".json").read_text())
    for k in ("clause", "sentence", "leading", "trailing"):
        n = values[k]
        if type(n) not in (int, float) or not (0.1 <= n <= 3.0) or round(n, 1) != n:
            raise ValueError(f"{k} 请使用 0.1 至 3.0 之间的一位小数")
    for key in ("retake_extra_frames", "retake_tight_extra_frames"):
        if type(values[key]) is not int or not 0 <= values[key] <= 15:
            raise ValueError(f"{key} 请使用 0 到 15 的整数帧数")
    return values


def classify(before, after):
    left = before.rstrip()
    if left.endswith(("。", "？", "！", "?", "!")):
        return "sentence"
    if left.endswith(
        (
            "，",
            "、",
            ",",
            "当中呢",
            "里面呢",
            "的时候呢",
            "情况下",
            "的话呢",
            "这个时候呢",
            "然后呢",
            "因为",
            "如果",
            "比如说",
        )
    ) or after.startswith(("所以呢", "也就是", "而且", "传递进来")):
        return "clause"
    return "sentence"


def padding(db, a, b, target):
    """Keep the breath on one side, and avoid adding another long silent tail."""
    buf = db[round(100 * a) : round(100 * b)]
    # Work above the floor of the recording rather than waiting for digital zero.
    floor = float(np.percentile(buf, 10))
    level = max(-55, min(-42, floor + 13))
    pulses = [(i, j) for i, j in spans(buf > level) if j - i >= 6]
    earlier = [j for i, j in pulses if i < 32 and j < min(65, len(buf) - 10)]
    later = [i for i, j in pulses if j > len(buf) - 24 and i > len(buf) - 60]
    head = target * 0.64
    tail = target - head
    if earlier:
        head = max(head, max(earlier) / 100 + 0.025)
        tail = max(0.035, target - head)
    elif later:
        tail = max(tail, (len(buf) - min(later)) / 100 + 0.02)
        head = max(0.06, target - tail)
    return float(head), float(tail)


def edge_cuts(db, frames, fps, settings):
    # Only shorten a genuinely quiet prefix/suffix, up to 3s, never cut into speech.
    db = db[: math.floor(frames / fps * 100)]
    voice = np.flatnonzero(db >= -46)
    if not len(voice):
        return []
    lead = math.floor((voice[0] / 100 - settings["leading"]) * fps + 1e-6)
    end = math.ceil(((voice[-1] + 1) / 100 + settings["trailing"]) * fps - 1e-6)
    out = []
    for start, stop, label in ((0, lead, "片头"), (end, frames, "片尾")):
        if 2 <= stop - start <= 3 * fps:
            out.append(
                {
                    "start": start,
                    "end": stop,
                    "kind": label,
                    "enabled": True,
                    "review": False,
                    "clicks": 0,
                    "text": "原录空白",
                    "after": "保留讲话前后的自然余量。",
                }
            )
    return out


def short_restart(words, a, b, valleys):
    """Look for a short, possibly interrupted phrase on either side of a real pause.
    Word times are only anchors; return boundaries from the waveform, not ASR alone.
    """

    def chars(start, end):
        return [
            (ch, t)
            for t, word in words
            if start <= t < end
            for ch in word.lower()
            if ch.isalnum()
        ]

    left = chars(a - 3.3, a + 0.08)
    right = chars(a + 0.08, b + 3.3)
    if not left or not right:
        return None
    x = "".join(ch for ch, _ in left)
    y = "".join(ch for ch, _ in right)
    # A repeated ending may be preceded by extra syllables on the abandoned take.
    for i in range(max(0, len(x) - 12), len(x) - 2):
        phrase = x[i:]
        if len(set(phrase)) < 3:
            continue
        for n in range(max(3, len(phrase) - 2), min(len(y), len(phrase) + 1) + 1):
            candidate = y[:n]
            if phrase[0] != candidate[0] or phrase[-2:] != candidate[-2:]:
                continue
            if SequenceMatcher(None, phrase, candidate, autojunk=False).ratio() < 0.79:
                continue
            begin = left[i][1]
            near = [
                (l, r)
                for l, r in valleys
                if l - 0.18 <= begin <= r + 0.1 and r <= a - 0.38 and r - l >= 0.11
            ]
            if near:
                l, r = min(near, key=lambda t: abs(t[0] - begin))
                return (max(l + 0.05, r - 0.055), b - 0.04, phrase, y[:18], False)
    return None


def retake_in(db, start, end, fps, settings):
    """Extend the second take into existing room tone, never into another syllable."""
    offset = round(end * 100 / fps)
    ahead = db[offset : offset + math.ceil(100 / fps)]
    tight = np.any(ahead >= -46)
    key = "retake_tight_extra_frames" if tight else "retake_extra_frames"
    # Prefer three extra frames when the first frame already contains the new onset.
    for n in range(settings[key], 0, -1):
        new = end - n
        if new <= start:
            continue
        extra = db[math.floor(new * 100 / fps) : offset]
        if len(extra) and np.max(extra) < -48:
            return new
    return end


def has_restart(segment, left, right):
    """A stopped first take and a separate, later repetition must straddle the join."""

    def words(rows):
        return re.sub(r"[\W_]+", "", "".join(row[2] for row in rows)).casefold()

    for q, w in segment["quiet"]:
        if w - q < 0.14 or q < left or not q - 0.04 <= right <= w + 0.04:
            continue
        # ASR windows may overlap. Never match a row with itself or another
        # transcription covering the same speech.
        before = [
            v for v in segment["rows"] if left - 0.7 <= v[0] < q and v[1] <= w + 0.1
        ]
        for first in before:
            after = [
                v for v in segment["rows"] if first[1] <= v[0] <= w + 5 and v[1] > w
            ]
            x, y = words([first]), words(after)
            if not x or not y:
                continue
            # Short abandoned openings can be rephrased after a clear stop.
            if (
                w - q >= 1.5
                and 3 <= len(x) <= 9
                and x[0] == y[0]
                and x[0] in "那好这"
                and len(y) > len(x)
            ):
                return True
            if (
                SequenceMatcher(None, x, y, autojunk=False).find_longest_match().size
                >= 3
            ):
                return True
    return False
