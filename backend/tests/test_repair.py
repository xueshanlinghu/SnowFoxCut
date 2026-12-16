"""Regression coverage for the single, bounded retry after a lost sentence."""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut import repair, review
from snowfoxcut.library import save
from snowfoxcut.media import HZ
from snowfoxcut.tasks import Cancelled


class RepairTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "voice.wav").touch()
        (self.folder / "recording.json").touch()
        self.wave = np.full(2200, -20)
        self.wave[500:540] = -65
        self.wave[900:940] = -65
        self.wave[1200:1650] = -65
        self.rows = [
            {"start": a, "end": b, "text": text, "window": 0}
            for a, b, text in [
                (0, 5, "先准备好照片"),
                (5.2, 9.12, "先确认是否得到授权"),
                (9.12, 10.1, "接下来"),
                (10.1, 12, "我们建立一个"),
                (16.5, 20, "接下来我们建立一个相册"),
            ]
        ]
        self.cut = {
            "start": 158,
            "end": 489,
            "kind": "整段重录",
            "enabled": False,
            "text": "接下来我们建立一个",
            "after": "接下来我们建立一个相册",
            "review": False,
            "agent": "keep",
            "note": "有独有信息",
        }
        self.plan = {"cuts": [self.cut], "frames": 660, "fps": 30, "clicks": [7, 11]}
        self.check = {
            "start": 158,
            "end": 489,
            "id": 1,
            "enabled": False,
            "reason": "遗漏了确认授权",
            "verdict": "loss",
        }
        self.backups = {(158, 489): []}

    def test_only_move_start_to_verified_breath(self):
        revised = repair.narrower(self.plan, self.cut, self.rows, self.wave)
        self.assertLess(270, revised["start"])
        self.assertLess(revised["start"], 282)
        self.assertEqual(revised["end"], 489)
        self.assertEqual(revised["clicks"], 1)
        self.assertEqual(revised["priorEnding"], "先确认是否得到授权")
        self.assertEqual(self.cut["start"], 158)
        self.assertFalse(self.cut["enabled"])

    def test_ignore_cross_window_quotes_missing_breath_and_recording_seams(self):
        self.rows[3]["window"] = 1
        self.assertIsNone(repair.narrower(self.plan, self.cut, self.rows, self.wave))
        self.rows[3]["window"] = 0
        self.plan["parts"] = [{"at": 280}]
        self.assertIsNone(repair.narrower(self.plan, self.cut, self.rows, self.wave))
        self.plan["parts"] = []
        self.wave[900:940] = -20
        self.assertIsNone(repair.narrower(self.plan, self.cut, self.rows, self.wave))

    def run_retry(self, call):
        with (
            patch("snowfoxcut.join.pcm", return_value=np.ones(22 * HZ)),
            patch("snowfoxcut.join.transcribe_clip", return_value="确认授权再建相册"),
        ):
            repair.retry(
                self.folder,
                self.plan,
                self.rows,
                self.wave,
                self.folder,
                call,
                review.redact,
                lambda _: None,
                [self.check],
                self.backups,
            )

    def test_not_for_locked_short_or_unconfirmed_cuts(self):
        old = self.cut.copy()
        for change in (
            {"locked": True},
            {"editId": "manual"},
            {"kind": "重录"},
            {"takeSeries": {}},
        ):
            self.cut.update(change)
            self.run_retry(lambda *_: self.fail("unexpected retry"))
            self.cut.clear()
            self.cut.update(old)
        for verdict in ("natural", "unsure", "redundant"):
            self.check["verdict"] = verdict
            self.run_retry(lambda *_: self.fail("unexpected retry"))

    def test_retry_veto_or_malformed_response_never_authorizes_a_cut(self):
        before = copy.deepcopy(self.plan)
        for decision in ("unsure", "natural", "loss", None):
            calls = []

            def agent(data, _, decision=decision, calls=calls):
                calls.append(data["stage"])
                return {
                    "decisions": [{"id": 1, "verdict": decision, "reason": "证据不足"}]
                }

            self.run_retry(agent)
            self.assertEqual(calls, ["repair"])
            self.assertEqual(self.plan, before)
            self.assertFalse(self.check["enabled"])

        def cancel(*args):
            raise Cancelled()

        with self.assertRaises(Cancelled):
            self.run_retry(cancel)

    def test_end_to_end_only_retry_loss_and_restore_pause_on_veto(self):
        save(self.folder / "wave.json", self.wave.tolist())
        save(self.folder / "asr.json", self.rows)
        pause = {
            "start": 371,
            "end": 485,
            "kind": "停顿",
            "enabled": True,
            "review": False,
        }
        plan = {**self.plan, "cuts": [pause]}
        for verdict in ("redundant", "loss"):
            stages = []

            def agent(data, _, verdict=verdict, stages=stages):
                stage = data["stage"]
                stages.append(stage)
                if stage == "paragraph":
                    return {
                        "decisions": [
                            {
                                "id": 1,
                                "startId": 1,
                                "action": "retake",
                                "coverage": "full",
                                "unique": "",
                                "before": self.cut["text"],
                                "after": self.cut["after"],
                                "reason": "起句重复",
                            }
                        ]
                    }
                if stage in ("scan", "audit"):
                    (c,) = data["candidates"]
                    return {
                        "summary": "复核",
                        "additions": [],
                        "decisions": [
                            {
                                "id": c["id"],
                                "kind": c["kind"],
                                "action": "cut",
                                "start": c["start"],
                                "end": c["end"],
                                "before": c["text"],
                                "after": c["after"],
                                "reason": "重讲",
                            }
                        ],
                    }
                (item,) = data["items"]
                if stage == "repair":
                    self.assertEqual(item["previousLoss"], "遗漏了确认授权")
                    self.assertIn("retainedLeft", item)
                    self.assertIn("retainedRight", item)
                return {
                    "decisions": [
                        {
                            "id": 1,
                            "verdict": "loss" if stage == "join" else verdict,
                            "reason": "遗漏了确认授权"
                            if stage == "join"
                            else "复核完成",
                        }
                    ]
                }

            with (
                patch("snowfoxcut.join.pcm", return_value=np.ones(22 * HZ)),
                patch(
                    "snowfoxcut.join.transcribe_clip", return_value="确认授权再建相册"
                ),
            ):
                result, report = review.review(self.folder, plan, lambda _: None, agent)
            self.assertEqual(stages, ["paragraph", "scan", "audit", "join", "repair"])
            (c,) = result["cuts"]
            (check,) = report["joins"]
            self.assertTrue(c["enabled"] and c["listen"])
            if verdict == "redundant":
                self.assertEqual(c["kind"], "整段重录")
                self.assertEqual(c["start"], check["start"])
                self.assertGreater(check["start"], check["previousStart"])
                self.assertTrue(check["enabled"])
                self.assertEqual(report["paragraphs"]["applied"], 1)
            else:
                self.assertEqual(c["kind"], "停顿")
                self.assertEqual(check["pauseOnly"], [[371, 485]])
                self.assertEqual(report["paragraphs"]["applied"], 0)
            self.assertTrue(
                (
                    self.folder / "reviews" / report["run"] / "join-initial.json"
                ).is_file()
            )
