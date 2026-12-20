import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut.library import save
from snowfoxcut.render import camtasia
from snowfoxcut.review import merge, packet, review, trial_cut, validate
from snowfoxcut.server import accept_review, automatic, restore_review, reviews
from snowfoxcut.sources import split_intervals
from snowfoxcut.tasks import Task


def response(i, start=2, end=3, action="cut"):
    return {
        "id": i,
        "start": start,
        "end": end,
        "action": action,
        "kind": "重录",
        "before": "起头",
        "after": "第二遍",
        "reason": "完整覆盖",
    }


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch(
                "snowfoxcut.settings.read",
                return_value={
                    "active": "screen",
                    "custom": {},
                    "transcriber": "whisper",
                    "revision": 0,
                },
            )
        )
        self.plan = {
            "name": "test",
            "revision": 4,
            "frames": 300,
            "fps": 30,
            "cuts": [
                {
                    "start": 60,
                    "end": 90,
                    "kind": "重录",
                    "enabled": True,
                    "review": False,
                }
            ],
        }
        self.db = np.full(1000, -80)
        self.result = {"summary": "检查", "decisions": [response(1)], "additions": []}

    def test_text_only(self):
        self.plan["source"] = "private/not-shared.trec"
        marker = "placeholder" * 2
        rows = [{"window": 0, "start": 0, "end": 1, "text": f"api_key=sk-{marker}"}]
        blob = json.dumps(packet(self.plan, rows, self.db, "scan"))
        self.assertNotIn(marker, blob)
        self.assertIn("已遮盖", json.loads(blob)["rows"][0][3])
        self.assertNotIn("not-shared", blob)

    def test_reject_missing_duplicate_and_oob(self):
        for decisions in ([], [response(1), response(1)], [response(1, end=80)]):
            with self.assertRaises(ValueError):
                validate({**self.result, "decisions": decisions}, self.plan)

    def test_new_ranges_stay_pending_during_scan(self):
        self.result["additions"] = [response(0, 5, 6)]
        result, flags = merge(self.plan, self.result, self.db)
        self.assertFalse(flags)
        self.assertFalse(result["cuts"][1]["enabled"])
        self.assertTrue(result["cuts"][1]["review"])
        self.assertEqual(len(self.plan["cuts"]), 1)

    def test_overlap_never_auto_cut(self):
        self.result["additions"] = [response(0, 1, 4)]
        result, flags = merge(self.plan, self.result, self.db)
        self.assertEqual(len(flags), 1)
        self.assertFalse(result["cuts"][0]["enabled"])

    def test_recheck_same_bounds_keeps_end(self):
        self.result["decisions"] = [response(1, 2, 3, "replace")]
        result, _ = merge(self.plan, self.result, self.db)
        self.assertEqual(result["cuts"][0]["end"], 90)

    def test_review_does_not_mutate_and_rejects_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            save(folder / "edit.json", self.plan)
            save(folder / "wave.json", self.db.tolist())
            save(
                folder / "asr.json",
                [{"window": 0, "start": 0, "end": 1, "text": "你好"}],
            )

            def fake(data, _):
                if data["stage"] == "join":
                    return {
                        "decisions": [
                            {"id": 1, "verdict": "redundant", "reason": "通过"}
                        ]
                    }
                self.assertEqual(len(data["rows"]), 1)
                return self.result

            messages = []
            (folder / "source.mp4").touch()
            with (
                patch("snowfoxcut.join.pcm", return_value=np.ones(160000)),
                patch("snowfoxcut.join.transcribe_clip", return_value="口播"),
            ):
                review(folder, self.plan, messages.append, fake)
            self.assertEqual(len(messages), 3)
            self.assertEqual(json.loads((folder / "edit.json").read_bytes()), self.plan)
            with self.assertRaises(ValueError):
                accept_review(folder, self.plan, {"state": "ready", "revision": 3})

    def test_order_across_sources(self):
        parts = [{"src": 2, "at": 0, "frames": 90}, {"src": 1, "at": 90, "frames": 60}]
        result = list(split_intervals(parts, [(20, 110), (130, 150)]))
        self.assertEqual(
            [(p["src"], a, b) for p, a, b in result],
            [(2, 20, 90), (1, 0, 20), (1, 40, 60)],
        )
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            clips = []
            for part in parts:
                f = folder / (str(part["src"]) + ".trec")
                f.write_bytes(b"x")
                part["path"] = str(f)
                clips.append({k: {"src": part["src"]} for k in ("video", "audio")})
            doc = {
                "editRate": 30000,
                "metadata": {},
                "sourceBin": [{"id": 1}, {"id": 2}],
                "timeline": {
                    "sceneTrack": {
                        "scenes": [{"csml": {"tracks": [{"medias": clips}]}}]
                    }
                },
            }
            template = folder / "recording.tscproj"
            save(template, doc)
            out = folder / "out"
            out.mkdir()
            camtasia(
                {
                    "template": str(template),
                    "parts": parts,
                    "frames": 150,
                    "fps": 30,
                    "cuts": [{"start": 80, "end": 110, "enabled": True}],
                },
                out,
            )
            edited = json.loads((out / template.name / template.name).read_bytes())
            result = edited["timeline"]["sceneTrack"]["scenes"][0]["csml"]["tracks"][0][
                "medias"
            ]
            self.assertEqual(
                [
                    (
                        c["audio"]["src"],
                        c["video"]["src"],
                        c["mediaStart"],
                        c["duration"],
                    )
                    for c in result
                ],
                [(2, 2, 0, 80000), (1, 1, 20000, 40000)],
            )

    def test_automatic_actions_are_not_click_gated(self):
        self.plan["cuts"][0].update(enabled=False, review=True)
        for action in ["cut", "replace", "review", "keep"]:
            self.result["decisions"] = [response(1, action=action)]
            result, blocked = merge(self.plan, self.result, self.db)
            applied = trial_cut(result, blocked)
            c = applied["cuts"][0]
            self.assertEqual(c["enabled"], action != "keep")
            self.assertEqual(c["listen"], action == "review")
            self.assertFalse(c["review"])

    def test_safe_addition_and_overlap(self):
        self.result["additions"] = [response(0, 5, 6), response(0, 1, 4)]
        result, blocked = merge(self.plan, self.result, self.db)
        kept, added = trial_cut(result, blocked)["cuts"]
        self.assertFalse(kept["enabled"])
        self.assertTrue(added["enabled"])
        self.assertTrue(kept["listen"] and added["listen"])

    def test_automatic_apply_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            job = folder.name
            self.plan["version"] = "test-source"
            save(folder / "edit.json", self.plan)
            save(folder / "initial.json", self.plan)
            changed = {
                **self.plan,
                "cuts": [{**self.plan["cuts"][0], "enabled": False}],
            }
            run = "20000101-000000-000001"
            try:
                with patch(
                    "snowfoxcut.operations.review", return_value=(changed, {"run": run})
                ):
                    task = Task("edit", job)
                    task.execute(
                        lambda t: automatic(
                            job,
                            folder,
                            json.loads((folder / "edit.json").read_bytes()),
                            t,
                            False,
                        )
                    )
                    self.assertEqual(task.snapshot()["state"], "done")
                self.assertEqual(reviews[job]["state"], "applied")
                trial = json.loads((folder / "edit.json").read_bytes())
                self.assertEqual(trial["revision"], 5)
                self.assertEqual(trial["cuts"], changed["cuts"])
                restore_review(folder, trial, run)
                old = json.loads((folder / "edit.json").read_bytes())
                self.assertEqual(old["revision"], 6)
                self.assertEqual(old["cuts"], self.plan["cuts"])
            finally:
                reviews.pop(job, None)

    def test_racing_changes_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            job = folder.name
            save(folder / "edit.json", {**self.plan, "revision": 5})
            try:
                with patch(
                    "snowfoxcut.operations.review",
                    return_value=(self.plan, {"run": "stale"}),
                ):
                    task = Task("edit", job)
                    task.execute(lambda t: automatic(job, folder, self.plan, t, False))
                self.assertEqual(task.snapshot()["state"], "failed")
                self.assertIn("其他窗口", task.snapshot()["error"])
                self.assertEqual(
                    json.loads((folder / "edit.json").read_bytes())["revision"], 5
                )
            finally:
                reviews.pop(job, None)
