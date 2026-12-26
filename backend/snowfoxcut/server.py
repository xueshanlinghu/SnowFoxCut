"""Local, single-user review server. No remote file or shell operations."""

import json
import mimetypes
import os
import re
import subprocess
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import (
    PACKAGE_DIR,
    __version__,
    asr,
    background,
    cam,
    codex,
    environment,
    legacy_preview,
    operations,
    progressive,
    settings,
    usage,
    workspace,
)
from .filmstrip import overview, strip
from .library import LOCAL, save
from .protection import ensure_preserved, load_plan
from .quick_preview import media_folder, recordings
from .quick_preview import pointers as pointer_tables
from .render import kept
from .selection import TYPES, analyze, scope
from .tasks import Worker

STATIC = PACKAGE_DIR / "static"
JOBS = LOCAL / "jobs"
lock = threading.Lock()
strip_lock = threading.Lock()
worker = Worker()
reviews = {}


def load(path):
    return json.loads(path.read_bytes())


def plans():
    def last_used(edit):
        visited = edit.with_name("last-opened")
        modified = edit.stat().st_mtime_ns
        return (
            max(modified, visited.stat().st_mtime_ns) if visited.exists() else modified
        )

    return sorted(JOBS.glob("*/edit.json"), key=last_used, reverse=True)


def public(plan):
    return {
        "boundaries": [part["at"] for part in plan.get("parts", [])[1:]],
        **{
            k: v
            for k, v in plan.items()
            if k
            not in (
                "template",
                "proxy",
                "source",
                "version",
                "parts",
                "clicks",
                "mediaLimits",
                "_legacyPreview",
            )
        },
    }


def validated_cuts(items, frames, depth=0):
    if depth > 10 or not isinstance(items, list) or len(items) > 5000:
        raise ValueError("选区记录无效")
    result = []
    last = 0
    for item in items:
        if (
            not isinstance(item, dict)
            or type(item.get("enabled")) != bool
            or type(item.get("review")) != bool
        ):
            raise ValueError("状态无效")
        a, b = item["start"], item["end"]
        if type(a) != int or type(b) != int or not last <= a < b <= frames:
            raise ValueError("剪口重叠或越界")
        last = b
        c = {k: item[k] for k in ("start", "end", "enabled", "review")}
        for key in (
            "kind",
            "text",
            "after",
            "note",
            "agent",
            "origin",
            "editId",
            "remainderOf",
        ):
            if key in item:
                if not isinstance(item[key], str) or len(item[key]) > 4000:
                    raise ValueError("剪口文字无效")
                c[key] = item[key]
        if not c.get("kind"):
            raise ValueError("剪口类型缺失")
        if "selectionRun" in item:
            if not isinstance(item["selectionRun"], str) or not re.fullmatch(
                r"\d{8}-\d{6}-\d{6}", item["selectionRun"]
            ):
                raise ValueError("选区复核编号无效")
            c["selectionRun"] = item["selectionRun"]
        if "locked" in item:
            if type(item["locked"]) is not bool:
                raise ValueError("锁定状态无效")
            c["locked"] = item["locked"]
        for key in ("listen", "blocked", "added"):
            if key in item:
                c[key] = bool(item[key])
        for key in ("created", "clicks"):
            if key in item:
                if type(item[key]) != int or item[key] < 0:
                    raise ValueError("剪口数据无效")
                c[key] = item[key]
        if c.get("editId"):
            c["covered"] = validated_cuts(item.get("covered", []), frames, depth + 1)
        result.append(c)
    return result


def apply(plan, data):
    if data["revision"] != plan["revision"]:
        raise ValueError("其他窗口更新了工程，请刷新")
    cuts = validated_cuts(data["cuts"], plan["frames"])
    updated = {**plan, "cuts": cuts, "revision": plan["revision"] + 1}
    list(kept(updated))
    plan.update(updated)
    return plan


def get_review(job, folder):
    state = reviews.get(job)
    if state is None and (folder / "last-review.json").exists():
        state = load(folder / "last-review.json")
    if (
        state
        and state["state"] == "ready"
        and state["revision"] != load(folder / "edit.json")["revision"]
    ):
        return {"state": "stale", "message": "工程有新修改，旧建议已失效。"}
    if state and state["state"] == "applied":
        archive = folder / "reviews" / state["run"]
        if (archive / "report.json").exists():
            return {
                **state,
                **load(archive / "report.json"),
                "cuts": load(
                    archive
                    / (
                        "accepted.json"
                        if state.get("automatic")
                        else "audit-proposal.json"
                    )
                )["cuts"],
            }
    return state or {"state": "idle"}


def accept_review(folder, plan, result):
    if result["state"] != "ready" or result["revision"] != plan["revision"]:
        raise ValueError("建议已过期，请刷新")
    ensure_preserved(plan["cuts"], result["cuts"])
    archive = folder / "reviews" / result["run"]
    save(
        archive / "restore.json",
        {
            "edit": plan,
            "initial": load(folder / "initial.json"),
            "previous": load(folder / "last-review.json")
            if (folder / "last-review.json").exists()
            else {"state": "idle"},
        },
    )
    plan["cuts"] = result["cuts"]
    list(kept(plan))
    plan["revision"] += 1
    plan["reviewRun"] = result["run"]
    if "transcriber" in result:
        plan["transcriber"] = result["transcriber"]
        plan["glossaryVersion"] = result.get("glossaryVersion", "")
    if "detection" in result:
        plan["detection"] = result["detection"]
    if plan.get("linked"):
        plan["analyzed"] = True
    save(folder / "reviews" / result["run"] / "accepted.json", plan)
    if not plan.get("linked"):
        save(folder / "initial.json", plan)
    save(folder / "edit.json", plan)
    return {"state": "applied", "revision": plan["revision"], "run": result["run"]}


def restore_review(folder, plan, run):
    if (
        not run
        or plan.get("reviewRun") != run
        or not re.fullmatch(r"\d{8}-\d{6}-\d{6}", run)
    ):
        raise ValueError("没有可回退的复核版本")
    archive = folder / "reviews" / run
    snapshot = load(archive / "restore.json")
    restored = snapshot["edit"]
    if restored["version"] != plan["version"]:
        raise ValueError("原录已改变")
    list(kept(restored))
    save(archive / ("before-restore-" + str(plan["revision"]) + ".json"), plan)
    restored["revision"] = plan["revision"] + 1
    save(folder / "initial.json", snapshot["initial"])
    save(folder / "edit.json", restored)
    save(folder / "last-review.json", snapshot["previous"])
    return snapshot["previous"]


def automatic(job, folder, plan, task, auto, config=None):
    config = config if config is not None else settings.read()
    task.report("inspect", preset=config["active"])
    with settings.using(config):
        result = operations.review_timeline(folder, plan, task, auto)
    with lock:
        # A second tab may have saved an edit while the agent was running.
        current = operations.check_revision(folder, plan)
        task.commit()
        applied = accept_review(folder, current, result)
        applied["automatic"] = True
        applied["preset"] = config["active"]
        save(folder / "last-review.json", applied)
        reviews[job] = applied
        disk = operations.disk_state(folder, current, auto)
        return {"revision": current["revision"], "disk": disk}


def read_request(handler, limit=1024 * 1024):
    n = int(handler.headers.get("Content-Length", 0))
    if not 0 < n <= limit:
        raise ValueError("请求长度无效")
    data = json.loads(handler.rfile.read(n))
    if not isinstance(data, dict):
        raise TypeError("请求格式无效")
    return data


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json;charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def serve_file(self, path, mime=None, stream=None, limit=None):
        n = stream.size if stream else path.stat().st_size
        if limit is not None:
            n = min(n, limit)
        start, end = 0, n - 1
        r = self.headers.get("Range")
        if r:
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", r)
            if not match:
                return self.send_error(416)
            start = int(match[1])
            end = min(int(match[2] or end), end)
            if not start <= end:
                return self.send_error(416)
        self.send_response(206 if r else 200)
        self.send_header(
            "Content-Type",
            mime or mimetypes.guess_type(str(path))[0] or "application/octet-stream",
        )
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store" if mime else "no-cache")
        self.send_header("Content-Length", str(end - start + 1))
        if r:
            self.send_header("Content-Range", f"bytes {start}-{end}/{n}")
        self.end_headers()
        if stream:
            while start <= end:
                block = stream.read(start, min(end - start + 1, progressive.CHUNK))
                if not block:
                    break
                self.wfile.write(block)
                start += len(block)
            return
        with path.open("rb") as f:
            f.seek(start)
            while start <= end:
                block = f.read(min(end - start + 1, 131072))
                if not block:
                    break
                self.wfile.write(block)
                start += len(block)

    def route(self):
        addr = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != addr:
            return self.send_error(403)
        path = urlsplit(self.path).path
        post = self.command == "POST"
        if post and (
            self.headers.get("Origin") != "http://" + addr
            or self.headers.get("Content-Type") != "application/json"
        ):
            return self.send_error(403)
        if not post:
            if path in ("/", "/app.js", "/style.css", "/logo.svg"):
                return self.serve_file(
                    STATIC / ("index.html" if path == "/" else path[1:])
                )
            if path == "/settings":
                return self.reply(
                    {
                        "config": settings.read(),
                        "presets": settings.PRESETS,
                        "limits": settings.LIMITS,
                        "efforts": settings.EFFORTS,
                        "recommendedTranscriber": environment.DEFAULT_TRANSCRIBER,
                    }
                )
            if path == "/environment":
                return self.reply(environment.inspect())
            if path == "/version":
                return self.reply({"version": __version__})
            if path == "/jobs":
                return self.reply(
                    [
                        {
                            "id": p.parent.name,
                            "name": load(p)["name"],
                            "linked": (p.parent / "link.json").exists(),
                            "path": (cam.read_link(p.parent) or {}).get("path"),
                        }
                        for p in plans()
                    ]
                )
            if path == "/task":
                return self.reply(
                    worker.get(urlsplit(self.path).query.removeprefix("wait="))
                )
        elif path == "/settings":
            return self.reply(settings.update(read_request(self, 2 * 1024 * 1024)))
        elif path == "/agent-test":
            data = read_request(self, 2048)
            if worker.get()["state"] == "running":
                raise ValueError("已有任务正在运行")
            return self.reply({"usage": codex.test(data)})
        elif path == "/model-download":
            key = read_request(self, 256).get(
                "transcriber", environment.DEFAULT_TRANSCRIBER
            )
            environment.repositories(key)
            return self.reply(
                worker.submit(
                    "download", None, lambda task: environment.download(task, key)
                )
            )
        elif path == "/open":
            data = read_request(self, 4096)
            return self.reply(
                worker.submit(
                    "open",
                    None,
                    lambda task: operations.open_task(
                        JOBS, task, data.get("folder") is True
                    ),
                )
            )
        elif path == "/cancel":
            worker.cancel(read_request(self, 4096)["id"])
            return self.reply(worker.get())
        media = re.fullmatch(
            r"/([a-f0-9]{16})/(?:media/([0-9]{1,6})/)?(video|pointer|strip)", path
        )
        if not post and media:
            job, number, kind = media.groups()
            folder = JOBS / job
            if not (folder / "edit.json").is_file():
                return self.send_error(404)
            plan = legacy_preview.playback(folder, load(folder / "edit.json"))
            slots = recordings(plan["parts"]) if plan.get("recordingMap") else []
            slot = int(number or 0)
            if number and slot >= len(slots):
                return self.send_error(404)
            work = media_folder(folder, slot)
            direct = plan.get("direct")
            src = (
                background.recording(folder, plan, slot)
                if direct
                else work / "source.mp4"
            )
            if kind == "video":
                # Do not send the trailing Camtasia event and metadata boxes.
                limit = plan["mediaLimits"][slot] if plan.get("mediaLimits") else None
                return self.serve_file(
                    src, "video/mp4" if direct else None, limit=limit
                )
            if kind == "pointer":
                if slots and Path(slots[slot][0]).suffix.lower() == ".mp4":
                    return self.send_error(404)
                background.wait(folder, plan, "pointer")
                return self.serve_file(work / "cursor.png")
            work.mkdir(exist_ok=True)
            frames = (
                max(
                    p["sourceFrames"]
                    for p in plan["parts"]
                    if p["path"] == slots[slot][0]
                )
                if slots
                else plan["frames"]
            )
            with strip_lock:
                file = strip(
                    work,
                    frames,
                    plan["fps"],
                    source=src,
                    legacy=plan.get("_legacyPreview", False),
                )
            return self.serve_file(file)
        m = re.fullmatch(
            r"/([a-f0-9]{16})/(data|visited|overview|audio|wave|pointers|preview|save|write|render|review|accept|restore|selection|reveal|reload|discard|rendered|usage)",
            path,
        )
        if not m:
            return self.send_error(404)
        job, action = m.groups()
        folder = JOBS / job
        if not (folder / "edit.json").is_file():
            return self.send_error(404)
        if post and action == "visited":
            read_request(self, 256)
            (folder / "last-opened").touch()
            return self.reply({"ok": True})
        if post and action == "overview":
            tiles = read_request(self, 16384).get("tiles")
            return self.serve_file(
                overview(
                    folder,
                    legacy_preview.playback(folder, load(folder / "edit.json")),
                    tiles,
                )
            )
        if not post:
            if action == "usage":
                return self.reply(usage.totals(folder))
            if action == "review":
                return self.reply(get_review(job, folder))
            if action in ("wave", "pointers"):
                plan = legacy_preview.playback(folder, load(folder / "edit.json"))
                if not plan.get("direct"):
                    return self.send_error(404)
                if action == "wave":
                    background.wait(folder, plan, "audio")
                    return self.serve_file(folder / "wave.json")
                background.wait(folder, plan, "pointer")
                return self.reply(pointer_tables(folder, plan))
            if action == "preview":
                return self.serve_file(folder / "preview.mp4")
            if action == "audio":
                audio = folder / "voice.wav"
                if not audio.exists() and (folder / "recording.json").exists():
                    stream = progressive.current(folder)
                    if stream:
                        return self.serve_file(audio, "audio/wav", stream)
                    background.ensure_voice(folder)
                with lock:
                    if not audio.exists() and (folder / "recording.json").exists():
                        raise ValueError("工程音轨缺失，请重新打开工程")
                    if not audio.exists():
                        part = folder / "voice.part.wav"
                        subprocess.run(
                            [
                                "ffmpeg",
                                "-v",
                                "error",
                                "-nostdin",
                                "-y",
                                "-i",
                                str(folder / "source.mp4"),
                                "-vn",
                                "-ar",
                                "44100",
                                "-ac",
                                "1",
                                str(part),
                            ],
                            check=True,
                        )
                        part.replace(audio)
                return self.serve_file(audio)
            if action == "rendered":
                return self.serve_file(Path(load(folder / "last-render.json")["path"]))
            if action == "data":
                plan = legacy_preview.playback(folder, load_plan(folder))
                direct = plan.get("direct")
                if direct:
                    background.start(folder, plan)
                elif plan.get("recordingMap"):
                    background.wait(folder, plan, "pointer")
                pointers = (
                    pointer_tables(folder, plan)
                    if plan.get("recordingMap") and not direct
                    else []
                )
                return self.reply(
                    {
                        "plan": public(plan),
                        "pointer": pointers[0] if len(pointers) == 1 else None,
                        "pointers": pointers if len(pointers) > 1 else None,
                        "disk": operations.disk_state(folder, plan),
                        "selectionTypes": TYPES,
                        "initial": load(folder / "initial.json")["cuts"],
                        "wave": [] if direct else load(folder / "wave.json"),
                        "mediaCount": len(recordings(plan["parts"])) if direct else 0,
                        "rows": load(asr.transcript_path(folder, plan)),
                        "rendered": load(folder / "preview.json")
                        if not plan.get("recordingMap")
                        and (folder / "preview.mp4").exists()
                        and (folder / "preview.json").exists()
                        else None,
                    }
                )
        if post and action == "selection":
            data = read_request(self, 8192)
            if worker.get()["state"] == "running":
                raise ValueError("已有任务正在运行")
            plan = load_plan(folder)
            if data["revision"] != plan["revision"]:
                raise ValueError("工程已更新，请刷新后重选。")
            if plan.get("linked"):
                cam.guard(folder, plan)
            background.wait(folder, plan, "audio")
            with settings.using(settings.read()):
                if plan.get("direct") and scope(data).get("types") != ["长停顿"]:
                    plan = {
                        **plan,
                        "clicks": workspace.click_times(plan["parts"], plan["fps"]),
                    }
                result = analyze(folder, plan, data)
            return self.reply(result)
        if post and action in (
            "save",
            "write",
            "discard",
            "render",
            "review",
            "accept",
            "restore",
            "reveal",
            "reload",
        ):
            data = read_request(self)
            if action == "reveal":
                operations.reveal(
                    folder, load(folder / "edit.json"), data.get("target")
                )
                return self.reply({"ok": True})
            with lock:
                plan = operations.check_revision(folder, data)
                auto = data.get("autosave") is True
                if action == "reload":
                    return self.reply(
                        worker.submit(
                            "open",
                            job,
                            lambda task: operations.open_task(
                                JOBS, task, existing=folder
                            ),
                        )
                    )
                if action == "render":
                    return self.reply(
                        worker.submit(
                            "render",
                            job,
                            lambda task: operations.render_task(
                                folder, plan, task, data
                            ),
                        )
                    )
                if action == "review":
                    config = settings.confirmed_review(data)
                    state = worker.submit(
                        "edit",
                        job,
                        lambda task: automatic(job, folder, plan, task, auto, config),
                    )
                    return self.reply(state)
                if action == "save":
                    updated = apply(dict(plan), data)
                    if any(c.get("editId") for c in plan["cuts"] + updated["cuts"]):
                        save(
                            folder / "history" / f"{updated['revision']:08d}.json",
                            {"before": plan["cuts"], "after": updated["cuts"]},
                        )
                    save(folder / "edit.json", updated)
                    plan = updated
                if action == "discard":
                    if not plan.get("linked"):
                        raise ValueError("请从文件菜单打开原工程")
                    saved = load(folder / "saved.json")
                    saved["revision"] = plan["revision"] + 1
                    save(folder / "edit.json", saved)
                    link = cam.read_link(folder)
                    link["savedRevision"] = saved["revision"]
                    save(folder / "link.json", link)
                    previous = folder / "saved-review.json"
                    save(
                        folder / "last-review.json",
                        load(previous) if previous.exists() else {"state": "idle"},
                    )
                    reviews.pop(job, None)
                    return self.reply({"discarded": True})
                if action in ("restore", "accept"):
                    state = get_review(job, folder)
                    if state.get("run") != data.get("run"):
                        raise ValueError("复核版本已变化，请刷新")
                    if action == "restore":
                        if state.get("state") != "applied" or not state.get(
                            "automatic"
                        ):
                            raise ValueError("复核版本已变化，请刷新")
                        reviews[job] = restore_review(folder, plan, state["run"])
                    else:
                        reviews[job] = accept_review(folder, plan, state)
                        save(folder / "last-review.json", reviews[job])
                    plan = load_plan(folder)
                disk = operations.disk_state(folder, plan, auto or action == "write")
                return self.reply({"revision": plan["revision"], "disk": disk})
        self.send_error(404)

    def do_GET(self):
        try:
            self.route()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (
            ValueError,
            KeyError,
            TypeError,
            OSError,
            subprocess.SubprocessError,
            RuntimeError,
            ImportError,
        ) as e:
            self.reply({"error": str(e)}, 400)

    do_POST = do_GET


if __name__ == "__main__":
    url = "http://127.0.0.1:8765"
    server = ThreadingHTTPServer(("127.0.0.1", 8765), Handler)
    if os.getenv("SNOWFOXCUT_OPEN"):
        query = os.getenv("SNOWFOXCUT_QUERY", "")
        webbrowser.open(url + ("/?" + query if query else ""))
    print(url, flush=True)
    server.serve_forever()
