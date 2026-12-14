"""Exercise the file boundary without touching a user's project or calling an Agent."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut import cam, operations, workspace
from snowfoxcut.library import save
from snowfoxcut.media import HZ
from snowfoxcut.sources import inspect_sources
from snowfoxcut.tasks import Task, run_agent


def make_clip(key, start, offset, frames):
    attrs = {
        "start": start * 2,
        "duration": frames * 2,
        "mediaStart": offset * 2,
        "mediaDuration": frames * 2,
    }
    return dict(
        _type="UnifiedMedia",
        id=key,
        **attrs,
        audio=dict(**attrs, src=5, id=key + 1, attributes={}),
        video=dict(
            **attrs,
            src=5,
            id=key + 2,
            parameters={"cursorScale": {"defaultValue": 1.5}},
        ),
    )


class LinkedProjects(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.jobs = self.root / "jobs"
        self.path = self.root / "访谈片段.tscproj"
        self.source = self.root / "a.trec"
        self.source.write_bytes(b"source")
        clips = [make_clip(10, 0, 100, 30), make_clip(20, 30, 12, 30)]
        scene = {"csml": {"tracks": [{"medias": clips, "trackIndex": 0}]}}
        doc = {
            "editRate": 60,
            "videoFormatFrameRate": 30,
            "timeline": {"sceneTrack": {"scenes": [scene]}, "trackAttributes": [{}]},
            "sourceBin": [{"id": 5, "src": r"C:\media\a.trec", "sourceTracks": []}],
            "metadata": {"title": "访谈片段"},
        }
        self.original = json.dumps(doc, indent=2).encode()
        self.path.write_bytes(self.original)
        for name, value in (
            ("snowfoxcut.sources.probe", {"video": True, "audio": [1], "duration": 10}),
            ("snowfoxcut.workspace.click_times", []),
            ("snowfoxcut.workspace.pcm", np.zeros(2 * HZ)),
        ):
            mock = patch(name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        with (
            patch(
                "snowfoxcut.workspace.preview",
                side_effect=lambda a, b, f, t: (f / "source.mp4").touch(),
            ),
            patch("snowfoxcut.workspace.transcribe") as transcribe,
        ):
            result = workspace.open_project(self.root, self.jobs, Task("open"))
            transcribe.assert_not_called()
        self.folder = self.jobs / result["job"]
        self.plan = json.loads((self.folder / "edit.json").read_text())

    def cut(self, start=5, end=10):
        self.plan["cuts"] = [
            {"start": start, "end": end, "enabled": True, "review": False}
        ]
        self.plan["revision"] += 1
        save(self.folder / "edit.json", self.plan)

    def test_open_keeps_order_and_only_retained_ranges(self):
        self.assertEqual(self.plan["frames"], 60)
        self.assertEqual(
            [(a, n) for _, a, n in cam.geometry(self.plan)], [(100, 30), (12, 30)]
        )
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual((self.folder / "asr.json").read_text(), "[]")
        self.assertIsNone(cam.backup_for(self.path))

    def test_manual_save_then_autosave_and_reopen(self):
        self.cut()
        self.assertTrue(operations.disk_state(self.folder, self.plan)["dirty"])
        self.assertEqual(self.path.read_bytes(), self.original)
        state = cam.write_project(self.folder, self.plan)
        backup = Path(state["backup"])
        self.assertRegex(backup.name, r"^【原始备份\d{14}】访谈片段\.tscproj$")
        self.assertEqual(backup.read_bytes(), self.original)
        _, parts, _ = inspect_sources(self.path, timeline=True)
        self.assertEqual(
            [(p["offset"], p["frames"]) for p in parts], [(100, 5), (110, 20), (12, 30)]
        )
        ids = [
            n["id"]
            for c in cam.track(json.loads(self.path.read_text()))["medias"]
            for n in (c, c["video"], c["audio"])
        ]
        self.assertEqual(len(ids), len(set(ids)))
        self.cut(25, 40)
        self.assertFalse(operations.disk_state(self.folder, self.plan, True)["dirty"])
        self.assertEqual(cam.backup_for(self.path), backup)
        self.assertEqual(backup.read_bytes(), self.original)
        self.assertEqual(self.source.read_bytes(), b"source")
        self.assertEqual(cam.project_file(self.root), self.path)
        with self.assertRaises(ValueError):
            cam.project_file(backup)
        reopened = workspace.open_project(self.root, self.jobs, Task("open"))
        self.assertEqual(reopened["job"], self.folder.name)
        self.plan.update(cuts=[], revision=3)
        cam.write_project(self.folder, self.plan)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_no_changes_no_backup(self):
        self.plan.update(revision=1)
        cam.write_project(self.folder, self.plan)
        self.assertIsNone(cam.backup_for(self.path))

    def test_conflict_and_missing_backup_prevent_write(self):
        self.cut()
        self.path.write_bytes(b"changed")
        result = operations.disk_state(self.folder, self.plan, True)
        self.assertEqual(result["error"], cam.CONFLICT)
        self.assertEqual(self.path.read_bytes(), b"changed")
        self.path.write_bytes(self.original)
        backup = Path(cam.write_project(self.folder, self.plan)["backup"])
        saved = self.path.read_bytes()
        backup.unlink()
        self.cut(1, 4)
        with self.assertRaisesRegex(ValueError, "备份"):
            cam.write_project(self.folder, self.plan)
        self.assertEqual(self.path.read_bytes(), saved)

    def test_recording_changed(self):
        self.cut()
        self.source.write_bytes(b"new recording")
        with self.assertRaisesRegex(ValueError, "外部"):
            cam.write_project(self.folder, self.plan)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_legacy_never_writes_template(self):
        self.cut()
        self.plan.pop("linked")
        with tempfile.TemporaryDirectory() as old:
            self.assertFalse(
                operations.disk_state(Path(old), self.plan, True)["linked"]
            )
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_cancel_render_keeps_existing_output(self):
        target = self.root / "video.mp4"
        target.write_bytes(b"keep")
        task = Task("render")

        def render(plan, path, task):
            path.write_bytes(b"temporary")
            task.cancel()
            return path

        with (
            patch("snowfoxcut.desktop.choose_output", return_value=target),
            patch("snowfoxcut.operations.render_video", side_effect=render),
        ):
            task.execute(
                lambda t: operations.render_task(
                    self.folder, self.plan, t, {"name": "video"}
                )
            )
        self.assertEqual(task.snapshot()["state"], "cancelled")
        self.assertEqual(target.read_bytes(), b"keep")
        self.assertFalse(list(self.root.glob(".snowfoxcut-*")))

    def test_agent_process_uses_stdin(self):
        task = Task("edit")
        cmd = [sys.executable, "-c", "import sys; print(sys.stdin.read())"]
        result = run_agent(
            task, cmd, input="中文", text=True, encoding="utf-8", timeout=5, check=False
        )
        self.assertEqual(result.stdout.strip(), "中文")
