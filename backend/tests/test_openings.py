import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut import openings, pauses, restarts, review, selection, settings
from snowfoxcut.library import save


def row(a, b, text):
    return {"start": a, "end": b, "text": text, "window": 0}


def cut(start, end, kind="停顿", **values):
    return {
        "kind": kind,
        "start": start,
        "end": end,
        "enabled": True,
        "review": False,
        **values,
    }


class OpeningTests(unittest.TestCase):
    def setUp(self):
        self.plan = {"fps": 30, "frames": 300, "cuts": [cut(94, 146)]}
        self.wave = np.full(1000, -20)
        self.wave[200:240] = -65
        self.wave[280:510] = -65
        self.rows = [
            row(0, 2.1, "已经完成了"),
            row(2.1, 2.8, "那"),
            row(2.8, 7, "接下来看看结果"),
        ]

    def propose(self):
        self.backups = {}
        return openings.nominate(self.plan, self.rows, self.wave, self.backups)

    def test_new_topic_without_repeated_prefix_and_veto(self):
        trial = self.propose()
        (c,) = trial["cuts"]
        self.assertFalse(c["enabled"])
        self.assertEqual(c["opening"]["mode"], "isolated")
        self.assertEqual(c["priorEnding"], "已经完成了")
        self.assertLess(c["start"], 72)
        self.assertEqual(c["end"], 146)
        for action in ("keep", "cut"):
            data = {
                "summary": "复核",
                "additions": [],
                "decisions": [
                    {
                        "id": 1,
                        "start": round(c["start"] / 30, 3),
                        "end": round(c["end"] / 30, 3),
                        "kind": "重录",
                        "before": "那",
                        "after": "接下来看看结果",
                        "reason": "复核",
                        "action": action,
                    }
                ],
            }
            trial, _ = review.merge(trial, data, self.wave)
        trial = review.trial_cut(trial, [], self.wave)
        (restored,) = restarts.finish(trial, self.backups, self.wave)["cuts"]
        self.assertTrue(restored["enabled"])
        self.assertEqual(restored["start"], 94)

    def test_no_promotion_of_echo_questions_numbers_or_locked_decisions(self):
        for prev, word in [
            ("能走多远", "多远"),
            ("完成了", "是吗？"),
            ("继续", "第2步"),
            ("完成了", "不要"),
        ]:
            self.rows[0]["text"] = prev
            self.rows[1]["text"] = word
            self.rows[2]["text"] = word + "接着说"
            self.assertEqual(self.propose(), self.plan)
        self.rows[1]["text"] = "所以"
        self.plan["cuts"][0]["locked"] = True
        self.assertEqual(self.propose(), self.plan)
        self.plan["cuts"][0]["locked"] = False
        self.plan["parts"] = [{"at": 75}]
        self.assertEqual(self.propose(), self.plan)

    def test_screen_evidence_does_not_authorize_a_cut(self):
        self.plan["parts"] = [{"at": 0, "frames": 300}]
        self.rows[1]["text"] = "下一"
        with patch.object(openings, "screen_change", return_value=3.5):
            (c,) = self.propose()["cuts"]
        self.assertFalse(c["enabled"])
        self.assertEqual(c["opening"]["screenChange"], 3.5)
        self.wave[200:240] = -20
        self.assertEqual(self.propose(), self.plan)

    def test_pair_of_pauses_requires_isolated_filler(self):
        self.wave[100:380] = -68
        self.wave[410:710] = -68
        self.wave[380:410] = -22
        self.plan["cuts"] = [cut(40, 108), cut(128, 210)]
        for text in ("是", "", "开始"):
            self.assertEqual(
                openings.bridge(self.plan, self.wave, {}, lambda a, b, text=text: text),
                self.plan,
            )
        backups = {}
        trial = openings.bridge(self.plan, self.wave, backups, lambda a, b: "嗯")
        self.assertEqual(trial["cuts"][0]["opening"]["mode"], "filler")
        self.assertEqual(len(restarts.finish(trial, backups, self.wave)["cuts"]), 2)

    def test_two_pass_overlap_requires_identical_boundaries_and_no_locks(self):
        first = {
            "id": 1,
            "start": 2.2,
            "end": 5,
            "action": "replace",
            "kind": "重录",
            "before": "我们开始我们重来",
            "after": "重新开始",
            "reason": "两遍未完成",
        }
        for locked, end, count in [(False, 5, 1), (True, 5, 3), (False, 4.9, 3)]:
            flags = [first, {**first, "end": end}]
            tail = cut(117, 150, locked=locked)
            plan = {
                **self.plan,
                "cuts": [
                    cut(
                        66,
                        85,
                        "疑似重录",
                        text="我们开始",
                        agent="replace",
                        blocked=True,
                    ),
                    cut(
                        86,
                        111,
                        "重录",
                        agent="review",
                        added=True,
                        text="我们重来",
                        after="重新开始",
                    ),
                    tail,
                ],
            }
            review.reconcile_series(plan, flags, [first], [tail], self.wave)
            self.assertEqual(len(plan["cuts"]), count)
            if count == 1:
                self.assertFalse(flags)
                self.assertEqual(plan["cuts"][0]["end"], 150)


class PauseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.wave = np.full(1000, -20)
        self.wave[300:476] = -65
        save(self.folder / "wave.json", self.wave.tolist())
        save(self.folder / "asr.json", [row(0, 3.1, "说完了。"), row(4.4, 6, "继续")])
        self.plan = {"fps": 30, "frames": 300, "cuts": [cut(12, 24, locked=True)]}
        self.data = {"types": ["长停顿"], "start": 60, "end": 165}

    def test_uses_waveform_in_source_time_without_agent_or_asr(self):
        save(self.folder / "asr.json", [])
        result = selection.analyze(self.folder, self.plan, self.data, call=None)
        (e,) = result["edits"]
        self.assertTrue(90 < e["start"] < e["end"] < 143)
        self.assertFalse(result["protected"])
        self.assertEqual(result["pauseThreshold"], 0.82)
        (e,) = selection.analyze(
            self.folder, self.plan, {**self.data, "start": 98, "end": 109}, call=None
        )["edits"]
        self.assertEqual([e["start"], e["end"]], [110, 121])

    def test_skip_lock_and_repeated_edits(self):
        for enabled in (False, True):
            self.plan["cuts"] = [cut(104, 125, enabled=enabled, locked=True)]
            result = selection.analyze(self.folder, self.plan, self.data, call=None)
            self.assertEqual(result["edits"], [])
            self.assertEqual(result["protected"], not enabled)

    def test_mixed_review_still_cuts_silence_and_honors_preset(self):
        def agent(data, folder):
            self.assertEqual(data["types"], ["重录"])
            return {"summary": "保留", "cuts": []}

        with patch.object(selection, "pcm", return_value=np.zeros(16000)):
            result = selection.analyze(
                self.folder,
                self.plan,
                {**self.data, "types": ["长停顿", "重录"]},
                agent,
            )
        self.assertEqual([c["kind"] for c in result["edits"]], ["长停顿"])
        profile = {**settings.BASE, "pause": 2}
        with settings.using({"active": "slow", "custom": {"slow": profile}}):
            self.assertFalse(
                selection.analyze(self.folder, self.plan, self.data, call=None)["edits"]
            )

    def test_speech_veto_can_only_trim_verified_quiet_inside_candidate(self):
        original = cut(66, 155, "疑似重录", enabled=False)
        self.plan["cuts"] = [original]
        (out,) = pauses.after_review(self.plan, self.wave, [])["cuts"]
        self.assertTrue(out["enabled"] and out["listen"])
        self.assertEqual(out["kind"], "停顿")
        self.assertTrue(90 < out["start"] < out["end"] < 143)
        original["locked"] = True
        self.assertEqual(pauses.after_review(self.plan, self.wave, []), self.plan)
        self.assertEqual(original["kind"], "疑似重录")
