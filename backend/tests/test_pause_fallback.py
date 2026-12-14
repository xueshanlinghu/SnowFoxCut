import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut.library import save
from snowfoxcut.review import pause_baseline, restore_pauses, review


class PauseFallbackTests(unittest.TestCase):
    def setUp(self):
        self.pause = {
            "kind": "停顿",
            "enabled": False,
            "review": True,
            "start": 91,
            "end": 114,
            "after": "多少",
            "text": "",
            "clicks": 0,
        }
        self.plan = {"frames": 300, "fps": 30, "cuts": [self.pause]}
        self.wave = np.full(1000, -20.0)
        self.wave[280:400] = -68
        self.wave[466:506] = -65

    def test_only_complete_safe_local_silence(self):
        self.assertEqual(pause_baseline(self.plan, self.wave), [self.pause])
        for changes in [
            {"editId": "manual"},
            {"review": False},
            {"added": True},
            {"kind": "重复"},
            {"start": 79},
            {"end": 122},
        ]:
            self.assertEqual(
                pause_baseline(
                    {**self.plan, "cuts": [{**self.pause, **changes}]}, self.wave
                ),
                [],
            )
        self.wave[303] = -22
        self.assertFalse(pause_baseline(self.plan, self.wave))

    def test_no_expansion_around_veto(self):
        for a, b in [(92, 140), (70, 113), (91, 114)]:
            c = {**self.pause, "kind": "重复", "start": a, "end": b, "review": False}
            trial = {**self.plan, "cuts": [c]}
            result = restore_pauses(trial, [self.pause], [dict(c, reason="保留")])
            self.assertEqual(result, trial)

    def check_run(self, verdict):
        def model(data, _):
            if data["stage"] == "join":
                return {
                    "decisions": [{"id": 1, "verdict": verdict, "reason": "核对语义"}]
                }
            c = data["candidates"][0]
            expand = data["stage"] == "audit"
            return {
                "summary": "核对",
                "decisions": [
                    {
                        "id": 1,
                        "start": c["start"],
                        "end": 4.8 if expand else c["end"],
                        "action": "replace" if expand else "cut",
                        "kind": "重复" if expand else "停顿",
                        "before": "多少",
                        "after": "再看",
                        "reason": "试剪",
                    }
                ],
                "additions": [],
            }

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("snowfoxcut.join.pcm", return_value=np.ones(160000)),
            patch("snowfoxcut.join.transcribe_clip", return_value="多少"),
        ):
            folder = Path(tmp)
            (folder / "source.mp4").touch()
            save(folder / "wave.json", self.wave.tolist())
            save(
                folder / "asr.json",
                [{"window": 0, "start": 0, "end": 5, "text": "有多少"}],
            )
            result, report = review(folder, self.plan, lambda _: None, model)
            return result["cuts"][0], report["joins"][0]

    def test_veto_restores_local_pause_without_changing_the_original(self):
        for verdict in ["natural", "loss", "unsure"]:
            c, check = self.check_run(verdict)
            self.assertEqual((c["start"], c["end"], c["kind"]), (91, 114, "停顿"))
            self.assertTrue(c["enabled"] and c["listen"])
            self.assertFalse(c["review"])
            self.assertEqual(check["pauseOnly"], [[91, 114]])
            self.assertFalse(check["enabled"])
            self.assertFalse(self.pause["enabled"])

    def test_valid_retake_stays_expanded(self):
        c, check = self.check_run("redundant")
        self.assertTrue(c["enabled"] and check["enabled"])
        self.assertEqual(c["kind"], "重复")
        self.assertGreater(c["end"], 114)
        self.assertNotIn("pauseOnly", check)
