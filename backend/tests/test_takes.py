"""Synthetic recordings only. Check acoustic, semantic and timeline boundaries."""

import unittest

import numpy as np
from snowfoxcut import restarts, takes
from snowfoxcut.render import kept
from snowfoxcut.review import merge, packet, redact, validate


def row(start, end, text, window=0):
    return {"start": start, "end": end, "text": text, "window": window}


def cut(a, b, kind="重录"):
    return {"start": a, "end": b, "kind": kind, "enabled": True, "review": False}


class MultipleTakes(unittest.TestCase):
    def setUp(self):
        self.plan = {"fps": 30, "frames": 900, "cuts": [cut(60, 174), cut(276, 474)]}
        self.wave = np.full(3000, -22)
        for i in [400, 900, 1400]:
            self.wave[i : i + 200] = -70
        self.rows = [
            row(6, 9, "下面我们一起看之前的预算安排"),
            row(11, 14, "下面我们一起看对应的计算方法"),
            row(16, 19, "下面我们一起看如何计算开销"),
        ]

    def nominate(self):
        return takes.nominate(self.plan, self.rows, self.wave)

    def test_proposal_needs_two_neighbours_and_keeps_final_take(self):
        p = self.nominate()
        _left, bridge, _right = p["cuts"]
        self.assertFalse(bridge["enabled"])
        self.assertEqual(bridge["takeSeries"]["final"], self.rows[-1]["text"])
        bridge["enabled"] = True
        intervals = list(kept(p))
        final = takes.finish(p, [])
        self.assertEqual(list(kept(final)), intervals)
        self.assertEqual(len(final["cuts"]), 1)
        self.assertEqual(intervals, [(0, 60), (474, 900)])
        self.assertTrue(final["cuts"][0]["listen"])

    def test_veto_restores_the_bridge_and_updates_receipt(self):
        p = self.nominate()
        _left, bridge, right = p["cuts"]
        bridge["enabled"] = True
        right["enabled"] = False
        receipt = bridge.copy()
        final = takes.finish(p, [receipt])
        self.assertEqual(list(kept(final)), [(0, 60), (174, 900)])
        self.assertFalse(receipt["enabled"])
        self.assertEqual(receipt["verdict"], "unsure")

    def test_locked_or_split_or_no_real_gap_never_expands(self):
        self.plan["cuts"][0]["locked"] = True
        self.assertEqual(self.nominate(), self.plan)
        self.plan["cuts"][0]["locked"] = False
        self.plan["parts"] = [{"at": 220}]
        self.assertEqual(self.nominate(), self.plan)
        self.plan["parts"] = []
        self.wave[900:1100] = -21
        self.assertEqual(self.nominate(), self.plan)

    def test_asr_overlap_and_distinct_continuation_are_not_takes(self):
        self.rows[-1] = row(11, 14, self.rows[1]["text"], 1)
        self.assertEqual(self.nominate(), self.plan)
        self.rows[-1] = row(16, 19, "进入下一步，核对明细")
        self.assertEqual(self.nominate(), self.plan)

    def test_only_uncut_earlier_speech_is_evidence(self):
        rows = [
            row(0, 1, "介绍预算安排 api_key=placeholder123"),
            row(3, 4, "预算安排已经取消"),
        ]
        p = self.nominate()
        data = packet(p, rows, self.wave, "audit")["candidates"][1]["takeSeries"]
        quotes = data["earlierRetained"]
        self.assertEqual(len(quotes), 1)
        self.assertIn("已遮盖", quotes[0][2])
        self.assertNotIn("取消", quotes[0][2])
        self.assertFalse(
            takes.earlier_context(rows, [cut(0, 130)], 30, 6, "预算安排", redact)
        )

    def test_chain_shares_a_single_final_take_and_one_restore(self):
        self.wave[1900:2100] = -70
        self.wave[2400:2600] = -70
        self.plan["cuts"].append(cut(576, 774))
        self.rows.extend(
            [
                row(21, 24, "下面我们一起看支出的记录"),
                row(26, 29, "下面我们一起看财务报表"),
            ]
        )
        p = self.nominate()
        self.assertEqual(len(p["cuts"]), 5)
        for c in p["cuts"]:
            c["enabled"] = True
            if "takeSeries" in c:
                self.assertEqual(c["after"], self.rows[-1]["text"])
        merged = takes.finish(p, [])
        self.assertEqual(len(merged["cuts"]), 1)
        self.assertEqual(list(kept(merged)), [(0, 60), (774, 900)])


class InterruptedStarts(unittest.TestCase):
    def setUp(self):
        self.wave = np.full(1300, -21)
        self.wave[500:730] = -75
        self.wave[198:202] = [-32, -38, -34, -33]
        self.plan = {"frames": 390, "fps": 30, "cuts": [cut(156, 213, "停顿")]}
        self.rows = [
            row(0, 2, "前文已经说完"),
            row(2, 5, "接下来看看新的"),
            row(5, 10, "接下来看看新的处理方式"),
        ]

    def test_relative_valley_with_independent_restart_only(self):
        bk = {}
        out = restarts.extend(self.plan, self.rows, self.wave, bk)
        self.assertEqual(out["cuts"][0]["start"], 60)
        self.assertEqual(out["cuts"][0]["priorEnding"], self.rows[0]["text"])
        restored = restarts.finish(out, bk, self.wave)
        self.assertEqual(list(kept(restored)), list(kept(self.plan)))
        self.wave[198:202] = -22
        self.assertEqual(
            restarts.extend(self.plan, self.rows, self.wave, {}), self.plan
        )

    def test_protection_overlap_and_new_topic(self):
        self.plan["cuts"].insert(0, dict(cut(42, 61), editId="manual"))
        self.assertEqual(
            restarts.extend(self.plan, self.rows, self.wave, {}), self.plan
        )
        self.plan["cuts"].pop(0)
        self.rows[-1]["text"] = "随后进行另外的操作"
        self.assertEqual(
            restarts.extend(self.plan, self.rows, self.wave, {}), self.plan
        )

    def test_separated_connector_needs_a_real_breath_on_both_sides(self):
        self.wave[180:205] = -78
        self.wave[270:296] = -74
        rows = [
            row(0, 1.8, "上一步已完成"),
            row(2, 2.7, "接着呢"),
            row(2.96, 5, "把客户资料导出到"),
            row(7.3, 8, "再来呢"),
            row(8, 11, "将客户资料导出到表格里"),
        ]
        out = restarts.extend(self.plan, rows, self.wave, {})
        self.assertEqual(out["cuts"][0]["start"], 60)
        self.wave[270:296] = -21
        self.assertEqual(restarts.extend(self.plan, rows, self.wave, {}), self.plan)

    def test_empty_optional_marker_does_not_veto_a_real_decision(self):
        item = {
            "id": 1,
            "action": "cut",
            "start": 5.2,
            "end": 7.1,
            "before": "",
            "after": "",
            "reason": "停顿",
            "kind": "停顿",
        }
        marker = dict(item, id=0, action="review", start=6, end=6)
        response = {"decisions": [item], "summary": "", "additions": [marker]}
        result, blocked = merge(self.plan, response, self.wave)
        self.assertTrue(result["cuts"][0]["enabled"])
        self.assertFalse(blocked)
        for change in [
            {"action": "cut"},
            {"before": "有声"},
            {"start": 7},
            {"id": 1},
        ]:
            with self.assertRaises(ValueError):
                validate(dict(response, additions=[dict(marker, **change)]), self.plan)
