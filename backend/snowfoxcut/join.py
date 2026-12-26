"""Validate speech edits against the audio of the proposed timeline before committing."""

import itertools
import re
from threading import Lock

import numpy as np

from . import asr, paragraph, retake_cues, takes
from .detect import normalize
from .library import save
from .media import HZ, pcm, spans, timeline_audio, transcribe
from .protection import locked
from .render import kept

# MLX shares its model within the server process.
_asr_lock = Lock()
PARAGRAPH_FOLLOW_SECONDS = 60
SPEECH = {"残留半句", "重录", "重复", "重复表达", "旁人说话", "整段重录", "补录衔接"}


def needs_check(c, wave, fps, late):
    if not c["enabled"] or locked(c):
        return False
    a, b = c["start"], c["end"]
    if (a, b) in late or c["kind"].removeprefix("疑似") in SPEECH:
        return True
    sound = wave[round(a * 100 / fps) : round(b * 100 / fps)]
    # A label like "pause" is insufficient if a cut reaches into speech.
    return not len(sound) or bool(np.any(sound >= -39))


def quiet_near(wave, frame, fps):
    center = round(frame * 100 / fps)
    start = max(0, center - 100)
    return max(
        (
            int(b - a) * 10
            for a, b in spans(wave[start : center + 100] < -39)
            if a + start - 3 <= center <= b + start + 3
        ),
        default=0,
    )


def transcribe_clip(signal):
    if len(signal) < HZ // 2:
        return ""
    with _asr_lock:
        if asr.current() != "whisper":
            return asr.decode(signal, "text")
        return " ".join(row["text"] for row in transcribe(signal))


def context(signal, intervals, c, fps, seconds=5, *, follow=None):
    """Hold every other cut fixed. Compare the same retained flanks, with and without this cut."""
    a, b = c["start"], c["end"]

    def sample(f):
        return round(f * HZ / fps)

    def piece(l, r):
        return signal[sample(l) : sample(r)]

    if follow is None:
        follow = seconds
    limit = seconds * HZ
    left = []
    right = []
    for l, r in intervals:
        if r <= a:
            left.append(piece(max(l, r - seconds * fps), r))
        elif l >= b:
            right.append(piece(l, min(r, l + follow * fps)))
    before = np.concatenate(left)[-limit:] if left else signal[:0]
    after = np.concatenate(right)[: follow * HZ] if right else signal[:0]
    original = np.concatenate([before, piece(a, b), after])
    edited = np.concatenate([before, after])
    return original, edited, round(len(before) / HZ, 3)


def phrase_key(text):
    return re.sub("[的了啊呢呀]", "", normalize(text))


def isolated_phrases(plan, rows, wave):
    """Nominate a separate echo of a sentence ending. Never override any existing decision."""
    gaps = [(l / 100, r / 100) for l, r in spans(wave < -39) if r - l >= 18]
    fps = plan["fps"]
    cuts = list(plan["cuts"])
    for previous, current in itertools.pairwise(rows):
        if (
            previous["window"] != current["window"]
            or not 0 <= current["start"] - previous["end"] <= 0.5
        ):
            continue
        prefix = phrase_key(previous["text"])
        tail = phrase_key(current["text"])
        if (
            not 5 <= len(tail) <= 20
            or len(prefix) <= len(tail)
            or not prefix.endswith(tail)
        ):
            continue

        def nearest(t):
            return min(
                (g for g in gaps if abs(g[0] - t) <= 0.3),
                key=lambda g: abs(g[0] - t),
                default=None,
            )

        left = nearest(current["start"])
        right = nearest(current["end"])
        if not left or not right or not 0.5 <= right[0] - left[1] <= 4:
            continue

        # Pick the earliest frame with quiet samples on both sides of the
        # boundary. Rounding a valley onset alone can land in the preceding word.
        def quiet_frame(gap):
            start, end = gap
            for frame in range(
                max(1, round(start * fps)), min(plan["frames"], round(end * fps))
            ):
                index = round(frame * 100 / fps)
                if np.max(wave[index - 1 : index + 1]) < -39:
                    return frame
            return None

        a, b = quiet_frame(left), quiet_frame(right)
        if a is None or b is None or a >= b:
            continue
        if any(a <= c["end"] and c["start"] <= b for c in cuts):
            continue
        if any(a <= v["at"] <= b for v in plan.get("parts", [])):
            continue
        cuts.append(
            {
                "kind": "重复",
                "text": current["text"],
                "after": "",
                "start": a,
                "end": b,
                "enabled": False,
                "review": True,
                "agent": "review",
                "added": True,
                "isolated": True,
                "note": "独立短句与上文末尾重复，按剪后口播核对。",
                "clicks": sum(a <= t * fps < b for t in plan.get("clicks", [])),
            }
        )
    return {**plan, "cuts": sorted(cuts, key=lambda c: c["start"])}


def repeat_evidence(item):
    """Check whether an isolated short phrase survives intact in the actual join."""

    phrase = phrase_key(item["removed"])
    if (
        not 5 <= len(phrase) <= 20
        or min(item["quietBeforeMs"], item["quietAfterMs"]) < 180
    ):
        return False
    return phrase_key(item["original"]).count(phrase) >= 2 and phrase in phrase_key(
        item["edited"]
    )


def prior_evidence(plan, rows, cut, spoken, redact):
    """Look for earlier coverage only in speech retained in this trial."""
    fps = plan["fps"]
    start = cut["start"] / fps
    deleted = [c for c in plan["cuts"] if c["enabled"]]
    excerpts = takes.earlier_context(
        rows, deleted, fps, start, spoken, redact, following=5
    )
    if not excerpts:
        return {}
    data = {"earlierRetained": excerpts}
    # Supply the actual transition into a recap, not an inferred topic label.
    for row in reversed(rows):
        if not start - 90 <= row["start"] < row["end"] <= start:
            continue
        if not re.search("总结|小结|回顾|归纳|预告", row["text"]):
            continue
        if not any(
            c["start"] < row["end"] * fps and c["end"] > row["start"] * fps
            for c in deleted
        ):
            data["sectionCue"] = [row["start"], row["end"], redact(row["text"])[:120]]
            break
    return data


def evidence(
    folder, plan, rows, wave, indices, redact, seconds=5, *, full_review=False
):
    fps = plan["fps"]
    signal = pcm(*timeline_audio(folder))
    intervals = list(kept(plan))
    items = []
    for i in indices:
        c = plan["cuts"][i]
        a, b = c["start"], c["end"]
        # A long restart can be labelled as an ordinary retake by either scan.
        # Include the actual retained answer, which may follow a repeated question.
        long_restart = (
            c["kind"].removeprefix("疑似") == "重录"
            and b - a >= 10 * fps
            and np.count_nonzero(
                wave[round(a * 100 / fps) : round(b * 100 / fps)] >= -39
            )
            >= 600
        )
        extended = full_review and (c["kind"] == paragraph.KIND or long_restart)
        original, edited, seam = context(
            signal,
            intervals,
            c,
            fps,
            seconds,
            follow=PARAGRAPH_FOLLOW_SECONDS if extended else seconds,
        )
        # Preserve the local join transcription. Only the shared continuation
        # needs extra ASR, in non-overlapping blocks below the 26 s ASR window.
        continuation = {}
        if extended:
            split = round(seam * HZ) + seconds * HZ
            tail = edited[split:]
            if len(tail) >= HZ // 2:
                original = original[: -len(tail)]
                edited = edited[:split]
                step = 25 * HZ
                text = " ".join(
                    transcribe_clip(tail[i : i + step])
                    for i in range(0, len(tail), step)
                )
                continuation = {
                    "retainedContinuation": redact(text),
                    "continuationFromSeconds": seconds,
                    "continuationToSeconds": round(seconds + len(tail) / HZ, 3),
                }
        removed = signal[round(a * HZ / fps) : round(b * HZ / fps)]
        quiet = [
            (int(l), int(r))
            for l, r in spans(wave[round(a * 100 / fps) : round(b * 100 / fps)] < -39)
            if r - l >= 12
        ]
        excerpt = [
            redact(r["text"])
            for r in rows
            if a / fps - 1 < r["end"] and r["start"] < b / fps + 1
        ]
        if c.get("priorEnding"):
            continuation["retainedLeft"] = redact(
                transcribe_clip(edited[: round(seam * HZ)])
            )
        if c.get("priorEnding") and c["kind"] == paragraph.KIND:
            continuation["retainedRight"] = redact(
                transcribe_clip(edited[round(seam * HZ) :])
            )
        if c.get("selectionRetake"):
            retry = c["selectionRetake"]
            if "restartGap" in retry:
                continuation["restartGap"] = retry["restartGap"]
            if c.get("selectionPrior"):
                continuation.update(c["selectionPrior"])
            # Use the retained rows already sent for this selection. The answer
            # to a repeated question can start beyond the five-second join clip.
            at = retry["resume"] / fps
            continuation["retainedSelection"] = [
                redact(r["text"])
                for r in rows
                if at - 0.12 <= r["start"] < at + 12
                and not any(
                    other["enabled"]
                    and other["start"] < r["end"] * fps
                    and other["end"] > r["start"] * fps + 0.5
                    for other in plan["cuts"]
                    if other is not c
                )
            ]
            continuation["retainedLeft"] = redact(
                transcribe_clip(edited[: round(seam * HZ)])
            )
            continuation["retainedRight"] = redact(
                transcribe_clip(edited[round(seam * HZ) :])
            )
        if c.get("selectionSeam"):
            continuation["selectionSeam"] = c["selectionSeam"]
        if c.get("recordingCue"):
            continuation.update(retake_cues.evidence(c, redact))
            continuation["retainedLeft"] = redact(
                transcribe_clip(edited[: round(seam * HZ)])
            )
            continuation["retainedRight"] = redact(
                transcribe_clip(edited[round(seam * HZ) :])
            )
        if "opening" in c:
            opening = c["opening"]
            if opening["mode"] == "filler":
                removed = signal[
                    round((opening["onset"] - 0.5) * HZ) : round(
                        (opening["lastSound"] + 0.5) * HZ
                    )
                ]
            continuation.update(
                opening=c["opening"],
                firstAttempt=redact(c["text"]),
                retainedRight=redact(transcribe_clip(edited[round(seam * HZ) :])),
            )
        original_text = redact(transcribe_clip(original))
        edited_text = redact(transcribe_clip(edited))
        removed_text = (
            redact(transcribe_clip(removed))
            if len(removed) >= HZ // 2 and np.max(np.abs(removed)) > 0.01
            else ""
        )
        if extended and not c.get("takeSeries"):
            # A paragraph proposal can quote only its opening. Match the
            # independently transcribed take, including the details at its end.
            continuation.update(
                prior_evidence(
                    plan,
                    rows,
                    c,
                    removed_text or c.get("text") or "".join(excerpt),
                    redact,
                )
            )
        items.append(
            {
                "id": i + 1,
                **takes.evidence(c, plan, rows, redact),
                **({"abandonedLead": True} if "leadFor" in c else {}),
                **(
                    {"priorEnding": redact(c["priorEnding"])}
                    if c.get("priorEnding")
                    else {}
                ),
                **({"restartGap": c["restartGap"]} if "restartGap" in c else {}),
                **continuation,
                "original": original_text,
                "edited": edited_text,
                "removed": removed_text,
                "quietInside": [[l / 100, r / 100] for l, r in quiet],
                "joinSeconds": seam,
                "removedSeconds": round((b - a) / fps, 3),
                "excerpt": excerpt,
                "quietBeforeMs": quiet_near(wave, a, fps),
                "quietAfterMs": quiet_near(wave, b, fps),
            }
        )
    for item in items:
        item["isolatedRepeat"] = repeat_evidence(item)
    return items


def missing_term(item):
    """An immediately repeated short term must survive at least once."""
    if item["removedSeconds"] > 4:
        return False
    original = normalize(item["original"])
    edited = normalize(item["edited"])
    for match in re.finditer(r"(?=([a-z0-9一-龥]{2,8})[啊呢呀嘛，]?\1)", original):
        term = match.group(1)
        if term not in edited and any(term in normalize(t) for t in item["excerpt"]):
            return True
    return False


def decisions(items, response):
    if not isinstance(response, dict) or not isinstance(
        response.get("decisions"), list
    ):
        raise TypeError("剪后校验返回格式有误")
    by_id = {}
    for answer in response["decisions"]:
        if (
            not isinstance(answer, dict)
            or type(answer.get("id")) != int
            or answer["id"] in by_id
            or answer.get("verdict") not in ("redundant", "natural", "loss", "unsure")
            or not isinstance(answer.get("reason"), str)
            or not answer["reason"].strip()
        ):
            raise ValueError("剪后校验缺少判断依据或编号重复")
        by_id[answer["id"]] = answer
    if set(by_id) != {item["id"] for item in items}:
        raise ValueError("剪后校验未完整覆盖试剪片段")
    return by_id


def verify(
    folder,
    plan,
    rows,
    wave,
    archive,
    call,
    redact,
    progress,
    late=(),
    only=None,
    disputed=(),
    repairs=None,
):
    """Verify the actual joins. Only a narrower retry receives the prior loss risk."""
    indices = [
        i
        for i, c in enumerate(plan["cuts"])
        if (repairs is None or i in repairs)
        and (only is None or (c["start"], c["end"]) in only)
        and needs_check(c, wave, plan["fps"], late)
    ]
    if not indices:
        return []
    if not timeline_audio(folder)[0].is_file():
        raise ValueError("找不到剪后校验需要的预览音轨，未应用剪辑。")
    progress(f"重新转写并校验 {len(indices)} 处剪口前后的口播")
    items = evidence(
        folder,
        plan,
        rows,
        wave,
        indices,
        redact,
        seconds=5 if only is not None else 10,
        full_review=only is None,
    )
    stage = "join" if repairs is None else "repair"
    if repairs is not None:
        for item in items:
            item["previousLoss"] = redact(repairs[item["id"] - 1])
    packet = {"stage": stage, "items": items}
    save(archive / f"{stage}-input.json", packet)
    answers = decisions(items, call(packet, archive))
    results = []
    for item in items:
        ident = item["id"]
        c = plan["cuts"][ident - 1]
        answer = answers[ident]
        verdict, reason = answer["verdict"], redact(answer["reason"])[:400]
        if not normalize(item["original"]) or not normalize(item["edited"]):
            verdict, reason = "unsure", "接缝转写不足，保留原录。"
        elif c.get("selectionRetake") and not all(
            normalize(item.get(k, ""))
            for k in ("removed", "retainedLeft", "retainedRight")
        ):
            verdict, reason = "unsure", "重录两侧的转写不足，保留原录。"
        elif item.get("attempts") and (
            not normalize(item["retainedLeft"]) or not normalize(item["retainedRight"])
        ):
            verdict, reason = "unsure", "未能确认重录前后完整口播，保留原录。"
        elif item.get("attempts") and retake_cues.residual(
            item["edited"], item["finalOpening"]
        ):
            verdict, reason = (
                "unsure",
                "剪后仍有疑似录制提示或重复起句，保留原录供试听。",
            )
        elif repairs is not None and not all(
            normalize(item.get(k, ""))
            for k in ("removed", "retainedLeft", "retainedRight")
        ):
            verdict, reason = "unsure", "缩小范围后转写证据不足，保留口播。"
        elif item.get("abandonedLead") and not normalize(item["removed"]):
            verdict, reason = "unsure", "未能明确识别待删起句，保留原录。"
        elif item.get("priorEnding") and not normalize(item.get("retainedLeft", "")):
            verdict, reason = "unsure", "未能单独确认前一句的结尾，保留原录。"
        elif item.get("opening") and not normalize(item.get("retainedRight", "")):
            verdict, reason = "unsure", "未能确认剪后的起句，保留原录。"
        elif verdict != "loss" and missing_term(item):
            verdict, reason = "loss", "剪后转写缺少原来连续说出的关键词，保留原录。"
        elif (
            verdict == "redundant"
            and (c["kind"] in ("重复", "重复表达") or item["removedSeconds"] < 1)
            and min(item["quietBeforeMs"], item["quietAfterMs"]) < 120
        ):
            verdict, reason = "natural", "重复短语两端缺少独立气口，保留连续讲解。"
        if c.pop("isolated", False) and verdict == "redundant":
            if not item["isolatedRepeat"]:
                verdict, reason = "unsure", "接缝中未验证到两次表达和完整保留的一遍。"
            else:
                c.update(note="剪后校验通过。" + reason)
        is_late = (c["start"], c["end"]) in late
        split_vote = (c["start"], c["end"]) in disputed
        if (
            verdict == "redundant"
            and (split_vote or (is_late and item["removedSeconds"] < 1))
            and not normalize(item["removed"])
        ):
            verdict, reason = "unsure", "无法单独识别被删短句，保留原录。"
        if split_vote and verdict == "redundant":
            c.update(agent="cut", note="初审和复查有分歧，剪后校验通过。" + reason)
        if verdict != "redundant":
            c.update(
                enabled=False,
                review=False,
                listen=True,
                agent="keep",
                note="剪后校验保留。" + reason,
            )
        elif is_late:
            c["listen"] = True
        results.append(
            {
                "id": ident,
                "start": c["start"],
                "end": c["end"],
                "verdict": verdict,
                "reason": reason,
                "late": is_late,
                "disputed": split_vote,
                "enabled": c["enabled"],
            }
        )
    save(archive / f"{stage}-validated.json", results)
    return results
