"""Machine-local terminology for ASR prompts and explicit spelling corrections."""

import hashlib
import json
import re
from functools import lru_cache


def clean(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 96
        or not value.isprintable()
        or "<|" in value
    ):
        raise ValueError("请检查术语和常见误写")
    return " ".join(value.split())


def validate(items):
    if not isinstance(items, list) or len(items) > 1000:
        raise ValueError("术语词典格式不正确或超过 1000 条")
    result = []
    seen = {}
    for entry in items:
        if not isinstance(entry, dict):
            raise TypeError("请检查术语和常见误写")
        name = clean(entry.get("term"))
        raw = entry.get("aliases", [])
        if not isinstance(raw, list) or len(raw) > 20:
            raise ValueError("每个术语最多添加 20 个常见误写")
        aliases = []
        for index, word in enumerate([name, *map(clean, raw)]):
            key = word.casefold()
            if key in seen:
                if not index or seen[key] != name:
                    raise ValueError("术语或常见误写已被其他条目使用")
                continue
            seen[key] = name
            if index:
                aliases.append(word)
        result.append({"term": name, "aliases": aliases})
    return result


def fingerprint(entries):
    if not entries:
        return ""
    return hashlib.sha256(
        json.dumps(entries, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()[:16]


def prompt(entries):
    # Bound the recognition prompt. All terms still participate in spelling correction.
    return "、".join(e["term"] for e in entries[:64])[:480]


@lru_cache(maxsize=4)
def _pattern(words):
    def token(word):
        # English abbreviations may touch Chinese words but never match inside an identifier.
        left = r"(?<![a-zA-Z0-9_])" if word[0].isascii() and word[0].isalnum() else ""
        right = r"(?![a-zA-Z0-9_])" if word[-1].isascii() and word[-1].isalnum() else ""
        return left + re.escape(word) + right

    return re.compile(
        "|".join(token(w) for w in sorted(words, key=len, reverse=True)), re.IGNORECASE
    )


def corrector(entries):
    lookup = {
        w.casefold(): entry["term"]
        for entry in entries
        for w in (entry["term"], *entry["aliases"])
    }
    pattern = _pattern(tuple(lookup))

    def correct(text):
        return pattern.sub(lambda m: lookup.get(m[0].casefold(), m[0]), text)

    return correct
