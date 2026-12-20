"""Source-frame decisions that automatic passes must preserve."""

import json
import re


def locked(cut):
    # Old manual and selection edits carry an ID, but no explicit flag.
    return cut.get("locked", bool(cut.get("editId")))


def overlaps(a, b):
    return a["start"] < b["end"] and b["start"] < a["end"]


def load_plan(folder):
    """Infer legacy manual changes only when a matching baseline is available.

    No writes on open. Explicit unlocks always override inferred protection.
    """
    plan = json.loads((folder / "edit.json").read_bytes())
    if all("locked" in c for c in plan["cuts"]):
        return plan
    run = plan.get("reviewRun") or ""
    baseline = folder / "initial.json"
    if re.fullmatch(r"\d{8}-\d{6}-\d{6}", run):
        accepted = folder / "reviews" / run / "accepted.json"
        if accepted.is_file():
            baseline = accepted
    previous = json.loads(baseline.read_bytes()) if baseline.exists() else {}
    originals = (
        previous.get("cuts", [])
        if previous.get("version") == plan.get("version")
        else []
    )
    for c in plan["cuts"]:
        if "locked" in c:
            continue
        if c.get("editId"):
            c["locked"] = True
            continue
        matches = [
            old for old in originals if old["kind"] == c["kind"] and overlaps(old, c)
        ]
        if len(matches) == 1 and any(
            matches[0][k] != c[k] for k in ("start", "end", "enabled", "review")
        ):
            c["locked"] = True
    return plan


def ensure_preserved(original, proposed):
    """Final guard, including newly detected and expanded cuts."""
    for c in original:
        if not locked(c):
            continue
        if [item for item in proposed if overlaps(c, item)] != [c]:
            raise ValueError("复核与锁定剪口冲突，已保留原时间线")


def inserts(plan):
    """Protect authored MP4 inserts during full automatic edits only."""
    return [
        (p["at"], p["at"] + p["frames"])
        for p in plan.get("parts", [])
        if str(p.get("path", "")).lower().endswith(".mp4")
    ]


def preserve_inserts(plan, original):
    ranges = inserts(plan)
    if not ranges:
        return plan

    def touches(c):
        return any(c["start"] < b and c["end"] > a for a, b in ranges)

    # Explicit existing cuts still apply, including manual edits across a seam.
    kept = [c for c in plan["cuts"] if not touches(c)]
    old = [c.copy() for c in original if touches(c)]
    kept = [c for c in kept if not any(overlaps(c, v) for v in old)]
    return {**plan, "cuts": sorted(kept + old, key=lambda c: c["start"])}
