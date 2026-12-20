"""Spoken directions, repeated starts and conservative checks of the retained audio."""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut import join, review
from snowfoxcut import retake_cues as cues


class RetakeCueTests(unittest.TestCase):
    def setUp(self):
        self.plan = {"fps": 30, "frames": 900, "cuts": []}
        self.wave = np.full(3000, -18)
        for a, b in [(2, 4), (7, 9), (10, 12), (14, 16), (17, 19)]:
            self.wave[a * 100 : b * 100] = -72
        self.phrases = {
            4: "我们来看看这张照片的颜色",
            9: "重新录这一小段",
            12: "我们来看看这张",
            16: "重新录",
            19: "我们来看看这张照片的构图和光线",
        }
        self.rows = [{"window": 0, "start": 7, "end": 10, "text": self.phrases[9]}]

    def nominate(self):
        return cues.nominate(
            self.plan, self.rows, self.wave, lambda l, r: self.phrases[round(l + 0.32)]
        )

    def test_detect_direction_only_as_isolated_utterance(self):
        for text in [
            "重新录这一小段。",
            "這一段重新錄",
            "重新讲一下",
            "再来一遍",
            "这段不要了",
        ]:
            self.assertTrue(cues.direction(text), text)
        for text in [
            "你可以说重新录这一小段",
            "我想要重新录制功能",
            "请再来查一下",
            "不要了",
            "我们重新录入数据",
        ]:
            self.assertFalse(cues.direction(text), text)

    def test_interrupted_attempts_grouped_even_if_one_cue_missing_from_full_asr(self):
        self.plan["cuts"] = [
            {"start": 223, "end": 266, "kind": "停顿", "enabled": True, "review": False}
        ]
        original = copy.deepcopy(self.plan)
        (c,) = self.nominate()["cuts"]
        self.assertFalse(c["enabled"])
        self.assertTrue(60 < c["start"] < 120 and 510 < c["end"] < 570)
        self.assertEqual(
            [r["direction"] for r in c["recordingCue"]], [False, True, False, True]
        )
        self.assertEqual(c["after"], self.phrases[19])
        self.assertEqual(self.plan, original)
        evidence = cues.evidence(c, lambda value: "redacted")
        self.assertEqual(evidence["finalOpening"], "redacted")
        self.assertTrue(all(x["text"] == "redacted" for x in evidence["attempts"]))

    def test_independent_direction_cannot_authorize_removing_unrelated_speech(self):
        self.phrases[12] = "另外还有一个条件"
        (c,) = self.nominate()["cuts"]
        self.assertTrue(210 < c["start"] < 270 and 300 < c["end"] < 360)
        self.assertEqual(c["text"], self.phrases[9])
        self.assertFalse(c["enabled"])

    def test_repeated_openings_without_a_cue_require_three_separate_takes(self):
        self.phrases[9] = "我们来看看这张"
        self.phrases[12] = "我们来看看这张照片的构图"
        self.phrases[16] = "另一个话题"
        self.rows = [
            {"start": i, "end": i + 0.7, "text": self.phrases[i], "window": 0}
            for i in (4, 9, 12)
        ]
        (c,) = self.nominate()["cuts"]
        self.assertEqual(len(c["recordingCue"]), 2)
        self.phrases[12] = "这是另一个例子"
        self.assertFalse(self.nominate()["cuts"])

    def test_locked_edits_and_source_seams_are_untouched(self):
        for enabled in (True, False):
            self.plan["cuts"] = [
                {
                    "start": 400,
                    "end": 420,
                    "enabled": enabled,
                    "locked": True,
                    "kind": "重录",
                }
            ]
            self.assertEqual(self.nominate(), self.plan)
        self.plan["cuts"] = []
        self.plan["parts"] = [{"at": 400}]
        self.assertEqual(self.nominate(), self.plan)

    def test_no_speech_deletion_after_a_keep_vote(self):
        plan = self.nominate()
        c = plan["cuts"][0]
        for action in ("keep", "cut"):
            data = {
                "summary": "核对",
                "additions": [],
                "decisions": [
                    {
                        "id": 1,
                        "start": c["start"] / 30,
                        "end": c["end"] / 30,
                        "action": action,
                        "kind": "重录",
                        "reason": "确认",
                        "before": "",
                        "after": "",
                    }
                ],
            }
            plan, _ = review.merge(plan, data, self.wave)
        trial = review.trial_cut(plan, [], self.wave)
        self.assertFalse(trial["cuts"][0]["enabled"])

    def test_check_actual_retained_frames_even_when_asr_spans_a_pause(self):
        trial = self.nominate()
        c = trial["cuts"][0]
        groups = [c["recordingCue"]]
        self.assertTrue(cues.remaining(trial, self.rows, self.wave, groups))
        c["enabled"] = True
        self.assertFalse(cues.remaining(trial, self.rows, self.wave, groups))
        c.update(start=268, end=310)
        self.assertFalse(cues.remaining(trial, self.rows, self.wave, []))
        c.update(end=280)
        self.assertTrue(cues.remaining(trial, self.rows, self.wave, []))

    def test_residual_veto_overrides_model_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "source.mp4").touch()
            for edited in [
                "重新录这一小段 然后我们继续",
                "我们来看看这张 我们来看看这张照片的构图",
            ]:
                plan = self.nominate()
                c = plan["cuts"][0]
                c["enabled"] = True
                item = {
                    "id": 1,
                    "original": "我们来看看这张照片",
                    "edited": edited,
                    "attempts": c["recordingCue"],
                    "finalOpening": c["after"],
                    "retainedLeft": "好",
                    "retainedRight": c["after"],
                }
                with patch("snowfoxcut.join.evidence", return_value=[item]):
                    checks = join.verify(
                        folder,
                        plan,
                        self.rows,
                        self.wave,
                        folder,
                        lambda *_: {
                            "decisions": [
                                {"id": 1, "reason": "通过", "verdict": "redundant"}
                            ]
                        },
                        str,
                        lambda _: None,
                    )
                self.assertFalse(checks[0]["enabled"])
                self.assertFalse(c["enabled"])
