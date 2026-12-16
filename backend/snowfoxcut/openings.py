"""Find abandoned starts in the original recording, before silence is shortened."""

import subprocess
from pathlib import Path

import numpy as np

from .detect import normalize
from .media import spans
from .protection import locked
from .settings import values


def screen_change(part, fps, start, end):
    """Return only the time of a large change. No frames leave the machine."""
    if not part.get("path") or not Path(part["path"]).is_file():
        return None
    offset = start + (part.get("offset", 0) - part["at"]) / fps
    try:
        raw = subprocess.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-threads",
                "2",
                "-ss",
                str(max(0, offset)),
                "-i",
                str(part["path"]),
                "-map",
                "0:v:0",
                "-t",
                str(min(12, end - start)),
                "-an",
                "-vf",
                "fps=4,scale=128:72:flags=fast_bilinear,format=gray",
                "-f",
                "rawvideo",
                "-",
            ],
            timeout=8,
            stderr=subprocess.DEVNULL,
        )
        frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 128 * 72)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if len(frames) < 2:
        return None
    delta = np.mean(np.abs(np.diff(frames.astype(np.int16), axis=0)) > 22, axis=1)
    if delta.max() >= 0.1:
        return round(start + (int(delta.argmax()) + 1) / 4, 2)


def _short(rows, gaps, index):
    """Require a separate voiced island and a matching, independently timed ASR row."""
    left, right = gaps[index]
    prior, onset = gaps[index - 1]
    if not 0.08 <= left - onset <= 1.4:
        return
    for i, row in enumerate(rows):
        if not i or not (
            prior - 0.12 <= row["start"] <= onset + 0.08
            and abs(row["end"] - left) <= 0.22
        ):
            continue
        prev = rows[i - 1]
        if prev["window"] != row["window"] or prev["end"] > onset + 0.04:
            continue
        following = [
            r["text"]
            for r in rows[i + 1 :]
            if r["window"] == row["window"]
            and left - 0.22 <= r["start"] < right + 4
            and right < r["end"] <= right + 10
        ]
        again = "".join(following)
        first = row["text"]
        word, following_text = normalize(first), normalize(again)
        if not word or not following_text or any(c.isdigit() for c in word):
            continue
        # Recover a detached first syllable before a longer interrupted attempt.
        if index >= 2 and i >= 2:
            a, b = gaps[index - 2]
            prefix = normalize(prev["text"])
            if (
                rows[i - 2]["window"] == row["window"]
                and 0.08 <= prior - b <= 0.55
                and a - 0.1 <= prev["start"] <= b + 0.06
                and abs(prev["end"] - prior) <= 0.16
                and 1 <= len(prefix) <= 2
                and following_text.startswith(prefix)
                and any(word[j : j + 2] in following_text for j in range(len(word) - 1))
            ):
                return (
                    b,
                    prev["text"] + first,
                    again,
                    rows[i - 2]["text"],
                    "interrupted",
                )
        # Echoes of an intact ending and short questions often convey emphasis.
        if normalize(prev["text"]).endswith(word) or first.rstrip().endswith(
            ("？", "?")
        ):
            continue
        if (
            len(word) <= 4
            and left - onset <= 0.95
            and not any(ch in word for ch in "不没别勿")
        ):
            return onset, first, again, prev["text"], "isolated"


def _expanded(c, rows, gaps, index, fps):
    """A new take may reorder the same details before repeating its last clause."""
    left, right = gaps[index]
    pivot = c["start"] / fps
    if not 0.4 <= left - pivot <= 4:
        return
    after = [
        r
        for r in rows
        if left - 0.3 <= r["start"] <= right + 0.35 and right < r["end"] <= right + 5
    ]
    if not after:
        return
    again = "".join(
        r["text"]
        for r in rows
        if r["window"] == after[-1]["window"]
        and after[-1]["start"] <= r["start"] < right + 9
        and r["end"] <= right + 12
    )
    y = normalize(again)
    if len(normalize(c.get("text", ""))) < 4 or normalize(c["text"])[-4:] not in y:
        return
    # Find a preceding breath with at least two distinct, covered details
    # before the existing candidate. Do not stitch overlapping ASR windows.
    for a, b in gaps[:index]:
        if not 1 <= pivot - b <= 9 or b - a < 0.24:
            continue
        for i, row in enumerate(rows):
            if (
                not i
                or not a - 0.14 <= row["start"] <= b + 0.06
                or rows[i - 1]["window"] != row["window"]
            ):
                continue
            earlier = [
                r
                for r in rows[i:]
                if r["window"] == row["window"] and r["end"] <= pivot + 0.15
            ]
            if not earlier or abs(earlier[-1]["end"] - pivot) > 0.2:
                continue
            shared = {
                normalize(r["text"])[-4:]
                for r in earlier
                if len(normalize(r["text"])) >= 4
            }
            covered = {s for s in shared if s in y}
            if len(covered) >= 2 and len(set("".join(covered))) >= 6:
                return (
                    b,
                    "".join(r["text"] for r in earlier) + c["text"],
                    again,
                    rows[i - 1]["text"],
                    "expanded",
                )


def nominate(plan, rows, wave, backups):
    fps = plan["fps"]
    gaps = [(int(l) / 100, int(r) / 100) for l, r in spans(wave <= -39) if r - l >= 18]
    minimum = values()["restart"]
    cuts = list(plan["cuts"])
    for i, c in enumerate(cuts):
        if (
            locked(c)
            or c.get("restartGap")
            or c.get("editId")
            or c["kind"] not in ("停顿", "短声待查", "疑似重录")
        ):
            continue
        end = c["end"]
        for j, (l, r) in enumerate(gaps):
            if not j or r - l < minimum or not l < end / fps <= r:
                continue
            if c["kind"] == "疑似重录":
                found = _expanded(c, rows, gaps, j, fps)
            elif l <= c["start"] / fps:
                found = _short(rows, gaps, j)
            else:
                continue
            if not found:
                continue
            onset, first, again, previous, mode = found
            start = round((onset - 0.08) * fps)
            if (
                start <= 0
                or start >= c["start"]
                or end - start > 45 * fps
                or (i and start <= cuts[i - 1]["end"])
                or not previous
                or any(start <= p["at"] < r * fps for p in plan.get("parts", []))
            ):
                continue
            context = {
                "mode": mode,
                "onset": round(onset, 2),
                "lastSound": l,
                "nextOnset": r,
            }
            part = next(
                (
                    p
                    for p in plan.get("parts", [])
                    if p["at"] <= start and r * fps <= p["at"] + p.get("frames", 0)
                ),
                None,
            )
            if part and mode != "expanded":
                change = screen_change(
                    part,
                    fps,
                    max(part["at"] / fps, onset - 0.5),
                    min((part["at"] + part["frames"]) / fps, r + 0.4),
                )
                if change is not None:
                    context["screenChange"] = change
            if mode == "isolated" and not (
                normalize(again).startswith(normalize(first))
                or "screenChange" in context
                or normalize(first).startswith(
                    ("那", "好", "所以", "然后", "接下来", "我们", "这个")
                )
            ):
                continue
            backups[start, end] = [c]
            cuts[i] = {
                "kind": "重录",
                "start": start,
                "end": end,
                "enabled": False,
                "review": True,
                "text": first,
                "after": again,
                "priorEnding": previous,
                "restartGap": round(r - l, 2),
                "opening": context,
                "clicks": sum(start <= t * fps < end for t in plan.get("clicks", [])),
            }
            break
    return {**plan, "cuts": cuts}


def bridge(plan, wave, backups, recognize):
    """Recheck a tiny sound left between two long pauses, without long silent ASR padding."""
    fps = plan["fps"]
    minimum = max(1.5, values()["restart"])
    out = []
    for c in plan["cuts"]:
        prev = out[-1] if out else None
        if (
            not prev
            or any(
                locked(item)
                or item["kind"] != "停顿"
                or item.get("editId")
                or item["end"] - item["start"] < minimum * fps
                for item in (prev, c)
            )
            or not 0 < c["start"] - prev["end"] <= 1.6 * fps
        ):
            out.append(c)
            continue
        a, b = prev["start"], c["end"]
        if b - a > 45 * fps or any(a <= p["at"] < b for p in plan.get("parts", [])):
            out.append(c)
            continue
        first = round(100 * a / fps)
        sound = np.flatnonzero(wave[first : round(100 * b / fps)] >= -39)
        if not len(sound) or not 7 <= sound[-1] - sound[0] + 1 <= 45:
            out.append(c)
            continue
        onset, off = (first + int(sound[0])) / 100, (first + int(sound[-1]) + 1) / 100
        if not (prev["end"] / fps <= onset < off <= c["start"] / fps):
            out.append(c)
            continue
        word = normalize(recognize(onset - 0.5, off + 0.5))
        if word not in ("嗯", "呃", "额", "啊", "唔"):
            out.append(c)
            continue
        backups[a, b] = [prev, c]
        out[-1] = {
            "kind": "短声待查",
            "start": a,
            "end": b,
            "enabled": False,
            "review": True,
            "text": word,
            "after": c.get("after", ""),
            "restartGap": round(b / fps - off, 2),
            "opening": {"mode": "filler", "onset": onset, "lastSound": off},
            "clicks": sum(a <= t * fps < b for t in plan.get("clicks", [])),
        }
    return {**plan, "cuts": out}
