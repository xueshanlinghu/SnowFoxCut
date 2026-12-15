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


class MoreRestarts(unittest.TestCase):
    def test_incomplete_lead_requires_same_verb_and_verified_neighbour(self):
        rows = [
            row(0, 2, "完成第一步"),
            row(2, 3, "我们现在选择"),
            row(3, 5, "接着选择数量"),
        ]
        wave = np.full(1200, -20)
        wave[198:202] = [-38, -35, -34, -36]
        wave[500:710] = -70
        candidate = {
            **cut(90, 210, "疑似重录"),
            "text": "接着选择数量",
            "after": "接着选择数量",
        }
        plan = {"cuts": [candidate], "fps": 30, "frames": 360}
        proposed = restarts.abandoned_leads(plan, rows, wave)
        lead, following = proposed["cuts"]
        self.assertEqual(lead["start"], 60)
        lead["enabled"] = True
        merged = restarts.finish_leads(proposed, [])
        self.assertEqual(list(kept(merged)), [(0, 60), (210, 360)])
        following["enabled"] = False
        self.assertEqual(list(kept(restarts.finish_leads(proposed, []))), [(0, 360)])
        rows[1]["text"] = "我们不能选择"
        self.assertEqual(restarts.abandoned_leads(plan, rows, wave), plan)

    def test_third_take_replaces_pause_only_after_approval(self):
        wave = np.full(2500, -20)
        wave[400:600] = -70
        wave[1100:1400] = -70
        rows = [
            row(1, 4, "然后再来看房间"),
            row(6, 11, "然后再来看房间编号和楼层的对应关系"),
            row(14, 19, "然后再来看房间编号和楼层是怎么对应的"),
        ]
        plan = {"cuts": [cut(30, 176), cut(340, 414, "停顿")], "frames": 750, "fps": 30}
        backups = {}
        proposal = takes.trailing_take(plan, rows, wave, backups)
        self.assertEqual(proposal["cuts"][1]["kind"], "整段重录")
        import copy

        fallback = restarts.finish(copy.deepcopy(proposal), backups, wave)
        self.assertEqual(list(kept(fallback)), list(kept(plan)))
        proposal["cuts"][1]["enabled"] = True
        self.assertEqual(list(kept(takes.finish(proposal, []))), [(0, 30), (414, 750)])
        plan["cuts"][0]["locked"] = True
        self.assertEqual(takes.trailing_take(plan, rows, wave, {}), plan)

    def test_only_matching_votes_in_one_quiet_gap_can_resolve(self):
        from snowfoxcut.review import reconcile_expansion

        wave = np.full(1100, -70)
        baseline = [cut(130, 180, "停顿")]
        flag = {
            "id": 0,
            "kind": "重录",
            "before": "现在先按",
            "after": "现在先按左侧按钮",
            "start": 3.1,
            "end": 6,
        }
        for noisy, different, locked in [
            (False, False, False),
            (True, False, False),
            (False, True, False),
            (False, False, True),
        ]:
            c = {
                **cut(90, 180),
                "text": flag["before"],
                "after": "另一个按钮" if different else flag["after"],
                "locked": locked,
                "agent": "replace",
                "blocked": True,
            }
            wave[305] = -25 if noisy else -70
            flags = [flag]
            reconcile_expansion({"fps": 30, "cuts": [c]}, flags, baseline, wave, [flag])
            self.assertEqual(bool(flags), noisy or different or locked)
            self.assertEqual(c["start"], 90 if flags else 93)
