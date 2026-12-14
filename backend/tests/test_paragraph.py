import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut import paragraph
from snowfoxcut.detect import detect
from snowfoxcut.library import save
from snowfoxcut.review import packet, review
from snowfoxcut.selection import resolve


class ParagraphTests(unittest.TestCase):
    def setUp(self):
        self.wave = np.full(3600, -22)
        self.wave[400:520] = -80
        self.wave[1800:2250] = -80
        self.rows = [
            {"window": 0, "start": a, "end": b, "text": text}
            for a, b, text in [
                (0, 4, "先来看看这张照片"),
                (4.1, 11, "我们创建一个相册"),
                (11, 17.98, "从这个相册里面选出我们的"),
                (18, 23, "接下来建立一个"),
                (23, 31, "相册并选出喜欢的照片"),
                (31, 35, "开始做排版"),
            ]
        ]
        self.plan = {
            "fps": 30,
            "frames": 1080,
            "cuts": [
                {"kind": "停顿", "start": a, "end": b, "enabled": True, "review": False}
                for a, b in [(130, 150), (550, 670)]
            ],
        }
        self.groups = paragraph.windows(
            packet(self.plan, self.rows, self.wave, "scan"), self.wave
        )
        self.decision = {
            "id": 1,
            "startId": 1,
            "action": "retake",
            "coverage": "full",
            "unique": "",
            "before": "我们创建一个相册",
            "after": "建立一个相册",
            "reason": "讲解中断，后一遍重新解释了同一步骤。",
        }

    def run_review(self, veto=None):
        stages = []

        def fake(data, _):
            stages.append(data["stage"])
            if data["stage"] == "join":
                return {
                    "decisions": [
                        {"id": item["id"], "verdict": "redundant", "reason": "通过"}
                        for item in data["items"]
                    ]
                }
            if data["stage"] == "paragraph":
                return {"decisions": [self.decision]}
            return {
                "summary": "核对",
                "decisions": [
                    {
                        "id": c["id"],
                        "kind": c["kind"],
                        "action": "keep" if data["stage"] == veto else "cut",
                        "start": c["start"],
                        "end": c["end"],
                        "before": c["text"],
                        "after": c["after"],
                        "reason": "核对",
                    }
                    for c in data["candidates"]
                ],
                "additions": [],
            }

        old = copy.deepcopy(self.plan)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            save(folder / "asr.json", self.rows)
            save(folder / "wave.json", self.wave.tolist())
            (folder / "source.mp4").touch()
            with (
                patch("snowfoxcut.join.pcm", return_value=np.ones(36 * 16000)),
                patch("snowfoxcut.join.transcribe_clip", return_value="段落"),
            ):
                edited, report = review(folder, self.plan, lambda _: None, fake)
        self.assertEqual(stages, ["paragraph", "scan", "audit", "join"])
        self.assertEqual(old, self.plan)
        return edited["cuts"], report

    def test_compress_silent_clicks_only(self):
        x = np.full(13 * 16000, 0.15)
        x[16000 : 11 * 16000] = 0
        (c,) = detect(x, [], [0.4, 2, 3, 6, 10, 12], 30, 390)
        self.assertTrue(c["enabled"])
        self.assertEqual(c["clicks"], 4)
        self.assertTrue(30 < c["start"] < c["end"] < 330)
        self.assertLessEqual(300 - (c["end"] - c["start"]), 17)

    def test_local_pause_keeps_speech_not_silent_mouse(self):
        seg = {"bounds": [120, 156], "actions": [4.5]}
        data = {"fps": 30, "segments": [seg], "types": ["长停顿"]}
        result = {
            "cuts": [
                {
                    **self.decision,
                    "kind": "长停顿",
                    "confirmed": True,
                    "start": 126,
                    "end": 153,
                }
            ]
        }
        self.assertTrue(resolve(self.plan, data, result, self.wave))
        self.wave[450:470] = -20
        self.assertFalse(resolve(self.plan, data, result, self.wave))

    def test_two_automatic_pauses_become_one_listen_marker(self):
        self.assertEqual(len(self.groups[0]["setup"]), 1)
        self.assertEqual(len(self.groups[0]["firstTake"]), 2)
        (c,), report = self.run_review()
        self.assertEqual(c["kind"], "整段重录")
        self.assertTrue(c["listen"] and c["enabled"])
        self.assertTrue(120 < c["start"] < 156 and 540 < c["end"] < 675)
        self.assertEqual(report["paragraphs"], {"checked": 1, "applied": 1})

    def test_either_veto_restores_short_pauses_only(self):
        for stage in ["scan", "audit"]:
            cuts, report = self.run_review(stage)
            self.assertEqual(
                [(c["start"], c["end"]) for c in cuts], [(130, 150), (550, 670)]
            )
            self.assertEqual(report["paragraphs"]["applied"], 0)

    def test_require_full_coverage_and_real_quotes(self):
        for changes in [
            {"coverage": "partial"},
            {"unique": "第一遍才有的参数"},
            {"before": "原文没有这句话"},
            {"after": "我们创建一个相册"},
            {"action": "unsure"},
            {"startId": 55},
        ]:
            self.assertIsNone(
                paragraph.candidate(
                    self.groups[0], {**self.decision, **changes}, self.plan, self.wave
                )
            )
        with self.assertRaises(ValueError):
            paragraph.propose(self.plan, self.wave, self.groups, {"decisions": []})

    def test_existing_manual_cut_and_source_boundary_are_protected(self):
        self.plan["cuts"].insert(
            1,
            {
                "start": 280,
                "end": 289,
                "editId": "manual",
                "enabled": True,
                "kind": "手动剪切",
                "review": False,
            },
        )
        out, backups = paragraph.propose(
            self.plan, self.wave, self.groups, {"decisions": [self.decision]}
        )
        self.assertEqual(out, self.plan)
        self.assertFalse(backups)
        self.plan["parts"] = [{"at": 0}, {"at": 300}]
        self.assertFalse(
            paragraph.candidate(self.groups[0], self.decision, self.plan, self.wave)
        )
