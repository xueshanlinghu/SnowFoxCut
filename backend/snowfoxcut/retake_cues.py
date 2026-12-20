"""Locate isolated recording directions and consecutive takes on the source clock."""

import itertools
import math
import re

from . import pacing
from .detect import normalize
from .media import spans
from .protection import locked
from .render import kept

# An isolated utterance can nominate a cut. A quotation in a sentence cannot.
_DIRECTION = re.compile(
    r"(?:好|那|啊|我|我们|先|这儿|这里|刚才|前面|刚刚|说错了|讲错了)*"
    r"(?:(?:这|那|上)(?:一)?(?:小)?(?:段|句|部分)(?:话)?)?"
    r"(?:重新录(?:制)?|重录|重来|重新讲|重新说|再录|再来一遍|不要了)"
    r"(?:一下|一遍|一次|过|这(?:一)?(?:小)?(?:段|句|部分)(?:话)?)?(?:啊|吧|了)?"
)


_TRADITIONAL = str.maketrans("現兩個錄這講說來", "现两个录这讲说来")


def direction(text):
    word = normalize(text).translate(_TRADITIONAL)
    return word not in ("不要了", "重来") and bool(_DIRECTION.fullmatch(word))


def _head(text):
    return (
        re.sub(r"^(?:那|好|啊)+", "", normalize(text))
        .translate(_TRADITIONAL)
        .replace("呢", "")
    )


def _same(a, b):
    x, y = _head(a), _head(b)
    return len(x) >= 5 and x[:5] == y[:5]


def _gaps(wave, minimum):
    gaps = []
    for a, b in spans(wave < -39):
        if b - a < round(minimum * 100):
            continue
        # A weak click can split one waiting period in two.
        if gaps and a - gaps[-1][1] <= 6 and max(wave[gaps[-1][1] : a]) < -32:
            gaps[-1] = (gaps[-1][0], int(b))
        else:
            gaps.append((int(a), int(b)))
    return [(a / 100, b / 100) for a, b in gaps]


def _seeds(rows, gaps):
    """Use ASR for hints only. Long silence often belongs to the next row."""
    hints = set()
    starts = []
    # Include the final opening even if no further long pause follows it.
    for i, ((_, a), (b, _)) in enumerate(
        itertools.pairwise([*gaps, (math.inf, math.inf)])
    ):
        nearby = [r for r in rows if r["start"] < b + 0.12 and r["end"] > a - 0.15]
        if b - a <= 4 and any(direction(r["text"]) for r in nearby):
            hints.add(i)
        # Independent starts around a long break are worth checking even
        # when the full transcript has collapsed a recording direction.
        first = [
            r["text"]
            for r in nearby
            if r["start"] <= a + 0.45 and a < r["end"] <= b + 0.4
        ]
        starts.append(max(first, key=len, default=""))
    for i, start in enumerate(starts):
        if len(_head(start)) >= 5 and any(
            _same(start, other) for other in starts[i + 1 : i + 4]
        ):
            hints.add(i)
    return hints


def _groups(gaps, seeds, recognize, duration):
    decoded = {}

    def speech(i):
        if i not in decoded:
            start = gaps[i][1]
            end = gaps[i + 1][0] if i + 1 < len(gaps) else duration
            decoded[i] = recognize(
                max(0, start - 0.32), min(duration, end + 0.32, start + 13.32)
            ).strip()
        return decoded[i]

    used = set()
    for seed in sorted(seeds):
        if seed in used:
            continue
        # Start with the take immediately before a cue, or a repeated opening.
        if direction(speech(seed)):
            first = seed - 1
        else:
            first = seed
        if first < 0 or not speech(first):
            first = seed
        while (
            first > 0
            and gaps[seed][1] - gaps[first - 1][1] < 60
            and _same(speech(first), speech(first - 1))
        ):
            first -= 1
        last = first
        cues = []
        if direction(speech(first)):
            cues.append(first)
        for j in range(first + 1, min(first + 9, len(gaps))):
            if gaps[j][1] - gaps[first][0] > 90:
                break
            if direction(speech(j)):
                cues.append(j)
            elif _same(speech(first), speech(j)):
                last = j
            else:
                break
        if last > first and (cues or last - first >= 2):
            # Do not stop at a short start immediately followed by another cue.
            if any(k > last for k in cues) or len(_head(speech(last))) < 8:
                continue
            used.update(range(first, last))
            yield first, last, [speech(i) for i in range(first, last + 1)]
        elif seed in cues and seed + 1 < len(gaps):
            used.add(seed)
            yield seed, seed + 1, [speech(seed), speech(seed + 1)]


def nominate(plan, rows, wave, recognize):
    """Replace overlapping machine suggestions by one reversible, exact-boundary vote."""
    fps = plan["fps"]
    profile = pacing.defaults()
    gaps = _gaps(wave, profile["restart"])
    seeds = _seeds(rows, gaps)
    cuts = list(plan["cuts"])
    for first, last, words in _groups(gaps, seeds, recognize, plan["frames"] / fps):
        l, onset = gaps[first]
        stop, r = gaps[last]
        if (
            not words[-1]
            or direction(words[-1])
            or l <= 0
            or r >= plan["frames"] / fps
            or r - l > 90
        ):
            continue
        head, _ = pacing.padding(wave, l, onset, profile["sentence"])
        _, tail = pacing.padding(wave, stop, r, profile["sentence"])
        a = math.ceil((l + head) * fps)
        b = math.floor((r - max(tail, 0.1)) * fps)
        if not l * fps < a < onset * fps or not stop * fps < b < r * fps:
            continue
        if any(l * fps <= part["at"] <= r * fps for part in plan.get("parts", [])):
            continue
        inside = [c for c in cuts if c["start"] < b and a < c["end"]]
        # An older candidate may include a separate interrupted opening before
        # the first long gap. Leave that chain to the existing retake detector.
        if not any(direction(word) for word in words[:-1]) and any(
            c["start"] < l * fps and "重录" in c["kind"] for c in inside
        ):
            continue
        if any(
            locked(c)
            or c.get("editId")
            or c.get("recordingCue")
            or (c["start"] < a and c["end"] > onset * fps)
            or c["end"] > r * fps
            for c in inside
        ):
            continue
        # An original local pause already reserves space for the next syllable.
        for c in inside:
            if c["kind"] == "停顿" and stop * fps <= c["start"] < c["end"] <= r * fps:
                b = min(b, c["end"])
        if not stop * fps < b < r * fps:
            continue
        evidence = [
            {
                "start": gaps[i][1],
                "end": gaps[i + 1][0],
                "text": words[i - first],
                "direction": direction(words[i - first]),
            }
            for i in range(first, last)
        ]
        item = {
            "start": a,
            "end": b,
            "kind": "重录",
            "text": " … ".join(words[:-1])[:500],
            "after": words[-1][:240],
            "recordingCue": evidence,
            "enabled": False,
            "review": True,
            "clicks": sum(a <= t * fps < b for t in plan.get("clicks", [])),
        }
        cuts = [c for c in cuts if c not in inside] + [item]
    return {**plan, "cuts": sorted(cuts, key=lambda c: c["start"])}


def evidence(cut, redact):
    if not cut.get("recordingCue"):
        return {}
    return {
        "attempts": [
            {**item, "text": redact(item["text"])} for item in cut["recordingCue"]
        ],
        "finalOpening": redact(cut["after"]),
    }


def residual(text, final):
    """Check the actual join for a direction or two copies of the final opening."""
    words = normalize(text).translate(_TRADITIONAL)
    if re.search(
        "重新录|重录这|这(?:一)?(?:小)?段重来|这(?:一)?(?:小)?段不要了", words
    ):
        return True
    opening = _head(final)[:6]
    return len(opening) >= 5 and _head(text).count(opening) > 1


def finish(plan, checks):
    """Keep a single reversible audition marker for the entire group."""
    for c in plan["cuts"]:
        if locked(c) or not c.get("recordingCue"):
            continue
        c.pop("recordingCue")
        c["listen"] = True
        if c["enabled"]:
            check = next(
                j for j in checks if (j["start"], j["end"]) == (c["start"], c["end"])
            )
            c["note"] = check["reason"]


def remaining(plan, rows, wave, groups):
    """Audit the final kept frames, including rejected or only partially covered cues.

    Use independently timed sound when available. A coarse ASR interval can
    contain a long pause, so only report it if voiced frames actually survive.
    """
    fps = plan["fps"]
    intervals = list(kept(plan))
    flags = []

    def flag(start, end, reason):
        for a, b in intervals:
            left = max(a, math.floor(start * fps))
            right = min(b, math.ceil(end * fps))
            if right <= left:
                continue
            sound = wave[round(left * 100 / fps) : round(right * 100 / fps)]
            if (sound >= -39).sum() < 8:
                continue
            if any(
                item["start"] * fps < right and left < item["end"] * fps
                for item in flags
            ):
                return
            flags.append({"start": left / fps, "end": right / fps, "reason": reason})
            return

    for group in groups:
        flag(
            group[0]["start"],
            group[-1]["end"],
            "可能残留录制提示或重复起句，请试听核对。",
        )
    for row in rows:
        if not direction(row["text"]):
            continue
        if any(
            item["direction"]
            and item["start"] < row["end"]
            and row["start"] < item["end"]
            for group in groups
            for item in group
        ):
            continue
        flag(row["start"], row["end"], "疑似口头重录提示仍在成片中，请核对是否为讲解。")
    return flags
