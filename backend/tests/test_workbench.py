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
        clips = [make_clip(10, 0, 100, 30), make_clip(20, 30, 150, 30)]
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

        def quick(parts, fps, folder, jobs, task):
            for name in (
                "source.mp4",
                "voice.wav",
                "cursor.png",
                "pointer.json",
                "recording.json",
            ):
                (folder / name).touch()
            return [[p["at"], p["offset"], p["frames"]] for p in parts]

        with (
            patch("snowfoxcut.quick_preview.check_streams"),
            patch("snowfoxcut.quick_preview.prepare", side_effect=quick),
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

    def test_mp4_between_two_ranges_of_one_recording(self):
        from snowfoxcut import background, protection, quick_preview, sources

        doc = json.loads(self.original)
        video = self.root / "insert.MP4"
        video.write_bytes(b"video")
        doc["sourceBin"].append(
            {"id": 6, "src": r"C:\media\insert.MP4", "sourceTracks": []}
        )
        clips = doc["timeline"]["sceneTrack"]["scenes"][0]["csml"]["tracks"][0][
            "medias"
        ]
        middle = make_clip(30, 30, 10, 50)
        middle["video"]["src"] = middle["audio"]["src"] = 6
        clips[1:] = [middle, make_clip(20, 80, 150, 30)]
        self.path.write_text(json.dumps(doc))
        inspected = {}
        _, parts, fps = inspect_sources(self.path, timeline=True, inspected=inspected)
        self.assertEqual(inspected[video]["videoBytes"], 5)
        self.assertEqual(
            quick_preview.mapping(parts),
            [[0, 100, 30, 0], [30, 10, 50, 1], [80, 150, 30, 0]],
        )
        save(self.folder / "pointer.json", {"size": 16, "events": []})
        plan = {"parts": parts, "cuts": []}
        self.assertEqual(
            [t["size"] for t in quick_preview.pointers(self.folder, plan)], [16, 0]
        )
        with patch.object(sources, "sections", side_effect=AssertionError):
            self.assertEqual(sources.click_times([parts[1]], fps), [])
        self.assertEqual(protection.inserts(plan), [(30, 80)])
        with patch.object(
            cam,
            "read_link",
            return_value={
                "path": str(self.path),
                "media": {str(video): [5, video.stat().st_mtime_ns]},
            },
        ):
            self.assertEqual(background.recording(self.folder, plan, 1), video)
            video.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                background.recording(self.folder, plan, 1)

    def test_full_review_protects_mp4_but_keeps_hand_edits(self):
        from snowfoxcut.protection import preserve_inserts

        original = [{"start": 26, "end": 33, "editId": "hand"}]
        plan = {
            "parts": [{"at": 30, "frames": 50, "path": "insert.mp4"}],
            "cuts": [
                {"start": 0, "end": 10},
                {"start": 22, "end": 30},
                {"start": 32, "end": 35},
                {"start": 75, "end": 85},
                {"start": 80, "end": 90},
            ],
        }
        self.assertEqual(
            preserve_inserts(plan, original)["cuts"],
            [plan["cuts"][0], *original, plan["cuts"][-1]],
        )
        self.assertEqual(
            preserve_inserts(plan, [])["cuts"],
            [plan["cuts"][0], plan["cuts"][1], plan["cuts"][-1]],
        )

    def test_open_keeps_order_and_only_retained_ranges(self):
        self.assertEqual(self.plan["frames"], 60)
        self.assertEqual(
            [(a, n) for _, a, n in cam.geometry(self.plan)], [(100, 30), (150, 30)]
        )
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual((self.folder / "asr.json").read_text(), "[]")
        self.assertIsNone(cam.backup_for(self.path))

    def test_invalid_second_recording_fails_before_media_processing(self):
        doc = json.loads(self.original)
        track = cam.track(doc)
        clip = track["medias"][1]
        clip["video"]["src"] = clip["audio"]["src"] = 6
        (self.root / "b.trec").write_bytes(b"second")
        doc["sourceBin"].append({"id": 6, "src": "b.trec", "sourceTracks": []})
        self.path.write_text(json.dumps(doc))
        current = self.path.read_bytes()
        with (
            patch(
                "snowfoxcut.quick_preview.check_streams",
                side_effect=[None, ValueError("音轨不支持")],
            ) as check,
            patch("snowfoxcut.quick_preview.run") as run,
            patch("snowfoxcut.render.encode") as encode,
        ):
            with self.assertRaisesRegex(ValueError, "音轨不支持"):
                workspace.open_project(self.path, self.jobs, Task("open"))
            self.assertEqual(check.call_count, 2)
            run.assert_not_called()
            encode.assert_not_called()
        self.assertEqual(self.path.read_bytes(), current)
        self.assertEqual(list(self.jobs.iterdir()), [self.folder])
        self.assertEqual(
            json.loads((self.folder / "edit.json").read_bytes()), self.plan
        )

    def test_preview_failure_is_terminal_and_cleans_temporary_job(self):
        def fail(parts, fps, folder, jobs, task):
            (folder / "source.mp4").touch()
            raise ValueError("预览准备失败")

        with (
            patch("snowfoxcut.quick_preview.check_streams"),
            patch("snowfoxcut.quick_preview.prepare", side_effect=fail),
            patch("snowfoxcut.render.encode") as encode,
        ):
            task = Task("open")
            task.execute(
                lambda t: workspace.open_project(self.path, self.jobs, t, fresh=True)
            )
            self.assertEqual(task.snapshot()["state"], "failed")
            self.assertIn("预览准备失败", task.snapshot()["error"])
            encode.assert_not_called()
        self.assertEqual(list(self.jobs.iterdir()), [self.folder])
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(
            json.loads((self.folder / "edit.json").read_bytes()), self.plan
        )

    def test_existing_cached_preview_does_not_require_conversion(self):
        self.plan.pop("recordingMap")
        save(self.folder / "edit.json", self.plan)
        with (
            patch("snowfoxcut.quick_preview.prepare") as prepare,
            patch("snowfoxcut.render.encode") as encode,
        ):
            result = workspace.open_project(self.path, self.jobs, Task("open"))
            self.assertEqual(result["job"], self.folder.name)
            prepare.assert_not_called()
            encode.assert_not_called()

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
            [(p["offset"], p["frames"]) for p in parts],
            [(100, 5), (110, 20), (150, 30)],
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
