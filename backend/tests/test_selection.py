import unittest

import numpy as np
from snowfoxcut.review import merge, trial_cut
from snowfoxcut.selection import noise_events, ranges, resolve
from snowfoxcut.server import apply


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.plan = {"fps": 30, "frames": 300, "revision": 1, "cuts": []}
        self.segment = {
            "bounds": [20, 140],
            "quiet": [[2.1, 3.1]],
            "rows": [[1, 2, "我们来看"], [3, 5, "我们来看下一个案例"]],
            "actions": [],
            "pulses": [],
        }
        self.packet = {
            "types": ["旁人说话", "吞咽口水", "重录"],
            "fps": 30,
            "segments": [self.segment],
        }
        self.item = {
            "kind": "旁人说话",
            "confirmed": True,
            "restart": True,
            "start": 30,
            "end": 90,
            "before": "我们来看",
            "after": "我们来看下一个案例",
            "reason": "停下重讲",
        }
        self.db = np.full(1000, -80.0)

    def edits(self, **changes):
        return resolve(
            self.plan, self.packet, {"cuts": [dict(self.item, **changes)]}, self.db
        )

    def test_interrupted_first_take_only(self):
        self.assertFalse(self.edits(restart=False))
        self.assertEqual([(c["start"], c["end"]) for c in self.edits()], [(30, 88)])
        self.assertFalse(self.edits(end=125))
        self.segment["rows"][1][2] = "下面再讲下一条"
        self.assertFalse(self.edits())

    def test_continuous_narration_is_not_an_interruption(self):
        self.segment["quiet"] = []
        for kind in ["重录", "旁人说话"]:
            self.assertFalse(self.edits(kind=kind))
        self.segment["quiet"] = [[2.96, 3.04]]
        self.assertFalse(self.edits())

    def test_duplicate_transcription_is_not_a_retake(self):
        self.segment["rows"] = [[1, 2.9, "我们来看"], [1.1, 3.3, "我们来看"]]
        self.assertFalse(self.edits())

    def test_full_review_interruption_needs_restart(self):
        plan = dict(
            self.plan,
            cuts=[
                {
                    "kind": "重录",
                    "start": 30,
                    "end": 90,
                    "enabled": False,
                    "review": True,
                }
            ],
        )
        result = {
            "summary": "复核",
            "decisions": [dict(self.item, id=1, start=1, end=3, action="cut")],
            "additions": [],
        }
        rows = [{"start": a, "end": b, "text": t} for a, b, t in self.segment["rows"]]
        self.db[:] = -22
        proposed, flags = merge(plan, result, self.db, rows)
        self.assertFalse(trial_cut(proposed, flags)["cuts"][0]["enabled"])
        self.db[210:310] = -80
        proposed, flags = merge(plan, result, self.db, rows)
        self.assertTrue(trial_cut(proposed, flags)["cuts"][0]["enabled"])

    def test_reject_wrong_kind_bounds_and_clicks(self):
        self.assertFalse(self.edits(kind="咳嗽"))
        self.assertFalse(self.edits(start=0))
        self.assertFalse(self.edits(confirmed=False))
        self.assertFalse(self.edits(kind="吞咽口水"))
        self.segment["pulses"] = [{"start": 75, "end": 80}]
        self.assertTrue(self.edits(kind="吞咽口水", start=75, end=80))
        self.segment["actions"] = [2.6]
        self.assertFalse(self.edits(kind="吞咽口水", start=75, end=80))

    def test_pulse_cluster_merged_only_inside_same_gap(self):
        pulses = [{"start": 70, "end": 74}, {"start": 75, "end": 80}]
        self.segment["pulses"] = pulses
        result = {"cuts": [dict(self.item, kind="吞咽口水", **p) for p in pulses]}
        merged = resolve(self.plan, self.packet, result, self.db)
        self.assertEqual([(c["start"], c["end"]) for c in merged], [(70, 80)])
        self.segment["actions"] = [74.5 / 30]
        self.assertEqual(len(resolve(self.plan, self.packet, result, self.db)), 2)

    def test_noisy_and_silent_windows(self):
        x = np.zeros(16000)
        self.assertFalse(noise_events(x, 0, 30, 0, 30))
        x[6400:7200] = 0.004 * np.sin(np.arange(800) * 0.1)
        self.assertEqual(len(noise_events(x, 0, 30, 0, 30)), 1)
        self.assertFalse(noise_events(x, 0, 30, 18, 30))

    def test_selection_crossing_removed_time(self):
        cut = {
            "start": 60,
            "end": 90,
            "enabled": True,
            "review": False,
            "kind": "手动剪切",
            "editId": "e1",
        }
        apply(self.plan, {"revision": 1, "cuts": [cut]})
        self.assertEqual(
            ranges(self.plan, 55, 65), [(55, 60, 0, 60), (90, 95, 90, 300)]
        )
        self.assertEqual(trial_cut(self.plan, [])["cuts"], self.plan["cuts"])
        with self.assertRaises(ValueError):
            apply(self.plan, {"revision": 1, "cuts": []})
        apply(self.plan, {"revision": 2, "cuts": []})
        self.assertFalse(self.plan["cuts"])
        with self.assertRaises(ValueError):
            apply(self.plan, {"revision": 3, "cuts": [dict(cut, start=0, end=300)]})
        self.assertEqual(self.plan["revision"], 3)
