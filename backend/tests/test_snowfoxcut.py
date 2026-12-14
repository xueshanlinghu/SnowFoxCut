import unittest

import numpy as np
from snowfoxcut.detect import detect
from snowfoxcut.library import flatten, joins
from snowfoxcut.render import kept
from snowfoxcut.server import apply


def clip(start, end, pos, src="1"):
    return {
        "start": start,
        "end": end,
        "pos": pos,
        "src": src,
        "voice": True,
        "track": 1,
    }


class Cases(unittest.TestCase):
    def test_clip(self):
        c = clip(0, 50, 0)
        d = clip(50, 90, 100)
        cuts, extras = joins([c, d, dict(c, voice=False), dict(d, voice=False)])
        self.assertEqual(
            (cuts[0]["left"], cuts[0]["right"], cuts[0]["sync"]), (50, 100, True)
        )
        self.assertFalse(extras)

    def test_reorder(self):
        cuts, extras = joins([clip(0, 5, 0), clip(5, 10, 10), clip(10, 15, 5)])
        self.assertEqual(cuts, [])
        self.assertEqual(len(extras), 2)

    def test_new_source(self):
        self.assertFalse(joins([clip(0, 5, 0), clip(5, 10, 10, "2")])[0])

    def test_group(self):
        m = {
            "_type": "AMFile",
            "start": 0,
            "duration": 60,
            "mediaStart": 3,
            "mediaDuration": 60,
            "src": 1,
        }
        g = {
            "_type": "Group",
            "start": 40,
            "duration": 10,
            "mediaStart": 5,
            "mediaDuration": 10,
            "tracks": [{"medias": [m], "trackIndex": 0}],
        }
        result = list(flatten([{"trackIndex": 0, "medias": [g]}]))
        self.assertEqual(
            (result[0]["start"], result[0]["end"], result[0]["pos"]), (40, 50, 8)
        )

    def test_timing(self):
        cuts = [
            {"start": 10, "end": 20, "enabled": True},
            {"start": 30, "end": 38, "enabled": False},
        ]
        self.assertEqual(list(kept({"cuts": cuts, "frames": 60})), [(0, 10), (20, 60)])

    def test_reject_stale_or_crossed(self):
        plan = {"revision": 3, "frames": 100, "cuts": [{}]}
        with self.assertRaises(ValueError):
            apply(plan, {"revision": 2})
        with self.assertRaises(ValueError):
            apply(
                plan,
                {
                    "revision": 3,
                    "cuts": [
                        {"start": 60, "end": 40, "enabled": True, "review": False}
                    ],
                },
            )

    def test_silence_and_click(self):
        tone = 0.14 * np.sin(2 * np.pi * 220 * np.arange(64000) / 16000)
        tone[16000:48000] = 0
        (c,) = detect(tone, [], [2.5], 30, 120)
        self.assertFalse(c["review"])
        self.assertTrue(30 < c["start"] < c["end"] < 90)
        self.assertTrue(c["enabled"])
        self.assertEqual(c["clicks"], 1)
        other = detect(tone, [], [], 30, 120)[0]
        self.assertEqual(c, {**other, "clicks": 1})

    def test_weak_breath_is_retained(self):
        x = np.ones(64000) * 0.12
        x[16000:48000] = 0
        x[19000:21500] = 0.004
        (c,) = detect(x, [], [], 30, 120)
        self.assertGreater(c["start"] / 30, 21500 / 16000)

    def test_silent_track(self):
        with self.assertRaises(ValueError):
            detect(np.zeros(64000), [], [], 30, 120)
