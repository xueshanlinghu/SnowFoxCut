"""Commands for the local editor. No browser-supplied input file paths."""

import json
import os
import tempfile
from pathlib import Path

from . import cam, desktop, legacy_preview, settings, workspace
from .library import save
from .protection import load_plan
from .render import kept, render_video
from .review import cli_call, review
from .tasks import Cancelled


def check_revision(folder, data):
    plan = load_plan(folder)
    if plan["revision"] != data["revision"]:
        raise ValueError("其他窗口更新了工程，请刷新")
    return plan


def disk_state(folder, plan, write=False):
    if plan.get("linked"):
        try:
            if write:
                return cam.write_project(folder, plan)
            cam.guard(folder, plan)
        except (ValueError, OSError) as exc:
            return {**cam.state(folder, plan), "error": str(exc)}
    return cam.state(folder, plan)


def review_timeline(folder, plan, task, auto):
    task.report("inspect", name=plan["name"])
    prepared = workspace.prepare_review(folder, plan, task)
    task.check()

    def call(data, directory):
        task.report(data["stage"])
        return cli_call(data, directory, task=task)

    def update(message):
        task.report("verify" if "转写" in message else "analyze", message=message)

    proposal, report = review(folder, prepared, update, call)
    task.report("saving" if auto and plan.get("linked") else "results")
    return {
        "state": "ready",
        "revision": plan["revision"],
        "cuts": proposal["cuts"],
        "detection": settings.detection(),
        "transcriber": prepared.get("transcriber", "whisper"),
        "glossaryVersion": prepared.get("glossaryVersion", ""),
        **report,
    }


def open_task(jobs, task, folder=False, existing=None):
    if existing:
        link = cam.read_link(existing)
        if not link:
            raise ValueError("请从文件菜单打开原工程")
        path = Path(link["path"])
    else:
        task.report("picker")
        path = desktop.choose_project(folder, task=task)
    if not path:
        raise Cancelled()
    return workspace.open_project(path, jobs, task, fresh=bool(existing))


def render_task(folder, plan, task, data):
    task.report("picker", name=plan["name"])
    if any(c["review"] for c in plan["cuts"]):
        raise ValueError("请先确认待复核片段")
    if plan.get("linked"):
        cam.guard(folder, plan)
    name = data.get("name", "").strip()
    if not name or any(c in name for c in "\0\\/\r\n") or name in (".", ".."):
        raise ValueError("文件名无效")
    if not name.lower().endswith(".mp4"):
        name += ".mp4"
    parent = (
        Path(plan["template"]).parent if plan.get("linked") else Path.home() / "Movies"
    )
    if not parent.is_dir():
        parent = Path.home()
    path = desktop.choose_output(parent / name, task=task)
    if not path:
        raise Cancelled()
    if path.suffix.lower() != ".mp4" or path.is_symlink():
        raise ValueError("请选择 .mp4 文件名")

    def fingerprint():
        if path.is_symlink():
            raise ValueError("文件名无效")
        if not path.exists():
            return None
        s = path.stat()
        return (s.st_ino, s.st_size, s.st_mtime_ns)

    old = fingerprint()
    task.report(
        "render", 0, file=path.name, frame=0, total=sum(b - a for a, b in kept(plan))
    )
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".snowfoxcut-") as temp:
        out = render_video(
            legacy_preview.playback(folder, plan), Path(temp) / "video.mp4", task
        )
        task.report("validate", 99)
        task.commit()
        if fingerprint() != old:
            raise ValueError("目标文件已更改，未覆盖")
        os.replace(out, path)
    save(folder / "last-render.json", {"path": str(path), "revision": plan["revision"]})
    return {"file": path.name, "path": str(path)}


def reveal(folder, plan, what):
    if what == "video":
        path = Path(json.loads((folder / "last-render.json").read_bytes())["path"])
    elif what == "backup":
        record = cam.read_link(folder)
        if not record or not record.get("backup"):
            raise ValueError("尚未创建备份")
        path = Path(record["backup"])
    elif what == "project":
        path = Path(plan["template"]) if plan.get("linked") else folder / "edit.json"
    else:
        raise ValueError("无效的文件类型")
    desktop.reveal(path)
