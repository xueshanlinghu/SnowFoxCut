"""Pointer coordinates and cache-only upgrades, using synthetic recordings."""

import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from snowfoxcut import background, cam, cursor, legacy_preview, sources
from snowfoxcut.library import save


def record(fmt, *args):
    return struct.pack("<II", 1, struct.calcsize(fmt)) + struct.pack(fmt, *args)


def icon(width, height, x, y):
    buf = io.BytesIO()
    Image.new("RGBA", (width, height), "white").save(buf, format="PNG")
    png = buf.getvalue()
    header = struct.pack("<IdIIIIII", len(png) + 56, 0, 42, 0, 0, len(png), x, y)
    return {
        "f1": struct.pack("<II", 2, 0) + header + png + bytes(24),
        "f2": record("<dii", 0, 1100, 250),
        "f6": record("<diiii", 0, 1000, 50, 1920, 1080),
        "f3": record("<dd", 0, 1),
    }


class CursorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / "job"
        self.folder.mkdir()
        self.template = self.root / "sample.tscproj"
        self.template.write_bytes(b"template")
        self.src = self.root / "sample.trec"
        self.src.write_bytes(b"original")
        self.part = {
            "at": 0,
            "path": str(self.src),
            "scale": 2.25,
            "frames": 60,
            "offset": 0,
            "sourceFrames": 60,
        }
        self.plan = {
            "template": str(self.template),
            "source": str(self.src),
            "fps": 30,
            "frames": 60,
            "parts": [self.part],
            "cuts": [{"start": 3, "end": 10, "enabled": True, "locked": True}],
        }

    def test_top_bottom_and_text_hotspots_match_export(self):
        for width, height, x, y, scale, expected in [
            (64, 64, 0, 63, 2.25, (100, 200)),
            (64, 64, 13, 63, 2.25, (71, 200)),
            (64, 64, 19, 43, 2.25, (57, 155)),
            (32, 24, 4, 0, 1, (96, 177)),
            (48, 32, 6, 15, 1.5, (91, 176)),
        ]:
            with self.subTest(x=x, y=y):
                data = icon(width, height, x, y)
                events = []
                cursor.atlas(data, scale, self.folder, 30, 30, events=events)
                self.assertEqual(events, [[0, 0, *expected]])
                cursor.atlas(data, scale, self.folder, 30, 30, target="1")
                self.assertIn(
                    f"overlay@mouse1 x {expected[0]},overlay@mouse1 y {expected[1]};",
                    (self.folder / "mouse.cmd").read_text(),
                )

    def test_migrate_missing_or_old_slots_only_once(self):
        plan = {
            **self.plan,
            "parts": [self.part, {**self.part, "at": 60, "scale": 1}],
            "linked": True,
            "recordingMap": [[0, 0, 60, 0], [60, 0, 60, 1]],
        }
        save(self.folder / "edit.json", plan)
        save(
            self.folder / "link.json",
            {"path": str(self.template), "media": cam.media_stamps(plan["parts"])},
        )
        save(self.folder / "pointer.json", {"size": 64, "events": [[0, 0, 0, 0]]})
        (self.folder / "cursor.png").write_bytes(b"old")
        with patch.object(cursor, "sections", return_value=icon(64, 64, 0, 63)) as load:
            background.wait(self.folder, plan, "pointer")
            self.assertEqual(load.call_count, 2)
            for work in [self.folder, self.folder / "media-1"]:
                self.assertTrue(cursor.cached(work))
                self.assertEqual(
                    json.loads((work / "pointer.json").read_bytes())["events"],
                    [[0, 0, 100, 200]],
                )
            background.wait(self.folder, {**plan, "direct": True}, "pointer")
            self.assertEqual(load.call_count, 2)
            (self.folder / "media-1" / "pointer.json").write_bytes(b"broken")
            background.wait(self.folder, plan, "pointer")
            self.assertEqual(load.call_count, 3)
        self.assertEqual(json.loads((self.folder / "edit.json").read_bytes()), plan)
        self.assertFalse((self.folder / "voice.wav").exists())

    def test_failed_migration_preserves_previous_cache(self):
        plan = {**self.plan, "recordingMap": [[0, 0, 60]], "linked": True}
        save(
            self.folder / "link.json",
            {"path": str(self.template), "media": cam.media_stamps(plan["parts"])},
        )
        for name in ["pointer.json", "cursor.png"]:
            (self.folder / name).write_bytes(b"previous")
        self.src.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            background.wait(self.folder, plan, "pointer")
        for name in ["pointer.json", "cursor.png"]:
            self.assertEqual((self.folder / name).read_bytes(), b"previous")

    def test_legacy_proxy_replaced_in_memory_only(self):
        self.plan["version"] = sources.version_of(self.template, self.plan["parts"])
        del self.part["offset"], self.part["sourceFrames"]
        save(self.folder / "edit.json", self.plan)
        with patch("snowfoxcut.trec_index.inspect", return_value={"videoBytes": 1234}):
            plan = legacy_preview.playback(self.folder, self.plan)
            self.assertTrue(plan["direct"])
            self.assertEqual(plan["mediaLimits"], [1234])
            self.assertEqual(plan["recordingMap"], [[0, 0, 60]])
            self.assertEqual(plan["cuts"], self.plan["cuts"])
            self.assertEqual(background.recording(self.folder, plan, 0), self.src)
            self.assertEqual(
                json.loads((self.folder / "edit.json").read_bytes()), self.plan
            )
            self.src.write_bytes(b"replacement")
            self.assertIs(legacy_preview.playback(self.folder, self.plan), self.plan)
            with self.assertRaises(ValueError):
                background.recording(self.folder, plan, 0)
