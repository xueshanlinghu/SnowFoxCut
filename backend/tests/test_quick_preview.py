import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from snowfoxcut import quick_preview, render
from snowfoxcut.media import timeline_audio
from snowfoxcut.tasks import Task


class QuickPreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.jobs = Path(tmp.name)
        self.src = self.jobs / "original.trec"
        self.src.write_bytes(b"example")
        self.parts = [
            {
                "at": 0,
                "path": str(self.src),
                "offset": 10,
                "frames": 60,
                "sourceFrames": 240,
                "scale": 1.5,
            },
            {
                "at": 60,
                "path": str(self.src),
                "offset": 100,
                "frames": 90,
                "sourceFrames": 240,
                "scale": 1.5,
            },
        ]

    def test_each_recording_uses_its_own_furthest_frame(self):
        parts = [
            self.parts[0],
            {**self.parts[1], "path": "other.trec"},
            {**self.parts[0], "offset": 5, "at": 150, "scale": 1},
        ]
        with patch.object(quick_preview, "check_streams") as check:
            quick_preview.validate(parts, 30)
        self.assertEqual(
            [v.args for v in check.call_args_list],
            [(str(self.src), 69 / 30), ("other.trec", 189 / 30)],
        )
        self.assertEqual(
            quick_preview.recordings(parts),
            [(str(self.src), 1.5), ("other.trec", 1.5), (str(self.src), 1)],
        )

    def test_interleaved_voice_uses_project_order_and_one_decode_per_file(self):
        parts = [
            {"path": path, "offset": start, "frames": 1, "at": i}
            for i, (path, start) in enumerate([("a", 2), ("b", 0), ("a", 1), ("a", 2)])
        ]

        def decode(task, args):
            self.assertNotIn("libx264", args)
            n = 1 if args[1] == "a" else 10
            Path(args[-1]).write_bytes(
                b"".join(bytes([n + i]) * 2940 for i in range(4))
            )

        with patch.object(quick_preview, "run", side_effect=decode) as run:
            quick_preview.project_audio(parts, 30, self.jobs, Task("open"))
            self.assertEqual(run.call_count, 2)
        with wave.open(str(self.jobs / "voice.wav"), "rb") as f:
            self.assertEqual(f.getnframes(), 4 * 1470)
            self.assertEqual(
                f.readframes(4 * 1470),
                b"".join(bytes([v]) * 2940 for v in [3, 10, 2, 3]),
            )

    def test_multiple_sources_can_be_reused_and_exported_in_arbitrary_order(self):
        a, b = self.parts
        other = {**b, "path": "second.trec"}
        sequence = [
            a,
            other,
            {**a, "at": 150, "offset": 12},
            {**a, "at": 210, "offset": 10},
        ]
        runs = render.recording_runs(sequence, [(0, 54), (69, 270)])
        self.assertEqual(
            [(p["path"], ranges) for p, ranges in runs],
            [
                (str(self.src), [(10, 64)]),
                ("second.trec", [(109, 190)]),
                (str(self.src), [(12, 72)]),
                (str(self.src), [(10, 70)]),
            ],
        )

    def test_cache_needs_all_recordings_but_can_rebuild_pointers(self):
        parts = [self.parts[0], {**self.parts[1], "path": "second.trec"}]
        p = {"parts": parts, "recordingMap": [[0, 10, 60, 0], [60, 100, 90, 1]]}
        (self.jobs / "voice.wav").touch()
        for i in (0, 1):
            self.assertFalse(quick_preview.ready(self.jobs, p))
            folder = quick_preview.media_folder(self.jobs, i)
            folder.mkdir(exist_ok=True)
            for name in ["source.mp4", "pointer.json", "cursor.png", "recording.json"]:
                (folder / name).touch()
        self.assertTrue(quick_preview.ready(self.jobs, p))
        (folder / "pointer.json").unlink()
        self.assertTrue(quick_preview.ready(self.jobs, p))
        (folder / "source.mp4").unlink()
        self.assertFalse(quick_preview.ready(self.jobs, p))

    def test_codec_mismatch_or_timing_offset_rejected(self):
        audio = {
            "codec_name": "aac",
            "profile": "LC",
            "codec_type": "audio",
            "start_time": "0",
            "duration": 8,
        }
        video = {
            "codec_name": "h264",
            "codec_type": "video",
            "start_time": "0",
            "duration": 8,
            "pix_fmt": "yuv420p",
        }
        with (
            patch.object(quick_preview.subprocess, "check_output"),
            patch.object(
                quick_preview.json, "loads", return_value={"streams": [audio, video]}
            ),
        ):
            quick_preview.validate(self.parts, 30)
            audio["start_time"] = "0.5"
            with self.assertRaisesRegex(ValueError, "从零开始"):
                quick_preview.validate(self.parts, 30)
            audio["start_time"] = "0"
            video["codec_name"] = "other"
            with self.assertRaisesRegex(ValueError, "H.264"):
                quick_preview.validate(self.parts, 30)

    def test_reuse_immutable_media_but_not_stale_content(self):
        def encode(task, args):
            self.assertEqual(args[args.index("-c") + 1], "copy")
            self.assertNotIn("libx264", args)
            Path(args[-1]).write_bytes(b"mp4")

        with patch.object(quick_preview, "run", side_effect=encode) as run:
            for i in range(3):
                folder = self.jobs / str(i)
                folder.mkdir()
                if i == 2:
                    self.src.write_bytes(b"updated")
                quick_preview.cached_media(self.src, folder, self.jobs, Task("open"))
                self.assertEqual(run.call_count, 1 if i < 2 else 2)
                self.assertEqual((folder / "source.mp4").read_bytes(), b"mp4")

    def test_failure_never_leaves_source_time_audio_in_project(self):
        folder = self.jobs / "work"
        folder.mkdir()
        with (
            patch.object(quick_preview, "run", side_effect=ValueError("media")),
            self.assertRaisesRegex(ValueError, "media"),
        ):
            quick_preview.prepare(self.parts, 30, folder, self.jobs, Task("open"))
        self.assertEqual(timeline_audio(folder), (folder / "source.mp4", 1))
        (folder / "recording.json").touch()
        self.assertEqual(timeline_audio(folder), (folder / "voice.wav", 0))

    def test_export_maps_new_cut_across_original_seam(self):
        plan = {
            "fps": 30,
            "parts": self.parts,
            "frames": 150,
            "cuts": [{"start": 50, "end": 72, "enabled": True}],
            "recordingMap": [[0, 10, 60], [60, 100, 90]],
        }
        out = self.jobs / "render.mp4"

        def encode(runs, fps, folder, task):
            ((part, intervals),) = runs
            source = Path(part["path"])
            self.assertEqual(intervals, [(10, 60), (112, 190)])
            self.assertEqual(source, self.src)
            file = folder / "output.mp4"
            file.write_bytes(b"rendered")
            return file

        with (
            patch.object(render, "render_recordings", side_effect=encode),
            patch.object(
                render,
                "probe",
                return_value={"video": True, "audio": True, "duration": 128 / 30},
            ),
        ):
            self.assertEqual(render.render_video(plan, out), out)
        self.assertEqual(out.read_bytes(), b"rendered")
