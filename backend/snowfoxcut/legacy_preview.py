"""Read old flattened previews from the original recordings without rewriting edits."""

import json
from functools import lru_cache
from pathlib import Path

from . import cam, quick_preview, sources, trec_index


@lru_cache(maxsize=64)
def _verified(template, paths, version, stamps):
    # Pre-link command-line imports used a digest of the template and recordings.
    return sources.version_of(template, [{"path": p} for p in paths]) == version


def standalone_media(plan):
    template = Path(plan["template"])
    paths = tuple(dict.fromkeys(Path(part["path"]) for part in plan["parts"]))
    if any(
        path.suffix.lower() not in sources.MEDIA_SUFFIXES
        or path.is_symlink()
        or path.resolve().parent != template.resolve().parent
        for path in paths
    ):
        raise ValueError(cam.CONFLICT)
    stats = [p.stat() for p in (template, *paths)]
    stamps = tuple((s.st_size, s.st_mtime_ns) for s in stats)
    if not _verified(template, paths, plan["version"], stamps):
        raise ValueError(cam.CONFLICT)
    return {str(p): list(stamp) for p, stamp in zip(paths, stamps[1:], strict=True)}


@lru_cache(maxsize=128)
def _video_limit(src, stamp):
    info = trec_index.inspect(src)
    return info and info["videoBytes"]


def playback(folder, plan):
    """Old source.mp4 has a baked-in cursor. Never draw an overlay on that video."""
    if plan.get("recordingMap") or not plan.get("template") or not plan.get("source"):
        return plan
    try:
        parts = sources.parts_of(plan)
        if not plan.get("parts"):
            template = json.loads(Path(plan["template"]).read_bytes())
            clip = cam.track(template)["medias"][0]
            parts[0]["scale"] = (
                clip["video"]["parameters"]
                .get("cursorScale", {})
                .get("defaultValue", 1)
            )
        parts = [
            {
                **p,
                "offset": p.get("offset", 0),
                "sourceFrames": p.get("sourceFrames", p["frames"]),
            }
            for p in parts
        ]
        link = cam.read_link(folder)
        if link:
            media = cam.media_stamps(parts)
            if media != link["media"]:
                return plan
        else:
            media = standalone_media({**plan, "parts": parts})
        limits = []
        for path, _ in quick_preview.recordings(parts):
            src = Path(path)
            if (
                src.is_symlink()
                or src.suffix.lower() != ".trec"
                or src.resolve().parent != Path(plan["template"]).resolve().parent
            ):
                return plan
            limit = _video_limit(src, tuple(media[path]))
            if not limit:
                return plan
            limits.append(limit)
        return {
            **plan,
            "parts": parts,
            "recordingMap": quick_preview.mapping(parts),
            "direct": True,
            "mediaLimits": limits,
            "_legacyPreview": True,
        }
    except (OSError, KeyError, ValueError, IndexError):
        # An offline archive may have only the old preview left.
        return plan
