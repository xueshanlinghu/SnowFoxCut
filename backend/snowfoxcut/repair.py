"""One narrower trial after an over-broad paragraph cut loses speech."""

import numpy as np

from . import join, paragraph
from .detect import normalize
from .library import save
from .media import spans
from .pacing import defaults, padding
from .protection import locked


def _anchor(rows, phrase, start, stop):
    """Locate the quoted false start without combining overlapping ASR windows."""
    target = normalize(phrase)
    if len(target) < 4:
        return
    for i, row in enumerate(rows):
        if not start < row["start"] < stop or not normalize(row["text"]):
            continue
        previous = rows[i - 1] if i else None
        if not previous or previous["window"] != row["window"]:
            continue
        text = ""
        for part in rows[i:]:
            if part["window"] != row["window"] or part["end"] > stop + 0.25:
                break
            text += normalize(part["text"])
            if text.startswith(target):
                yield previous, row
                break
            if not target.startswith(text):
                break


def narrower(plan, cut, rows, wave):
    """Keep the original in-point of the final take. Move only the start of deletion."""
    fps = plan["fps"]
    a, b = cut["start"], cut["end"]
    if any(a <= p["at"] < b for p in plan.get("parts", [])):
        return None
    gaps = [
        (int(l) / 100, int(r) / 100)
        for l, r in spans(wave < -39)
        if r - l >= 18 and a * 100 < l * fps < b * 100
    ]
    if not gaps:
        return None
    stop, onset = gaps[-1]
    profile = defaults()
    if not stop < b / fps < onset or onset - stop < profile["paragraph"]:
        return None
    options = {}
    for prev, row in _anchor(rows, cut.get("text", ""), a / fps, stop):
        for l, r in gaps[:-1]:
            if not (
                l - 0.12 <= row["start"] <= r + 0.04
                and l - 0.2 <= prev["end"] <= r + 0.04
            ):
                continue
            # Require speech both in the rescued prefix and in the shortened take.
            if (
                np.count_nonzero(wave[round(a * 100 / fps) : round(l * 100)] >= -39)
                < 40
                or np.count_nonzero(wave[round(r * 100) : round(stop * 100)] >= -39)
                < 40
            ):
                continue
            head, _ = padding(wave, l, r, profile["sentence"])
            frame = round((l + min(head, (r - l) * 0.65)) * fps)
            if not a < frame < b or not l + 0.025 < frame / fps < r - 0.025:
                continue
            options[frame] = prev["text"]
    if len(options) != 1:
        return None
    frame, previous = next(iter(options.items()))
    return {
        **cut,
        "start": frame,
        "enabled": True,
        "priorEnding": previous,
        "clicks": sum(frame <= t * fps < b for t in plan.get("clicks", [])),
    }


def retry(folder, plan, rows, wave, archive, call, redact, progress, checks, backups):
    """Batch only local retries. Failed checks leave the original veto intact."""
    candidates = {}
    for check in checks:
        if check["verdict"] != "loss" or check["enabled"]:
            continue
        i = check["id"] - 1
        c = plan["cuts"][i]
        if (
            c["kind"] != paragraph.KIND
            or c["enabled"]
            or locked(c)
            or c.get("editId")
            or (c["start"], c["end"]) not in backups
            or any(k in c for k in ("takeSeries", "thirdTake", "restartGap", "leadFor"))
        ):
            continue
        revised = narrower(plan, c, rows, wave)
        if revised:
            candidates[i] = (revised, check)
    if not candidates:
        return
    trial = {**plan, "cuts": list(plan["cuts"])}
    for i, (revised, _) in candidates.items():
        trial["cuts"][i] = revised
    progress(f"重新转写并核对 {len(candidates)} 处缩小后的重录范围")
    save(archive / "join-initial.json", checks)
    try:
        revised_checks = join.verify(
            folder,
            trial,
            rows,
            wave,
            archive,
            call,
            redact,
            progress,
            repairs={i: check["reason"] for i, (_, check) in candidates.items()},
        )
    except (OSError, ValueError, TypeError) as exc:
        # Optional validation must not overturn a completed veto. Cancellation
        # propagates separately through the task worker.
        save(archive / "repair-error.json", {"error": type(exc).__name__})
        return
    for result in revised_checks:
        i = result["id"] - 1
        revised, check = candidates[i]
        if not result["enabled"]:
            continue
        result["reason"] = "缩小剪口后通过校验。" + result["reason"]
        check.update(result, previousStart=check["start"])
        revised.pop("priorEnding", None)
        revised.update(agent="cut", listen=True, note=check["reason"])
        plan["cuts"][i] = revised
