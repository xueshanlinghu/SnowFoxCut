import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut import join
from snowfoxcut.library import save
from snowfoxcut.media import HZ
from snowfoxcut.review import redact, review
from snowfoxcut.selection import analyze


class JoinTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        (self.d / "source.mp4").touch()
        self.wave = np.full(1200, -72)
        self.cut = {
            "kind": "重复",
            "start": 120,
            "end": 180,
            "enabled": True,
            "review": False,
        }
        self.plan = {"fps": 30, "frames": 360, "cuts": [self.cut]}
        self.item = {
            "id": 1,
            "original": "这是配置文件啊配置文件接着看",
            "edited": "这是文件接着看",
            "removedSeconds": 2,
            "excerpt": ["这是配置文件", "配置文件"],
            "quietBeforeMs": 200,
            "quietAfterMs": 200,
        }
        self.answer = {"id": 1, "verdict": "redundant", "reason": "未发现问题"}
        save(
            self.d / "asr.json",
            [{"window": 0, "start": 0, "end": 7, "text": "配置文件"}],
        )
        save(self.d / "wave.json", self.wave.tolist())

    def check(self):
        with patch("snowfoxcut.join.evidence", return_value=[self.item]):
            return join.verify(
                self.d,
                self.plan,
                [],
                self.wave,
                self.d,
                lambda *_: {"decisions": [self.answer]},
                redact,
                lambda _: None,
            )[0]

    def test_even_a_model_approval_cannot_drop_both_instances(self):
        self.assertEqual(self.check()["verdict"], "loss")
        self.assertFalse(self.cut["enabled"])
        self.assertTrue(self.cut["listen"])

    def test_continuous_echo_is_retained(self):
        self.item.update(edited="这是配置文件接着看", quietAfterMs=40)
        self.assertEqual(self.check()["verdict"], "natural")
        self.assertFalse(self.cut["enabled"])

    def test_complete_phrase_with_pauses_can_be_cut(self):
        self.item.update(
            original="我们进行数据转换 进行转换 继续", edited="我们进行数据转换 继续"
        )
        self.assertTrue(self.check()["enabled"])

    def test_empty_edited_transcription_vetoes(self):
        self.item["edited"] = ""
        self.assertFalse(self.check()["enabled"])

    def test_missing_or_duplicate_checks_cannot_commit(self):
        for decisions in [[], [self.answer, self.answer], [dict(self.answer, id=2)]]:
            with self.assertRaises(ValueError):
                join.decisions([self.item], {"decisions": decisions})

    def test_actual_samples_skip_neighbouring_cuts(self):
        signal = np.repeat(np.arange(12, dtype=float), HZ)
        original, edited, seam = join.context(
            signal, [(0, 30), (60, 120), (180, 210), (270, 360)], self.cut, 30
        )
        self.assertEqual(seam, 3)
        self.assertEqual(original[::HZ].tolist(), [0, 2, 3, 4, 5, 6, 9, 10, 11])
        self.assertEqual(edited[::HZ].tolist(), [0, 2, 3, 6, 9, 10, 11])

    def test_only_late_or_audible_pauses_need_check(self):
        c = dict(self.cut, kind="停顿")
        self.assertFalse(join.needs_check(c, self.wave, 30, ()))
        self.assertTrue(join.needs_check(c, self.wave, 30, {(120, 180)}))
        self.wave[420:430] = -21
        self.assertTrue(join.needs_check(c, self.wave, 30, ()))
        self.assertFalse(join.needs_check(dict(c, editId="manual"), self.wave, 30, ()))

    def test_second_round_addition_independently_reviewed(self):
        stages = []

        def fake(data, _):
            stages.append(data["stage"])
            if data["stage"] == "join":
                self.assertNotIn("decisions", data)
                self.assertNotIn("placeholder", str(data))
                self.assertNotIn("上轮解释", str(data))
                return {"decisions": [dict(self.answer, verdict="unsure")]}
            added = {
                "id": 0,
                "start": 4,
                "end": 6,
                "kind": "重复",
                "action": "review",
                "before": "短语",
                "after": "原句",
                "reason": "上轮解释",
            }
            return {
                "summary": "初审",
                "decisions": [],
                "additions": [added] if data["stage"] == "audit" else [],
            }

        with (
            patch("snowfoxcut.join.pcm", return_value=np.ones(HZ * 12)),
            patch(
                "snowfoxcut.join.transcribe_clip",
                return_value="内容 password=placeholder",
            ),
        ):
            out, report = review(self.d, dict(self.plan, cuts=[]), lambda _: None, fake)
        self.assertEqual(stages, ["scan", "audit", "join"])
        self.assertTrue(report["joins"][0]["late"])
        self.assertFalse(out["cuts"][0]["enabled"])

    def test_selection_preserves_uncertain_speech(self):
        stages = []

        def fake(data, _):
            stages.append(data["stage"])
            if data["stage"] == "join":
                return {"decisions": [dict(self.answer, verdict="natural")]}
            return {
                "cuts": [
                    dict(
                        self.cut,
                        kind="重复表达",
                        confirmed=True,
                        before="测试",
                        after="接下来",
                        reason="重复",
                    )
                ],
                "summary": "建议剪去",
            }

        with (
            patch("snowfoxcut.selection.pcm", return_value=np.ones(HZ * 12)),
            patch("snowfoxcut.join.pcm", return_value=np.ones(HZ * 12)),
            patch("snowfoxcut.join.transcribe_clip", return_value="测试"),
        ):
            result = analyze(
                self.d,
                dict(self.plan, cuts=[]),
                {"start": 90, "end": 200, "types": ["重复表达"]},
                fake,
            )
        self.assertEqual(stages, ["selection", "join"])
        self.assertEqual(result["edits"], [])

    def test_no_standalone_phrase_on_a_tiny_late_addition(self):
        self.cut.update(kind="重录", end=140)
        self.item.update(
            removedSeconds=0.666, original="这是例子", edited="这是例子", removed=""
        )
        with patch("snowfoxcut.join.evidence", return_value=[self.item]):
            result = join.verify(
                self.d,
                self.plan,
                [],
                self.wave,
                self.d,
                lambda *_: {"decisions": [self.answer]},
                redact,
                lambda _: None,
                late={(120, 140)},
            )
        self.assertEqual(result[0]["verdict"], "unsure")
        self.assertFalse(self.cut["enabled"])

    def test_conflicting_candidate_does_not_disable_silent_trim(self):
        from snowfoxcut.review import trial_cut

        self.cut.update(kind="停顿", blocked=True, agent="cut", note="压缩等待")
        conflict = [{"start": 3, "end": 8}]
        self.assertTrue(trial_cut(self.plan, conflict, self.wave)["cuts"][0]["enabled"])
        self.wave[455:457] = -22
        self.assertFalse(
            trial_cut(self.plan, conflict, self.wave)["cuts"][0]["enabled"]
        )

    def test_split_vote_on_clear_restart_gets_retranscribed(self):
        self.cut.update(kind="疑似重录")
        self.wave[430:500] = -18
        save(self.d / "wave.json", self.wave.tolist())

        def fake(data, _):
            if data["stage"] == "join":
                return {"decisions": [self.answer]}
            return {
                "summary": "核对",
                "decisions": [
                    {
                        "id": 1,
                        "start": 4,
                        "end": 6,
                        "kind": "重录",
                        "action": "cut" if data["stage"] == "scan" else "keep",
                        "before": "内容",
                        "after": "重新表述",
                        "reason": "判断",
                    }
                ],
                "additions": [],
            }

        with (
            patch("snowfoxcut.join.pcm", return_value=np.ones(HZ * 12)),
            patch("snowfoxcut.join.transcribe_clip", return_value="口播"),
        ):
            out, report = review(self.d, self.plan, lambda _: None, fake)
        self.assertTrue(report["joins"][0]["disputed"])
        self.assertTrue(out["cuts"][0]["enabled"])
        self.assertTrue(out["cuts"][0]["listen"])

    def test_isolated_phrase_requires_independent_gaps_and_a_surviving_copy(self):
        item = {
            **self.item,
            "removed": "打开这些照片",
            "original": "首先打开这些照片，打开这些照片。接下来",
            "edited": "首先打开这些照片，接下来",
        }
        self.assertTrue(join.repeat_evidence(item))
        self.assertFalse(join.repeat_evidence(dict(item, edited="接下来")))
        self.assertFalse(join.repeat_evidence(dict(item, quietAfterMs=90)))
        self.assertFalse(join.repeat_evidence(dict(item, removed="这些照片")))

    def test_isolated_echo_only_nominates_a_phrase_between_real_gaps(self):
        rows = [
            {"window": 0, "start": 0, "end": 2, "text": "这里可以把照片放进相册"},
            {"window": 0, "start": 2, "end": 3.4, "text": "把照片放进相册"},
        ]
        wave = np.full(1200, -18)
        wave[200:229] = -72
        wave[340:369] = -72
        trial = dict(self.plan, cuts=[])
        (candidate,) = join.isolated_phrases(trial, rows, wave)["cuts"]
        self.assertFalse(candidate["enabled"])
        self.assertTrue(candidate["review"] and candidate["isolated"])
        self.assertEqual((candidate["start"], candidate["end"]), (61, 103))
        old = dict(candidate, editId="manual")
        self.assertEqual(
            join.isolated_phrases(dict(trial, cuts=[old]), rows, wave)["cuts"], [old]
        )
        self.assertFalse(
            join.isolated_phrases(trial, [rows[0], dict(rows[1], window=1)], wave)[
                "cuts"
            ]
        )
        wave[340:369] = -18
        self.assertFalse(join.isolated_phrases(trial, rows, wave)["cuts"])

    def test_full_paragraph_only_extends_retained_following_speech(self):
        # Label samples by source second. The continuation skips a later deletion.
        audio = np.repeat(np.arange(100, dtype=float), HZ)
        plan = {
            "fps": 30,
            "frames": 3000,
            "cuts": [
                dict(self.cut, kind="整段重录", start=360, end=480),
                dict(self.cut, kind="停顿", start=900, end=990),
            ],
        }

        def asr(x):
            return " ".join(str(int(t)) for t in x[::HZ])

        with (
            patch("snowfoxcut.join.pcm", return_value=audio),
            patch("snowfoxcut.join.transcribe_clip", side_effect=asr),
        ):

            def evidence(seconds, full):
                return join.evidence(
                    self.d,
                    plan,
                    [],
                    np.full(10000, -70),
                    [0],
                    redact,
                    seconds,
                    full_review=full,
                )[0]

            extended = evidence(10, True)
            self.assertEqual(extended["joinSeconds"], 10)
            self.assertEqual(extended["continuationFromSeconds"], 10)
            self.assertEqual(extended["continuationToSeconds"], 60)
            self.assertEqual(
                list(map(int, extended["retainedContinuation"].split())),
                list(range(26, 30)) + list(range(33, 79)),
            )
            self.assertEqual(
                list(map(int, extended["edited"].split())),
                list(range(2, 12)) + list(range(16, 26)),
            )
            selection = evidence(5, False)
            self.assertNotIn("retainedContinuation", selection)
            self.assertEqual(len(selection["edited"].split()), 10)
            plan["cuts"][0]["kind"] = "重录"
            short = evidence(10, True)
            self.assertNotIn("retainedContinuation", short)
            self.assertEqual(short["edited"], extended["edited"])
            self.assertEqual(short["original"], extended["original"])
            self.assertEqual(short["removed"], extended["removed"])

    def test_paragraph_at_end_uses_only_available_audio_and_redacts_extension(self):
        plan = {"fps": 30, "frames": 600, "cuts": [dict(self.cut, kind="整段重录")]}
        with (
            patch("snowfoxcut.join.pcm", return_value=np.ones(20 * HZ)),
            patch(
                "snowfoxcut.join.transcribe_clip",
                return_value="说明 password=placeholder",
            ),
        ):
            item = join.evidence(
                self.d, plan, [], self.wave, [0], redact, 10, full_review=True
            )[0]
        self.assertEqual(item["joinSeconds"], 4)
        self.assertEqual(item["continuationToSeconds"], 14)
        self.assertNotIn("placeholder", item["retainedContinuation"])
