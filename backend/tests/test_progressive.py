"""Synthetic recordings and disposable workspaces only."""

import struct
import tempfile
import threading
import unittest
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from snowfoxcut import background, cam, progressive, trec_index, workspace
from snowfoxcut.library import save
from snowfoxcut.tasks import Task, Worker


def box(tag, data=b""):
    return struct.pack(">I4s", 8 + len(data), tag) + data


def media_track(video):
    if video:
        config = bytes.fromhex("01640028ffe1000727640028ac0000")
        entry = box(b"avc1", bytes(78) + box(b"avcC", config))
    else:
        config = bytes(17) + b"\x40\x15" + bytes(11) + bytes.fromhex("05808080021210")
        entry = box(b"mp4a", bytes(28) + box(b"esds", config))
    table = box(b"stbl", box(b"stsd", struct.pack(">II", 0, 1) + entry))
    duration = box(b"mdhd", bytes(12) + struct.pack(">II", 30, 90))
    handler = box(b"hdlr", bytes(8) + (b"vide" if video else b"soun"))
    return box(b"trak", box(b"mdia", duration + handler + box(b"minf", table)))


class ProgressiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.src = self.root / "screen.trec"
        self.prefix = (
            box(b"ftyp")
            + box(b"free")
            + box(b"mdat")
            + box(b"moov", media_track(True) + media_track(False))
        )
        self.src.write_bytes(
            self.prefix + box(b"free") + box(b"TSCR") + box(b"TSCM", b"private")
        )
        self.plan = {
            "direct": True,
            "parts": [
                {"path": str(self.src), "scale": 1, "frames": 90, "at": 0, "offset": 0}
            ],
            "fps": 30,
            "frames": 90,
        }
        self.folder = self.root / "job"
        save(self.folder / "edit.json", self.plan)
        save(
            self.folder / "link.json",
            {
                "path": str(self.root / "demo.tscproj"),
                "media": cam.media_stamps(self.plan["parts"]),
            },
        )

    def test_video_range_ends_before_cursor_metadata(self):
        info = trec_index.inspect(self.src)
        self.assertEqual(info["duration"], 3)
        self.assertEqual(info["videoBytes"], len(self.prefix))
        self.assertEqual(background.recording(self.folder, self.plan, 0), self.src)
        self.src.write_bytes(b"replacement")
        with self.assertRaisesRegex(ValueError, "外部"):
            background.recording(self.folder, self.plan, 0)

    def test_unknown_and_truncated_headers_are_not_assumed_playable(self):
        for data in [
            b"",
            self.prefix[:22],
            self.src.read_bytes().replace(b"avc1", b"hvc1"),
            self.src.read_bytes().replace(b"mp4a", b"abcd"),
        ]:
            self.src.write_bytes(data)
            self.assertIsNone(trec_index.inspect(self.src))

    def test_audio_read_waits_until_the_requested_range_is_published(self):
        path = self.root / "staging"
        path.write_bytes(b"abcdef")
        stream = progressive.Stream(path, self.plan)
        stream.progress(2)
        self.assertEqual(stream.read(0, 6), b"ab")
        with ThreadPoolExecutor(1) as pool:
            read = pool.submit(stream.read, 2, 4)
            stream.progress(6)
            self.assertEqual(read.result(timeout=1), b"cdef")
        stream.done = True
        self.assertEqual(stream.read(6, 1), b"")

    def test_repeated_interleaved_clips_exact_samples_and_wave(self):
        stride = 1470
        parts = []
        expected = b""
        for at, (name, start) in enumerate([("a", 2), ("b", 1), ("a", 0), ("b", 1)]):
            source = self.root / (name + ".wav")
            chunks = [
                struct.pack("<h", n + (10 if name == "b" else 1000)) * stride
                for n in range(4)
            ]
            with wave.open(str(source), "wb") as f:
                f.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
                f.writeframes(b"".join(chunks))
            expected += chunks[start]
            parts.append({"path": str(source), "offset": start, "frames": 1, "at": at})
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            levels = progressive.publish(
                self.folder, tmp, {"frames": 4, "parts": parts, "fps": 30}, lambda: None
            )
        self.assertEqual(len(levels), 13)
        with wave.open(str(self.folder / "voice.wav"), "rb") as f:
            self.assertEqual(f.readframes(f.getnframes()), expected)

    def test_one_writer_per_job_and_safe_retry(self):
        gate = threading.Event()

        def work(folder, plan):
            gate.wait(timeout=2)
            raise ValueError("read failed")

        with patch.object(background, "_audio", side_effect=work) as make:
            one = background.schedule(self.folder, self.plan, "audio")
            two = background.schedule(self.folder, self.plan, "audio")
            self.assertIs(one, two)
            gate.set()
            with self.assertRaises(ValueError):
                one.result()
            self.assertEqual(make.call_count, 1)
            self.assertFalse((self.folder / "voice.wav").exists())
        with patch.object(background, "_audio") as make:
            background.ensure_audio(self.folder)
            make.assert_called_once()

    def test_review_waits_before_reading_audio(self):
        with (
            patch.object(
                background, "ensure_audio", side_effect=ValueError("not ready")
            ),
            patch.object(workspace, "pcm") as decode,
        ):
            with self.assertRaisesRegex(ValueError, "not ready"):
                workspace.prepare_review(self.folder, self.plan, Task("edit"))
            decode.assert_not_called()

    def test_wait_only_watches_requested_open(self):
        worker = Worker()
        gate = threading.Event()
        first = worker.submit(
            "open", None, lambda _: gate.wait(timeout=2) and {"job": "ok"}
        )
        self.assertEqual(worker.get("other")["state"], "running")
        gate.set()
        self.assertEqual(worker.get(first["id"])["job"], "ok")

    def test_no_partial_publication_on_source_conflict(self):
        def check():
            raise ValueError("changed")

        with (
            tempfile.TemporaryDirectory(dir=self.root) as tmp,
            patch.object(progressive.Stream, "write") as write,
        ):

            def fake(plan, feed):
                stream = progressive.current(self.folder)
                stream.path.write_bytes(bytes(stream.size))

            write.side_effect = fake
            with self.assertRaisesRegex(ValueError, "changed"):
                progressive.publish(self.folder, tmp, self.plan, check)
        self.assertIsNone(progressive.current(self.folder))
        self.assertFalse((self.folder / "voice.wav").exists())
