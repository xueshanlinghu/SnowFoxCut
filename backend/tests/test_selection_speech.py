"""Independent speech evidence around an existing edit, with no external model."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut import selection
from snowfoxcut import selection_speech as speech
from snowfoxcut.library import save
from snowfoxcut.media import HZ, envelope


class SeamReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        (self.folder / "source.mp4").touch()
        self.plan = {
            "fps": 30,
            "frames": 420,
            "cuts": [{"start": 180, "end": 240, "enabled": True, "kind": "停顿"}],
        }
        self.audio = np.full(14 * HZ, 0.15)
        self.audio[4 * HZ : round(4.4 * HZ)] = 0
        self.audio[5 * HZ : round(8.2 * HZ)] = 0
        save(self.folder / "wave.json", envelope(self.audio).tolist())
        save(
            self.folder / "asr.json",
            [{"start": 4.2, "end": 8.9, "window": 0, "text": "跨剪口转写"}],
        )

        def pcm(path, stream, start=0, length=None):
            return self.audio[
                round(start * HZ) : round((start + length) * HZ) if length else None
            ]

        for name in ("selection", "selection_speech", "join"):
            self.enterContext(patch("snowfoxcut." + name + ".pcm", side_effect=pcm))
        self.decode = self.enterContext(
            patch(
                "snowfoxcut.selection.transcribe",
                return_value=[
                    {"start": 0.1, "end": 1.2, "text": "局部原话", "window": 0}
                ],
            )
        )
        self.enterContext(
            patch(
                "snowfoxcut.join.transcribe_clip", return_value="前句结束，开始下一句"
            )
        )
        self.request = {"start": 105, "end": 247, "types": ["重录", "重复表达"]}

    def run_agent(self, confirm=True, verdict="redundant"):
        def agent(packet, _):
            if packet["stage"] == "join":
                self.assertEqual(
                    packet["items"][0]["selectionSeam"]["seam"], [180, 240]
                )
                return {"decisions": [{"id": 1, "verdict": verdict, "reason": "核对"}]}
            self.packet = packet
            c = packet["joins"][0].get("candidate")
            if not c or confirm is None:
                return {"cuts": [], "summary": "无"}
            return {
                "summary": "核对",
                "cuts": [
                    {
                        "start": c["start"],
                        "end": c["end"],
                        "kind": "重录",
                        "reason": "重起",
                        "before": "句尾",
                        "after": "完整一遍",
                        "confirmed": confirm,
                    }
                ],
            }

        return selection.analyze(self.folder, self.plan, self.request, agent)

    def test_both_selection_sizes_preserve_right_edge_and_previous_decision(self):
        for a, b in [(105, 247), (0, 300), (110, 180)]:
            self.request.update(start=a, end=b)
            (cut,) = self.run_agent()["edits"]
            self.assertEqual((cut["start"], cut["end"]), (126, 180))
            self.assertEqual(cut["kind"], speech.FRAGMENT)
            bridge = self.packet["joins"][0]
            self.assertEqual(bridge["crossingRows"], ["跨剪口转写"])
            self.assertEqual(bridge["originalQuietMs"], 2000)
            self.assertEqual(self.plan["cuts"][0]["start"], 180)
        self.assertTrue(self.decode.called)

    def test_unconfirmed_only_offers_preview_and_veto_stays_kept(self):
        for confirmed in (False, None):
            r = self.run_agent(confirmed)
            self.assertEqual(r["edits"], [])
            self.assertEqual(r["suggestion"]["start"], 126)
        for verdict in ("loss", "natural"):
            r = self.run_agent(True, verdict)
            self.assertEqual(r["edits"], [])
            self.assertNotIn("suggestion", r)

    def test_bounded_by_selection_lock_and_source_seam(self):
        self.request.update(start=134)
        self.assertNotIn("suggestion", self.run_agent())
        self.request.update(start=105)
        self.plan["parts"] = [{"at": 135}]
        self.assertNotIn("candidate", self.run_agent())
        self.assertNotIn("candidate", self.packet["joins"][0])
        self.plan["parts"] = []
        self.plan["cuts"].insert(
            0, {"start": 143, "end": 169, "enabled": False, "locked": True}
        )
        self.assertFalse(self.run_agent()["edits"])
        self.assertNotIn("candidate", self.packet["joins"][0])

    def test_deleted_speech_is_not_restored_as_context(self):
        self.audio[7 * HZ : 8 * HZ] = 0.21
        self.run_agent()
        bridge = self.packet["joins"][0]
        self.assertNotIn("beforeCompression", bridge)
        self.assertNotIn("crossingRows", bridge)

    def test_continuous_speech_and_low_level_noise_not_nominated(self):
        self.assertIsNone(speech.tail(np.ones(5 * HZ), 0, 150, 30))
        self.audio[round(4.4 * HZ) : 5 * HZ] = 0.001
        self.assertIsNone(speech.tail(self.audio[: 6 * HZ], 0, 180, 30))
