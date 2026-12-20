"""One machine-local receipt per selection, linked to edits by selectionRun."""

from contextlib import contextmanager
from datetime import datetime

from . import __version__, glossary, settings
from .library import save
from .review import load, redact


@contextmanager
def recording(folder, plan, data, bounds):
    types = data["types"]
    directory = folder / "selections" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    directory.mkdir(parents=True)
    config = settings.current()
    log = {
        "version": __version__,
        "run": directory.name,
        "revision": plan.get("revision"),
        "fps": plan["fps"],
        "selection": [data["start"], data["end"]],
        "sourceRanges": bounds,
        "types": types,
        "scope": data.get("scope", "legacy"),
        "groups": data.get("groups", []),
        "action": data.get("action", "preview"),
        "transcriber": config.get("transcriber", "whisper"),
        "glossaryVersion": glossary.fingerprint(config.get("glossary", [])),
        "preset": config["active"],
        "thresholds": settings.detection(settings.values(config)),
        "candidates": [],
        "stage": "evidence",
    }
    target = directory / "result.json"
    result = {}
    save(target, log)
    try:
        yield directory, log, result
        log["stage"] = "revision"
        if (
            "revision" in plan
            and (plan.get("linked") or (folder / "edit.json").exists())
            and load(folder / "edit.json")["revision"] != plan["revision"]
        ):
            raise ValueError("复核期间工程有更改，未自动剪切。")
        edits = result["edits"]
        suggestion = result.get("suggestion")
        suggestions = result.get("suggestions", [])
        log["suggestions"] = [[e["start"], e["end"], e["kind"]] for e in suggestions]
        for edit in edits + suggestions:
            edit["selectionRun"] = directory.name
        log.update(
            stage="complete",
            outcome="edits_ready"
            if edits
            else "audition"
            if suggestion
            else "unchanged",
            summary=redact(result["summary"]),
            edits=[(e["start"], e["end"], e["kind"]) for e in edits],
            suggestion=[suggestion["start"], suggestion["end"], suggestion["kind"]]
            if suggestion
            else None,
        )
        if "protected" in result:
            log["protected"] = result["protected"]
        save(target, log)
    except Exception as exc:
        log.update(outcome="failed", error=type(exc).__name__)
        save(target, log)
        raise
