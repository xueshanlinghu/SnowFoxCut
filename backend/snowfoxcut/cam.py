"""Linked Camtasia projects: immutable input geometry, atomic on-disk snapshots."""

import copy
import errno
import hashlib
import json
import os
import re
import stat
import tempfile
from datetime import datetime
from pathlib import Path

from .library import save
from .render import kept
from .sources import parts_of, split_intervals

BACKUP = re.compile(r"^【原始备份\d{14}】")
CONFLICT = "工程已在外部更改，已暂停保存"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def project_file(path):
    path = Path(path).expanduser()
    if path.is_dir():
        options = [
            p
            for p in path.glob("*.tscproj")
            if p.is_file()
            and not BACKUP.match(p.name)
            and not p.name.startswith((".", "~"))
        ]
        if path / path.name in options:
            options = [path / path.name]
        if len(options) != 1:
            raise ValueError("请直接选择一个 .tscproj 工程文件")
        path = options[0]
    if (
        path.is_symlink()
        or path.suffix.lower() != ".tscproj"
        or not path.is_file()
        or BACKUP.match(path.name)
    ):
        raise ValueError("请选择原工程，不能直接编辑备份")
    return path.resolve()


def backup_for(path):
    matches = [
        f
        for f in path.parent.iterdir()
        if BACKUP.match(f.name) and BACKUP.sub("", f.name, count=1) == path.name
    ]
    if len(matches) > 1 or any(
        f.is_symlink() or not f.is_file() or f.stat().st_size == 0 for f in matches
    ):
        raise ValueError("备份文件异常，请检查原工程目录")
    return matches[0] if matches else None


def media_stamps(parts):
    result = {}
    for path in {p["path"] for p in parts}:
        s = Path(path).stat()
        result[path] = [s.st_size, s.st_mtime_ns]
    return result


def read_link(folder):
    file = folder / "link.json"
    return json.loads(file.read_bytes()) if file.exists() else None


def track(doc):
    tracks = doc["timeline"]["sceneTrack"]["scenes"][0]["csml"]["tracks"]
    (active,) = [t for t in tracks if t["medias"]]
    return active


def geometry(plan):
    for part, left, right in split_intervals(parts_of(plan), kept(plan)):
        yield part, part.get("offset", 0) + left, right - left


def document(template, plan):
    """Derive each output fragment from its own clip, even on repeated use of one TREC."""
    doc = copy.deepcopy(template)
    t = track(doc)
    originals = sorted(t["medias"], key=lambda x: x["start"])
    units = doc["editRate"] // plan["fps"]
    at = 0
    used = set()

    def collect(x):
        if isinstance(x, dict):
            if type(x.get("id")) is int:
                used.add(x["id"])
            for val in x.values():
                collect(val)
        elif isinstance(x, list):
            for val in x:
                collect(val)

    collect(doc)
    next_id = max(used | {9999}) + 1
    pieces = []
    emitted = set()
    for part, offset, length in geometry(plan):
        if "clip" in part:
            m = originals[part["clip"]]
            if (
                not m["mediaStart"] <= offset * units
                or (offset + length) * units > m["mediaStart"] + m["duration"]
            ):
                raise ValueError("新剪口超出原有片段")
        else:
            m = next(c for c in originals if c["video"]["src"] == part["src"])
        clip = copy.deepcopy(m)
        if clip["video"]["src"] != part["src"] or clip["audio"]["src"] != part["src"]:
            raise ValueError("原录引用已改变")
        for node in [clip, clip["video"], clip["audio"]]:
            if "id" not in node or node["id"] in emitted:
                node["id"] = next_id
                next_id += 1
            emitted.add(node["id"])
            node.update(
                start=at * units,
                duration=length * units,
                mediaStart=offset * units,
                mediaDuration=length * units,
            )
        pieces.append(clip)
        at += length
    t["medias"] = pieces
    doc["metadata"].pop("AutoSaveFile", None)
    return doc


def state(folder, plan):
    link = read_link(folder)
    if not link:
        return {
            "linked": False,
            "name": Path(plan.get("template") or plan["name"]).name,
            "dirty": False,
        }
    path = Path(link["path"])
    return {
        "linked": True,
        "name": path.name,
        "path": str(path),
        "backup": link.get("backup"),
        "dirty": link["savedRevision"] != plan["revision"],
        "clips": len(plan["parts"]),
        "sources": len({p["src"] for p in plan["parts"]}),
    }


def guard(folder, plan):
    link = read_link(folder)
    if link is None:
        raise ValueError("历史工程只保存在工作台，请从文件菜单打开原工程")
    path = Path(link["path"])
    if not path.is_file() or path.is_symlink() or path.resolve() != path:
        raise ValueError("找不到文件，请确认磁盘已连接")
    raw = path.read_bytes()
    if link["hash"] != digest(raw) or media_stamps(plan["parts"]) != link["media"]:
        raise ValueError(CONFLICT)
    return link, path, raw


def staged(path, content, mode):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=".snowfoxcut-", delete=False
        ) as f:
            tmp = Path(f.name)
            f.write(content)
            if hasattr(os, "fchmod"):
                try:
                    os.fchmod(f.fileno(), mode)
                except OSError as e:
                    if e.errno not in {errno.ENOTSUP, errno.EPERM, errno.EINVAL}:
                        raise
            f.flush()
            os.fsync(f.fileno())
        return tmp
    except Exception:
        if tmp:
            tmp.unlink(missing_ok=True)
        raise


def write_project(folder, plan):
    link, path, old = guard(folder, plan)
    if link["savedRevision"] == plan["revision"]:
        return state(folder, plan)
    base = (folder / "baseline.json").read_bytes()
    if digest(base) != link["baseline"]:
        raise ValueError("工程基线损坏，已暂停保存")
    # A kept suggestion or an undo to the opening state needs no reserialization.
    raw = base
    if any(c["enabled"] for c in plan["cuts"]):
        result = document(json.loads(base), plan)
        raw = json.dumps(
            result, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
    mode = stat.S_IMODE(path.stat().st_mode)
    if raw != old:
        tmp = staged(path, raw, mode)
        try:
            guard(folder, plan)
            backup = backup_for(path)
            if backup is None:
                if link.get("backup") or digest(old) != link["baseline"]:
                    raise ValueError("找不到原始备份，已暂停保存")
                backup = path.with_name(
                    datetime.now().strftime("【原始备份%Y%m%d%H%M%S】") + path.name
                )
                copy_path = staged(path, old, mode)
                try:
                    if backup.exists():
                        raise ValueError(CONFLICT)
                    os.replace(copy_path, backup)
                finally:
                    copy_path.unlink(missing_ok=True)
            if (
                link.get("backupHash")
                and digest(backup.read_bytes()) != link["backupHash"]
            ):
                raise ValueError("备份文件异常，请检查原工程目录")
            if not link.get("backupHash") and backup.read_bytes() != old:
                raise ValueError("备份文件异常，请检查原工程目录")
            link.update(backup=str(backup), backupHash=digest(backup.read_bytes()))
            guard(folder, plan)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    link.update(hash=digest(raw), savedRevision=plan["revision"])
    save(folder / "link.json", link)
    save(folder / "saved.json", plan)
    review = folder / "last-review.json"
    save(
        folder / "saved-review.json",
        json.loads(review.read_bytes()) if review.exists() else {"state": "idle"},
    )
    return state(folder, plan)
