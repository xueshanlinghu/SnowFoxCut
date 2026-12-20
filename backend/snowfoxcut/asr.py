"""Local speech recognition. Keep MLX models on a single inference thread."""

import re
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from . import environment, glossary, settings

_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="speech")


def transcript_path(folder, plan):
    # Old projects keep their original Whisper transcript. Never replace it
    # when a new model is being tried, cancelled or rolled back.
    key = plan.get("transcriber", "whisper")
    environment.repositories(key)
    version = plan.get("glossaryVersion", "")
    if version:
        if not isinstance(version, str) or not re.fullmatch("[a-f0-9]{16}", version):
            raise ValueError("术语词典版本无效")
        return folder / f"asr-{key}-{version}.json"
    return folder / ("asr.json" if key == "whisper" else f"asr-{key}.json")


def current():
    return settings.current().get("transcriber", "whisper")


@lru_cache(maxsize=1)
def _session(path):
    from mlx_qwen3_asr import Session

    return Session(path)


@lru_cache(maxsize=1)
def _aligner(path):
    from mlx_qwen3_asr import ForcedAligner

    return ForcedAligner(path)


def _phrases(text, tokens):
    # ForcedAligner returns Chinese characters and English words without punctuation.
    # Recover the original punctuation and spacing using the aligned token spans.
    spans = []
    offset = 0
    for token in tokens:
        word = token["text"]
        index = text.find(word, offset)
        if index >= 0:
            offset = index + len(word)
        spans.append((token, offset))
    if not spans:
        return []
    rows = []
    left = 0
    start = 0
    for i, (token, end) in enumerate(spans):
        last = i + 1 == len(spans)
        if last:
            end = len(text)
        else:
            nxt, pos = spans[i + 1]
            end = max(end, pos - len(nxt["text"]))
            if (
                nxt["start"] - token["end"] < 0.28
                and token["end"] - tokens[start]["start"] < 4
                and not re.search(r"[。！？；，、!?,]", text[left:end])
            ):
                continue
        if end > left and text[left:end].strip():
            rows.append(
                {
                    "text": text[left:end].strip(),
                    "start": tokens[start]["start"],
                    "end": token["end"],
                }
            )
            left = end
            start = i + 1
    return rows


def _decode(key, signal, mode, hint):
    paths = [
        str(environment.require_model(repo)) for repo in environment.repositories(key)
    ]
    if key == "whisper":
        import mlx_whisper

        result = mlx_whisper.transcribe(
            signal,
            path_or_hf_repo=paths[0],
            language="zh",
            condition_on_previous_text=False,
            initial_prompt=hint or None,
            temperature=0,
            word_timestamps=mode == "words",
        )
        if mode == "words":
            return [
                {"start": w["start"], "end": w["end"], "text": w["word"]}
                for seg in result["segments"]
                for w in seg["words"]
            ]
        if mode == "text":
            return " ".join(seg["text"].strip() for seg in result["segments"])
        return result["segments"]
    result = _session(paths[0]).transcribe(
        signal,
        language="Chinese",
        context=hint,
        return_timestamps=mode != "text",
        forced_aligner=_aligner(paths[1]) if mode != "text" else None,
    )
    if mode == "text":
        return result.text.strip()
    if mode == "words":
        return result.segments or []
    return _phrases(result.text, result.segments or [])


def decode(signal, mode="rows"):
    config = settings.current()
    entries = config.get("glossary", [])
    # Very short clips are sensitive to prompt hallucination. Only correct spellings there.
    hint = glossary.prompt(entries) if len(signal) >= 4 * 16000 else ""
    result = _pool.submit(
        _decode, config.get("transcriber", "whisper"), signal, mode, hint
    ).result()
    if not entries:
        return result
    correct = glossary.corrector(entries)
    if mode == "text":
        return correct(result)
    return [{**r, "text": correct(r["text"])} for r in result]
