"""One local media/Agent worker. Progress and cancellation never depend on an open tab."""

import os
import signal
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager


class Cancelled(Exception):
    pass


class Task:
    def __init__(self, kind, job=None):
        self._lock = threading.RLock()
        self.finished = threading.Event()
        self._cancel = False
        self._process = None
        self._frozen = False
        self.started = time.monotonic()
        self.data = {
            "id": uuid.uuid4().hex,
            "job": job,
            "kind": kind,
            "state": "running",
            "step": "prepare",
            "percent": None,
            "elapsed": 0,
            "cancellable": True,
        }

    def snapshot(self):
        with self._lock:
            if self.data["state"] == "running":
                self.data["elapsed"] = round(time.monotonic() - self.started, 1)
            return self.data.copy()

    def report(self, step, percent=None, **extra):
        with self._lock:
            self.check()
            self.data.update(step=step, percent=percent, **extra)

    def check(self):
        if self._cancel:
            raise Cancelled()

    def commit(self):
        with self._lock:
            self.check()
            self._frozen = True
            self.data["cancellable"] = False

    def cancel(self):
        with self._lock:
            if self._frozen or self.data["state"] != "running":
                return
            self._cancel = True
            self.data.update(step="cancelling", cancellable=False)
            if self._process and self._process.poll() is None:
                stop(self._process)

    @contextmanager
    def process(self, cmd, **kw):
        with self._lock:
            self.check()
            child = subprocess.Popen(cmd, start_new_session=True, **kw)
            self._process = child
        try:
            yield child
        finally:
            if child.poll() is None:
                stop(child)
            child.wait()
            for stream in (child.stdout, child.stderr, child.stdin):
                if stream and not stream.closed:
                    stream.close()
            with self._lock:
                self._process = None
            self.check()

    def execute(self, work):
        try:
            result = work(self) or {}
            self.check()
            state = "done"
        except Cancelled:
            result = {}
            state = "cancelled"
        except Exception as e:  # noqa: BLE001 - report worker failures to the task panel
            result = {"error": str(e) or type(e).__name__}
            state = "cancelled" if self._cancel else "failed"
        with self._lock:
            self.data.update(result)
            self.data.update(
                state=state,
                elapsed=round(time.monotonic() - self.started, 1),
                cancellable=False,
            )
            if state == "done":
                self.data.update(percent=100)
            self.finished.set()


def stop(child):
    try:
        if os.name == "posix":
            os.killpg(child.pid, signal.SIGKILL)
        else:
            child.kill()
    except ProcessLookupError:
        pass


class Worker:
    def __init__(self):
        self._lock = threading.Lock()
        self.current = None

    def get(self, wait_for=None):
        with self._lock:
            task = self.current
        if not task:
            return {"state": "idle"}
        if wait_for == task.data["id"] and task.data["kind"] == "open":
            task.finished.wait(0.45)
        return task.snapshot()

    def submit(self, kind, job, work):
        with self._lock:
            if self.current and self.current.snapshot()["state"] == "running":
                raise ValueError("已有任务正在运行")
            task = self.current = Task(kind, job)
            threading.Thread(target=task.execute, args=(work,), daemon=True).start()
            return task.snapshot()

    def cancel(self, key):
        with self._lock:
            if self.current and self.current.data["id"] == key:
                self.current.cancel()


def run_agent(task, cmd, *, input, timeout, **kw):
    if task is None:
        return subprocess.run(
            cmd,
            input=input,
            timeout=timeout,
            capture_output=True,
            check=kw.pop("check", False),
            **kw,
        )
    kw.pop("check", None)
    with task.process(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw
    ) as p:
        stdout, stderr = p.communicate(input, timeout=timeout)
        return subprocess.CompletedProcess(cmd, p.returncode, stdout, stderr)


def encode(cmd, task, frames, step, cwd=None):
    if task is None:
        subprocess.run(cmd, cwd=cwd, check=True)
        return
    cmd = [cmd[0], "-nostats", "-progress", "pipe:1", *cmd[1:]]
    with task.process(
        cmd, cwd=cwd, stdout=subprocess.PIPE, text=True, encoding="utf-8"
    ) as p:
        for line in p.stdout:
            if line.startswith("frame="):
                n = min(frames, int(line.split("=")[1]))
                task.report(
                    step,
                    min(99, int(n * 100 / frames)),
                    frame=n,
                    total=frames,
                )
        p.stdout.close()
        if p.wait():
            raise ValueError("视频处理失败，请检查素材和可用空间")
