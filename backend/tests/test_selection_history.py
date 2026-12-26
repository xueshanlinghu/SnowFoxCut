"""Retake review must use retained audio and the current selection, never stale edits."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut import join, paragraph, restarts, selection, selection_history, settings
from snowfoxcut.library import save
from snowfoxcut.media import HZ
from snowfoxcut.review import redact


def row(a, b, text):
    return {"start": a, "end": b, "text": text, "window": 0}


class RetainedContext(unittest.TestCase):
    def test_prior_quotes_require_retained_speech_and_are_redacted(self):
        rows = [
            row(0, 1, "前文说明文件导出，password=placeholder"),
            row(1, 2, "已经删除文件导出的示范"),
            row(3, 4, "我们开始总结。"),
        ]
        cut = {"start": 330, "end": 660, "kind": "整段重录", "enabled": True}
        plan = {"fps": 30, "cuts": [{"start": 30, "end": 60, "enabled": True}, cut]}
        evidence = join.prior_evidence(plan, rows, cut, "文件导出", redact)
        self.assertIn("已遮盖", str(evidence))
        self.assertIn("开始总结", evidence["sectionCue"][2])
        self.assertNotIn("placeholder", str(evidence))
        self.assertNotIn("已经删除", str(evidence))
        plan["cuts"][0].update(start=0, end=120)
        self.assertEqual(join.prior_evidence(plan, rows, cut, "文件导出", redact), {})
        plan["cuts"][0]["enabled"] = False
        self.assertIn(
            "文件导出", str(join.prior_evidence(plan, rows, cut, "文件导出", redact))
        )

    def test_third_take_gets_earlier_evidence_but_short_joins_do_not(self):
        rows = [row(0, 1, "请保存打印设置"), row(6, 7, "做个回顾")]
        cut = {
            "start": 360,
            "end": 690,
            "kind": paragraph.KIND,
            "enabled": True,
            "thirdTake": True,
            "text": "接下来这一步",
        }
        plan = {"fps": 30, "frames": 900, "cuts": [cut]}

        def evidence():
            return join.evidence(
                Path("."),
                plan,
                rows,
                np.full(3000, -22),
                [0],
                redact,
                10,
                full_review=True,
            )[0]

        with (
            patch.object(join, "pcm", return_value=np.ones(HZ * 30)),
            patch.object(
                join, "transcribe_clip", return_value="请保存打印设置再进行预览"
            ),
        ):
            self.assertIn("earlierRetained", evidence())
            cut.update(kind="重录", end=440)
            self.assertNotIn("earlierRetained", evidence())
            cut.update(kind="停顿")
            self.assertNotIn("earlierRetained", evidence())

    def test_merged_cut_stats_match_verified_endpoint(self):
        groups = [{"gap": [10, 12]}, {"gap": [24, 28]}]
        cut = {"start": 420, "end": 820, "kind": paragraph.KIND, "enabled": True}
        plan = {"fps": 30, "cuts": [cut]}
        self.assertEqual(paragraph.stats(groups, plan), {"checked": 2, "applied": 1})
        for patch_data in (
            {"locked": True},
            {"enabled": False},
            {"kind": "停顿"},
            {"end": 650},
        ):
            self.assertEqual(
                paragraph.stats(groups, {**plan, "cuts": [{**cut, **patch_data}]})[
                    "applied"
                ],
                0,
            )


class PriorTrial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        run = "20260101-130000-000001"
        self.root = self.folder / "reviews" / run
        self.enterContext(
            settings.using(
                {"active": "screen", "custom": {}, "transcriber": "qwen-large"}
            )
        )
        self.plan = {
            "version": "source-a",
            "frames": 990,
            "fps": 30,
            "revision": 2,
            "reviewRun": run,
            "cuts": [
                {
                    "start": 150,
                    "end": 480,
                    "kind": "停顿",
                    "enabled": False,
                    "review": False,
                },
                {
                    "start": 480,
                    "end": 585,
                    "kind": "停顿",
                    "enabled": True,
                    "review": False,
                },
            ],
        }
        self.plan["cuts"][0]["start"] = 147
        self.trial = {
            **self.plan,
            "cuts": [
                {
                    "kind": paragraph.KIND,
                    "start": 147,
                    "end": 585,
                    "enabled": True,
                    "restartGap": 4,
                    "text": "历史文字不应发送",
                }
            ],
        }
        self.check = {
            "start": 147,
            "end": 585,
            "enabled": False,
            "verdict": "loss",
            "reason": "旧的否决理由",
        }
        self.wave = np.full(3300, -20)
        self.wave[453:500] = -75
        self.wave[1590:2000] = -75
        self.packet = {
            "fps": 30,
            "types": ["重录", "重复表达", "残留半句"],
            "segments": [
                {
                    "bounds": [60, 480],
                    "context": [0, 16],
                    "rows": [
                        [1, 4.53, "接着说下一项。"],
                        [5, 11, "打开窗口选择需要打印的页面"],
                        [11, 15.9, "然后我们再看一下"],
                    ],
                },
                {
                    "bounds": [585, 870],
                    "context": [19.5, 33],
                    "rows": [
                        [20, 27, "打开窗口，选择待打印的页面，然后我们一同看一下结果。"]
                    ],
                },
            ],
            "joins": [{"seam": [480, 585], "originalQuietMs": 3500}],
        }
        for segment in self.packet["segments"]:
            segment.update(pulses=[], actions=[], quiet=[])
        save(self.root / "trial.json", self.trial)
        save(self.root / "accepted.json", self.plan)
        save(self.root / "join-validated.json", [self.check])
        save(self.folder / "wave.json", self.wave.tolist())
        save(self.folder / "asr.json", [row(0, 1, "上一步选择需要打印的页面")])
        self.req = {"scope": "focus", "groups": ["speech"], "start": 60, "end": 765}

    def recover(self):
        return selection_history.candidates(
            self.folder, self.plan, self.packet, self.wave
        )

    def test_recovers_only_remaining_frames_and_uses_current_transcript(self):
        (c,) = self.recover()
        self.assertEqual((c["start"], c["end"], c["resume"]), (147, 480, 585))
        self.assertNotIn("历史文字", str(c))
        self.assertNotIn("否决理由", str(c))
        self.assertIn("打印", c["first"])

    def test_repeated_lead_is_not_lost_to_a_shorter_historical_cut(self):
        (previous,) = self.recover()
        near = {**previous, "start": 148, "history": False}
        self.assertEqual(
            selection_history.combine([near], [previous], self.wave, 30), [previous]
        )
        late = {**previous, "start": 191}
        self.assertEqual(
            selection_history.combine([near], [late], self.wave, 30), [near]
        )
        self.assertEqual(
            selection_history.combine([], [previous], self.wave, 30), [previous]
        )
        self.wave[489] = -24
        self.assertFalse(self.recover())

    def test_end_on_seam_uses_only_available_next_context(self):
        self.packet["segments"].pop()
        self.assertFalse(self.recover())
        self.packet["joins"][0]["right"] = "重新讲一下这项设置"
        self.assertEqual(self.recover()[0]["again"], "重新讲一下这项设置")

    def test_reject_partial_locked_foreign_or_already_applied(self):
        original = copy.deepcopy(self.plan)
        for change in [
            {"version": "different"},
            {"reviewRun": "../wrong"},
            {"fps": 24},
            {"frames": 1000},
            {"parts": [{"at": 240}]},
            {"parts": [{"path": "film.mp4", "at": 0, "frames": 990}]},
            {"cuts": [dict(self.trial["cuts"][0])]},
        ]:
            self.plan = {**original, **change}
            self.assertFalse(self.recover(), change)
        self.plan = original
        self.packet["segments"][0]["bounds"][0] = 151
        self.assertFalse(self.recover())
        self.packet["segments"][0]["bounds"][0] = 60
        self.plan["cuts"][0]["locked"] = True
        self.assertFalse(self.recover())
        self.plan["cuts"][0]["locked"] = False
        self.wave[1710] = -20
        self.assertFalse(self.recover())

    def test_natural_repeat_and_unusable_archives_are_not_history(self):
        for check in [
            {**self.check, "verdict": "natural"},
            {**self.check, "enabled": True},
            {**self.check, "end": 428},
        ]:
            save(self.root / "join-validated.json", [check])
            self.assertFalse(self.recover())
        save(self.root / "join-validated.json", [self.check])
        (self.root / "trial.json").write_text("{")
        self.assertFalse(self.recover())
        (self.root / "trial.json").unlink()
        self.assertFalse(self.recover())

    def test_requested_lookback_does_not_change_full_or_general_review(self):
        rows = [row(*r) for s in self.packet["segments"] for r in s["rows"]]
        gaps = [(4.53, 5.0), (15.9, 20)]
        self.assertIsNone(restarts.phrase(rows, gaps, 15.9, 20, 30))
        self.assertIsNotNone(restarts.phrase(rows, gaps, 15.9, 20, 30, lookback=20))
        self.assertIsNone(restarts.phrase(rows, gaps, 25.1, 30, 30, lookback=20))
        for scope, groups, seconds in [
            ("all", [], 10),
            ("focus", ["noise"], 10),
            ("focus", ["speech"], 20),
        ]:
            with (
                patch.object(
                    selection, "evidence", return_value=copy.deepcopy(self.packet)
                ),
                patch.object(selection.speech, "retakes", return_value=[]) as find,
            ):
                selection.analyze(
                    self.folder,
                    {**self.plan, "reviewRun": None},
                    {**self.req, "scope": scope, "groups": groups},
                    lambda *_: {"summary": "无", "cuts": []},
                )
            self.assertEqual(find.call_args.kwargs["lookback"], seconds)

    def test_history_replaces_approximation_but_needs_new_verdict(self):
        def agent(packet, _):
            (c,) = packet["retakes"]
            self.assertTrue(c["history"])
            self.assertEqual(c["start"], 147)
            return {
                "cuts": [
                    {
                        "kind": "残留半句",
                        "start": 435,
                        "end": 480,
                        "confirmed": False,
                        "reason": "尚待确认",
                        "before": "前",
                        "after": "后",
                    }
                ],
                "summary": "尚待确认",
            }

        for confirmed in (True, False):

            def decide(folder, trial, *args, approved=confirmed, **kwargs):
                target = next(c for c in trial["cuts"] if c.get("selectionRetake"))
                self.assertIn("earlierRetained", target["selectionPrior"])
                return [
                    {
                        "start": target["start"],
                        "end": target["end"],
                        "enabled": approved,
                        "verdict": "redundant" if approved else "loss",
                        "reason": "新结论",
                    }
                ]

            with (
                patch.object(
                    selection, "evidence", return_value=copy.deepcopy(self.packet)
                ),
                patch.object(join, "verify", side_effect=decide),
            ):
                response = selection.analyze(self.folder, self.plan, self.req, agent)
            self.assertEqual(bool(response["edits"]), confirmed)
            (item,) = response["edits"] or response["suggestions"]
            self.assertEqual(
                (item["start"], item["end"], item["note"]), (147, 480, "新结论")
            )
            receipt = json.loads(
                (
                    self.folder / "selections" / item["selectionRun"] / "result.json"
                ).read_bytes()
            )
            self.assertEqual(receipt["historicalRanges"], [[147, 480]])
            self.assertEqual(receipt["localRetakeRanges"], [[148, 480]])
            self.assertEqual(receipt["retakeRanges"], [[147, 480]])
