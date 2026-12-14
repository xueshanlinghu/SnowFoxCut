import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from snowfoxcut.pacing import defaults, retake_in
from snowfoxcut.render import camtasia


class RetakeTests(unittest.TestCase):
    def test_only_extend_into_quiet_audio(self):
        db = np.full(400, -80.0)
        self.assertEqual(retake_in(db, 15, 60, 30, defaults()), 58)
        db[200:] = -17
        self.assertEqual(retake_in(db, 15, 60, 30, defaults()), 57)
        db[192] = -22
        self.assertEqual(retake_in(db, 15, 60, 30, defaults()), 58)
        db[198] = -21
        self.assertEqual(retake_in(db, 15, 60, 30, defaults()), 60)

    def test_original_filename_survives_workspace_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            title = "02.1 【访谈】声音与色彩：夏日花园"
            template = base / (title + ".tscproj")
            track = {"medias": [{"video": {"src": 1}, "audio": {"src": 1}}]}
            scene = {"csml": {"tracks": [track]}}
            doc = {
                "editRate": 30000,
                "sourceBin": [{"id": 1}],
                "metadata": {},
                "timeline": {"sceneTrack": {"scenes": [scene]}},
            }
            raw = json.dumps(doc).encode()
            template.write_bytes(raw)
            trec = base / "test.trec"
            trec.write_bytes(b"mock")
            output = base / "V3"
            output.mkdir()
            camtasia(
                {
                    "name": "Demo V3",
                    "template": str(template),
                    "source": str(trec),
                    "fps": 30,
                    "frames": 100,
                    "cuts": [],
                },
                output,
            )
            final = output / template.name / template.name
            self.assertEqual(json.loads(final.read_bytes())["metadata"]["Title"], title)
            self.assertEqual(template.read_bytes(), raw)
