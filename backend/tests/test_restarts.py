import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut import restarts
from snowfoxcut.library import save
from snowfoxcut.review import review


class RestartTests(unittest.TestCase):
    def setUp(self):
        self.wave = np.full(1500, -22)
        self.wave[200:300] = -70
        self.wave[400:625] = -70
        self.plan = {
            "frames": 450,
            "fps": 30,
            "cuts": [
                {
                    "kind": "停顿",
                    "start": 70,
                    "end": 84,
                    "enabled": False,
                    "review": True,
                },
                {
                    "kind": "停顿",
                    "start": 130,
                    "end": 181,
                    "enabled": False,
                    "review": True,
                },
            ],
        }
        self.rows = [
            {"window": 0, "start": 2, "end": 4, "text": "好那先把"},
            {"window": 0, "start": 4, "end": 9, "text": "好那下面我们来演示这个功能"},
        ]

    def test_short_pause_and_no_repeated_opening_stay_separate(self):
        self.wave[520:625] = -22
        self.plan["cuts"][1]["end"] = 150
        self.assertFalse(restarts.group(self.plan, self.rows, self.wave)[1])
        self.wave[520:625] = -70
        self.rows[1]["text"] = "接下来讨论另外的问题"
        self.assertFalse(restarts.group(self.plan, self.rows, self.wave)[1])

    def test_an_existing_edit_and_an_active_speech_seam_are_protected(self):
        self.plan["cuts"][0]["editId"] = "manual"
        self.assertFalse(restarts.group(self.plan, self.rows, self.wave)[1])
        del self.plan["cuts"][0]["editId"]
        self.plan["parts"] = [{"at": 0}, {"at": 105}]
        self.assertFalse(restarts.group(self.plan, self.rows, self.wave)[1])
        self.plan["parts"][1]["at"] = 155
        self.plan["cuts"][0].update(kind="疑似重录", start=10)
        out, backups = restarts.group(self.plan, self.rows, self.wave)
        self.assertEqual(list(backups), [(10, 181)])
        self.assertEqual(out["cuts"][0]["restartGap"], 2.25)
        self.assertFalse(out["cuts"][0]["enabled"])

    def test_duplicate_asr_and_missing_second_utterance(self):
        self.rows[1].update(window=1, start=2, end=4)
        self.assertFalse(restarts.group(self.plan, self.rows, self.wave)[1])

    def check(self, veto=None):
        before = copy.deepcopy(self.plan)
        stages = []

        def model(data, _):
            stages.append(data["stage"])
            if data["stage"] == "join":
                self.assertEqual(data["items"][0]["restartGap"], 2.25)
                return {
                    "decisions": [
                        {
                            "id": 1,
                            "verdict": "natural" if veto == "join" else "redundant",
                            "reason": "检查接缝",
                        }
                    ]
                }
            (candidate,) = data["candidates"]
            self.assertEqual(candidate["restartGap"], 2.25)
            return {
                "summary": "检查",
                "additions": [],
                "decisions": [
                    {
                        "id": 1,
                        "start": candidate["start"],
                        "end": candidate["end"],
                        "kind": "重录",
                        "before": "好那先把",
                        "after": "好那下面",
                        "reason": "句首重讲",
                        "action": "keep" if veto == data["stage"] else "cut",
                    }
                ],
            }

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("snowfoxcut.join.pcm", return_value=np.ones(15 * 16000)),
            patch("snowfoxcut.join.transcribe_clip", return_value="重新转写"),
        ):
            folder = Path(tmp)
            (folder / "source.mp4").touch()
            save(folder / "asr.json", self.rows)
            save(folder / "wave.json", self.wave.tolist())
            result, _ = review(folder, self.plan, lambda _: None, call=model)
        self.assertEqual(self.plan, before)
        self.assertEqual(
            stages, ["scan", "audit"] + ([] if veto in ("scan", "audit") else ["join"])
        )
        return result["cuts"]

    def test_proposal_applied_only_after_both_reviews_and_audio_check(self):
        (cut,) = self.check()
        self.assertEqual((cut["start"], cut["end"]), (70, 181))
        self.assertTrue(cut["enabled"] and cut["listen"])
        self.assertNotIn("restartGap", cut)

    def test_negative_vote_restores_only_proven_silence(self):
        for stage in ("scan", "audit", "join"):
            with self.subTest(stage=stage):
                self.assertEqual(
                    [(c["start"], c["end"]) for c in self.check(stage) if c["enabled"]],
                    [(70, 84), (130, 181)],
                )
        self.plan["cuts"][0].update(kind="重录", start=10)
        self.assertFalse(self.check("join")[0]["enabled"])
