import unittest

import numpy as np
from snowfoxcut.detect import detect
from snowfoxcut.pacing import classify, defaults, edge_cuts, short_restart
from snowfoxcut.render import kept
from snowfoxcut.server import apply


class PacingTests(unittest.TestCase):
    def test_defaults(self):
        values = defaults()
        self.assertEqual(classify("在这个框架当中呢", "我们来看看"), "clause")
        self.assertEqual(classify("讲完了。", "所以呢"), "sentence")
        self.assertLess(values["clause"], values["sentence"])

    def test_window_restart(self):
        words = [
            (1.5, "文件"),
            (2.1, "那"),
            (2.5, "这些"),
            (3.0, "接下来呢"),
            (4.6, "那"),
            (5.1, "接下来呢"),
            (5.8, "我们"),
        ]
        detected = short_restart(words, 3.61, 5.03, [(2.09, 2.48)])
        self.assertTrue(2.35 < detected[0] < 2.48)
        self.assertFalse(detected[-1])
        self.assertIsNone(
            short_restart(
                [(2.1, "那么今天"), (4.6, "准备打开")], 3.61, 5.03, [(2.09, 2.48)]
            )
        )

    def test_second_pass_never_auto_deletes_speech(self):
        x = np.ones(16000 * 9) * 0.15
        x[32000:38400] = 0
        x[56000:80000] = 0

        def recheck(*_):
            return [(2.05, "那接下来呢"), (4.7, "那接下来呢"), (5.5, "我们开始")]

        (c,) = detect(x, [], [], 30, 270, recheck=recheck)
        self.assertTrue(c["review"])
        self.assertFalse(c["enabled"])
        self.assertLess(c["start"], 3 * 30)
        self.assertEqual(c["kind"], "疑似重录")

    def test_both_ends(self):
        d = np.r_[np.full(60, -80), np.full(300, -20), np.full(40, -80)]
        cuts = edge_cuts(d, 120, 30, defaults())
        plan = {"revision": 0, "cuts": [{}, {}], "frames": 120}
        apply(plan, {"revision": 0, "cuts": cuts})
        self.assertEqual(list(kept(plan)), [(12, 111)])
        plan["cuts"][0]["enabled"] = False
        self.assertEqual(list(kept(plan)), [(0, 111)])
        self.assertFalse(edge_cuts(np.full(400, -20), 120, 30, defaults()))

    def test_invalid_all_removed(self):
        with self.assertRaises(ValueError):
            list(
                kept({"cuts": [{"start": 0, "end": 30, "enabled": True}], "frames": 30})
            )
