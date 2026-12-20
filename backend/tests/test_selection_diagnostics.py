"""Frame-level regressions on synthetic speech and isolated local review receipts."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut import (
    pauses,
    protection,
    restarts,
    selection,
    selection_speech,
    server,
    settings,
)
from snowfoxcut.library import save


class SelectionDiagnostics(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.enterContext(
            settings.using(
                {"active": "screen", "custom": {}, "transcriber": "qwen-large"}
            )
        )
        self.wave = np.full(1200, -22)
        self.wave[170:200] = -70
        self.wave[500:690] = -72
        save(self.folder / "wave.json", self.wave.tolist())
        self.plan = {"fps": 30, "frames": 360, "revision": 3, "cuts": []}
        self.segment = {
            "bounds": [20, 310],
            "context": [0, 12],
            "rows": [
                [0, 1.7, "准备好了。"],
                [2, 4, "下一步怎么打开"],
                [4, 5, "然后我们试试看"],
                [6.9, 9, "然后呢我们试试看打开文件。"],
            ],
            "actions": [],
            "quiet": [],
            "pulses": [],
        }
        self.packet = {
            "fps": 30,
            "types": ["重录", "残留半句"],
            "segments": [self.segment],
        }
        self.req = {"start": 20, "end": 310, "types": ["重录"]}
        self.enterContext(patch.object(selection, "evidence", return_value=self.packet))

    def receipt(self):
        (path,) = self.folder.glob("selections/*/result.json")
        return json.loads(path.read_bytes())

    def test_unsafe_model_frame_has_diagnostic_and_audition_only(self):
        def agent(packet, _):
            return {
                "cuts": [
                    {
                        "kind": "重录",
                        "confirmed": True,
                        "start": 120,
                        "end": 152,
                        "reason": "重起",
                    }
                ],
                "summary": "重复",
            }

        result = selection.analyze(self.folder, self.plan, self.req, agent)
        self.assertEqual(result["edits"], [])
        self.assertEqual(result["suggestion"]["start"], 58)
        log = self.receipt()
        self.assertEqual(log["candidates"][0]["decision"], "no_quiet_start")
        self.assertEqual(log["outcome"], "audition")
        self.assertEqual(log["run"], result["suggestion"]["selectionRun"])
        self.assertEqual(log["sourceRanges"], [[20, 310]])
        self.assertEqual(log["revision"], 3)
        self.assertIn("pause", log["thresholds"])
        self.assertNotIn("glossary", log["thresholds"])
        edit = dict(result["suggestion"], enabled=True, review=False)
        self.assertEqual(
            server.validated_cuts([edit], 360)[0]["selectionRun"], log["run"]
        )

    def test_agent_failure_has_stage_without_private_exception_text(self):
        with self.assertRaises(ValueError):
            selection.analyze(
                self.folder,
                self.plan,
                self.req,
                unittest.mock.Mock(side_effect=ValueError("private")),
            )
        log = self.receipt()
        self.assertEqual((log["outcome"], log["stage"]), ("failed", "agent"))
        self.assertNotIn("private", str(log))

    def test_candidate_must_fit_selection_and_respect_locks_and_seams(self):
        def find():
            return selection_speech.retakes(self.plan, self.packet, self.wave)

        self.assertEqual([(c["start"], c["end"]) for c in find()], [(58, 205)])
        self.segment["bounds"][0] = 60
        self.assertFalse(find())
        self.segment["bounds"][0] = 20
        self.plan["cuts"] = [
            {"locked": True, "start": 100, "end": 125, "enabled": False}
        ]
        self.assertFalse(find())
        self.plan["cuts"] = []
        self.plan["parts"] = [{"at": 90}]
        self.assertFalse(find())

    def test_new_full_take_restores_just_pause_on_veto(self):
        rows = [
            {"start": a, "end": b, "text": v, "window": 0}
            for a, b, v in self.segment["rows"]
        ]
        original = {"kind": "停顿", "start": 160, "end": 201, "enabled": True}
        self.plan["cuts"] = [original]
        backup = {}
        trial = restarts.extend(self.plan, rows, self.wave, backup)
        self.assertEqual(trial["cuts"][0]["start"], 58)
        restored = restarts.finish(trial, backup, self.wave)
        self.assertEqual(restored["cuts"][0]["start"], 160)
        self.assertTrue(restored["cuts"][0]["enabled"])
        rows[-1]["text"] = "接下来请保存。"
        self.assertEqual(restarts.extend(self.plan, rows, self.wave, {}), self.plan)

    def test_noise_preview_never_applies_unconfirmed_pulses(self):
        self.segment.update(
            quiet=[[5, 6.9]],
            pulses=[
                {
                    "start": a,
                    "end": a + 3,
                    "durationMs": 10,
                    "peakDb": -34,
                    "floorDb": -80,
                }
                for a in [165, 167]
            ],
        )
        self.req["types"] = self.packet["types"] = ["吞咽口水"]
        result = selection.analyze(
            self.folder,
            self.plan,
            self.req,
            lambda *_: {"summary": "未确认", "cuts": []},
        )
        self.assertEqual(result["edits"], [])
        self.assertEqual(self.receipt()["suggestion"], [165, 170, "短杂音"])
        self.segment["actions"] = [5.6]
        self.assertIsNone(selection.pulse_preview(self.plan, self.packet))

    def test_source_side_silence_only_after_insert(self):
        self.plan["parts"] = [
            {"at": 0, "frames": 165, "path": "intro.mp4"},
            {"at": 165, "frames": 195, "path": "voice.trec"},
        ]
        candidate = {"start": 157, "end": 201, "kind": "停顿"}
        trimmed = pauses.after_inserts(self.plan, self.wave, [candidate])
        self.assertEqual([(c["start"], c["end"]) for c in trimmed], [(165, 192)])
        self.assertEqual(
            protection.preserve_inserts({**self.plan, "cuts": trimmed}, [])["cuts"],
            trimmed,
        )
        edits, _ = pauses.trim(self.plan, self.wave, [], [(150, 215)])
        self.assertEqual([(c["start"], c["end"]) for c in edits], [(165, 192)])
        self.wave[568:597] = -20
        self.assertEqual(
            pauses.after_inserts(self.plan, self.wave, [candidate]), [candidate]
        )

    def test_no_proposal_logged_without_copying_transcript(self):
        result = selection.analyze(
            self.folder, self.plan, self.req, lambda *_: {"cuts": [], "summary": "保留"}
        )
        self.assertEqual(result["edits"], [])
        log = self.receipt()
        self.assertEqual(log["outcome"], "unchanged")
        self.assertEqual(log["summary"], "保留")
        self.assertNotIn("准备好了", str(log))

    def test_stale_review_never_records_an_edit_as_ready(self):
        save(self.folder / "edit.json", {"revision": 4})
        with self.assertRaisesRegex(ValueError, "工程有更改"):
            selection.analyze(
                self.folder,
                self.plan,
                self.req,
                lambda *_: {"cuts": [], "summary": "保留"},
            )
        self.assertEqual(self.receipt()["stage"], "revision")
        self.assertEqual(self.receipt()["outcome"], "failed")

    def test_retake_at_compressed_pause_ends_at_existing_seam(self):
        self.segment["bounds"][1] = 160
        after = self.segment["rows"].pop()
        self.packet["segments"].append({"bounds": [201, 310], "rows": [after]})
        self.packet["joins"] = [{"seam": [160, 201], "originalQuietMs": 1367}]
        self.plan["cuts"] = [
            {"start": 160, "end": 201, "enabled": True, "kind": "停顿"}
        ]
        (c,) = selection_speech.retakes(self.plan, self.packet, self.wave)
        self.assertEqual((c["start"], c["end"], c["resume"]), (58, 160, 201))
        self.packet["joins"] = []
        self.assertFalse(selection_speech.retakes(self.plan, self.packet, self.wave))

    def test_priority_and_extra_suggestions_do_not_mask_each_other(self):
        save(self.folder / "asr.json", [])
        self.segment.update(
            quiet=[[5, 6.9]],
            pulses=[
                {
                    "start": a,
                    "end": a + 3,
                    "durationMs": 10,
                    "peakDb": -34,
                    "floorDb": -80,
                }
                for a in (165, 167, 186, 188)
            ],
        )

        def agent(packet, _):
            self.assertIn("重录", packet["types"])
            self.assertIn("吞咽口水", packet["priority"])
            return {
                "summary": "另有残句",
                "cuts": [
                    {
                        "start": 57,
                        "end": 155,
                        "kind": "残留半句",
                        "confirmed": False,
                        "before": "上句",
                        "after": "下句",
                        "reason": "试剪",
                    }
                ],
            }

        response = selection.analyze(
            self.folder,
            self.plan,
            {**self.req, "scope": "focus", "groups": ["noise"]},
            agent,
        )
        self.assertEqual([e["kind"] for e in response["edits"]], ["短杂音", "短杂音"])
        self.assertEqual([e["kind"] for e in response["suggestions"]], ["残留半句"])
        log = self.receipt()
        self.assertEqual(log["groups"], ["noise"])
        self.assertTrue(
            all(
                c["selectionRun"] == log["run"]
                for c in response["edits"] + response["suggestions"]
            )
        )

    def test_explicit_pause_only_stays_local_and_detects_shorter_gaps(self):
        save(self.folder / "asr.json", [])
        self.wave[500:690] = -22
        self.wave[500:568] = -70
        save(self.folder / "wave.json", self.wave.tolist())
        self.assertFalse(pauses.trim(self.plan, self.wave, [], [(20, 310)])[0])
        response = selection.analyze(
            self.folder,
            self.plan,
            {**self.req, "scope": "focus", "groups": ["pause"]},
            None,
        )
        self.assertEqual(response["pauseThreshold"], 0.55)
        self.assertEqual(len(response["edits"]), 1)
        self.assertEqual(self.receipt()["pauseSettings"]["pause"], 0.55)

    def test_explicit_speech_rechecks_missed_retake_and_offers_vetoed_range(self):
        save(self.folder / "asr.json", [])

        def agent(packet, _):
            self.assertIn("残留半句", packet["priority"])
            self.assertIn("重复表达", packet["priority"])
            return {"summary": "无", "cuts": []}

        def check(folder, trial, *args, **kw):
            (c,) = trial["cuts"]
            return [{**c, "enabled": False, "verdict": "loss", "reason": "需核对"}]

        with patch.object(selection.join, "verify", side_effect=check) as verify:
            response = selection.analyze(
                self.folder,
                self.plan,
                {**self.req, "scope": "focus", "groups": ["speech"]},
                agent,
            )
        verify.assert_called_once()
        self.assertFalse(response["edits"])
        self.assertEqual(response["suggestions"][0]["start"], 58)
        self.assertEqual(response["suggestions"][0]["note"], "需核对")

    def test_whole_range_keeps_all_pending_issues_and_local_pause(self):
        save(self.folder / "asr.json", [])

        def agent(packet, _):
            self.assertEqual(packet["priority"], [])
            return {
                "summary": "待听",
                "cuts": [
                    {
                        "start": l,
                        "end": r,
                        "kind": "残留半句",
                        "confirmed": False,
                        "before": "",
                        "after": "",
                        "reason": "存疑",
                    }
                    for l, r in [(52, 58), (210, 219)]
                ],
            }

        self.wave[700:760] = -70
        save(self.folder / "wave.json", self.wave.tolist())
        response = selection.analyze(
            self.folder, self.plan, {**self.req, "scope": "all"}, agent
        )
        self.assertEqual(len(response["suggestions"]), 2)
        self.assertEqual(len(response["edits"]), 1)
