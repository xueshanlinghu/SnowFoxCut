"""Aggregate actual CLI receipts only. Cached input is included in input tokens."""

import json


def totals(folder):
    result = {"calls": 0, "input": 0, "output": 0, "cached": 0, "unknown": 0}
    for path in folder.glob("*/*/*-run.json"):
        if path.relative_to(folder).parts[0] not in ("reviews", "selections"):
            continue
        try:
            record = json.loads(path.read_bytes())
            tokens = record.get("usage")
            result["calls"] += 1
            if not isinstance(tokens, dict) or "input_tokens" not in tokens:
                result["unknown"] += 1
                continue
            for k, field in (
                ("input", "input_tokens"),
                ("output", "output_tokens"),
                ("cached", "cached_input_tokens"),
            ):
                value = tokens.get(field)
                if type(value) is int and value >= 0:
                    result[k] += value
        except (ValueError, OSError, AttributeError):
            continue
    return result
