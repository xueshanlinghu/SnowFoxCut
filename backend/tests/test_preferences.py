"""Public synthetic fixtures for settings, protection and the Codex boundary."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut import (
    codex,
    environment,
    selection,
    settings,
    usage,
    workspace,
)
from snowfoxcut import review as reviewer
from snowfoxcut.detect import detect
from snowfoxcut.library import save
from snowfoxcut.protection import ensure_preserved, load_plan, locked
from snowfoxcut.review import merge, review
from snowfoxcut.server import apply, validated_cuts
from snowfoxcut.tasks import Task


class TempSettings(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.enterContext(
            patch.object(settings, "FILE", self.folder / "preferences.json")
        )

    def test_defaults_and_all_presets(self):
        self.assertEqual(settings.values()["pause"], 0.82)
        for preset in settings.PRESETS:
            config = settings.update({**settings.read(), "active": preset})
            self.assertEqual(config, settings.read())
            self.assertEqual(
                settings.values(), settings.validate_values(settings.PRESETS[preset])
            )
        self.assertEqual(settings.values()["restart"], 2.5)

    def test_stale_write_and_task_snapshot(self):
        old = settings.read()
        profile = {**settings.BASE, "sentence": 0.8}
        with settings.using(old):
            new = settings.update(
                {**old, "custom": {"访谈": profile}, "active": "访谈"}
            )
            self.assertEqual(settings.values(), settings.BASE)
            with self.assertRaises(ValueError):
                settings.update(old)
        self.assertEqual(settings.values(), profile)
        self.assertEqual(
            settings.update({**new, "active": "screen", "custom": {}})["custom"], {}
        )

    def test_reject_invalid_profile_and_agent(self):
        for k, v in [
            ("pause", 0.821),
            ("restart", True),
            ("clause", 0),
            ("priority", 4.5),
            ("audition", 30),
            ("retake_extra_frames", -1),
        ]:
            with self.subTest(k=k), self.assertRaises(ValueError):
                settings.update(
                    {**settings.read(), "custom": {"x": {**settings.BASE, k: v}}}
                )
        for extra in (
            {"provider": "unsupported"},
            {"model": "--other"},
            {"model": "a/b"},
            {"effort": "invalid"},
        ):
            with self.assertRaises(ValueError):
                settings.validate_agent({**settings.AGENT, **extra})
        self.assertFalse(settings.FILE.exists())

    def test_detection_threshold_is_consumed(self):
        audio = np.full(64000, 0.15)
        audio[16000:32000] = 0
        self.assertTrue(detect(audio, [], [], 30, 120))
        with settings.using({**settings.read(), "active": "interview"}):
            self.assertFalse(detect(audio, [], [], 30, 120))

    def test_changed_preset_recalculates_only_unprotected(self):
        save(self.folder / "asr.json", [{"text": "语音"}])
        pin = {"start": 50, "end": 70, "locked": True, "enabled": False}
        plan = {
            "cuts": [pin, {"start": 90, "end": 109}],
            "frames": 150,
            "fps": 30,
            "analyzed": True,
        }
        with (
            settings.using({**settings.read(), "active": "speech"}),
            patch.object(workspace, "pcm", return_value=np.ones(80000)),
            patch.object(
                workspace,
                "detect",
                return_value=[{"start": 45, "end": 78}, {"start": 81, "end": 97}],
            ),
        ):
            out = workspace.prepare_review(self.folder, plan, Task("edit"))
        self.assertEqual(out["cuts"], [pin, {"start": 81, "end": 97}])

    def test_cli_configuration_and_login(self):
        result = subprocess.CompletedProcess(
            [], 0, '{"type":"turn.completed","usage":{"input_tokens":1}}\n', ""
        )
        with (
            patch.object(codex, "connection", return_value=("codex", {})),
            patch.object(codex, "run_agent", return_value=result) as runner,
        ):
            codex.invoke(
                {**settings.AGENT, "model": "test-model", "effort": "high"},
                "ping",
                self.folder / "schema.json",
            )
            args = runner.call_args.args[1]
            self.assertEqual(args[args.index("--model") + 1], "test-model")
            self.assertIn('model_reasoning_effort="high"', args)
            self.assertIn("read-only", args)
            self.assertEqual(runner.call_args.kwargs["input"], "ping")
            codex.invoke(settings.AGENT, "ping", self.folder / "schema.json")
            self.assertNotIn("--model", runner.call_args.args[1])

    def test_usage_excludes_unrelated_files(self):
        for p in [
            "reviews/a/scan-run.json",
            "selections/b/join-run.json",
            "other/c/xx-run.json",
        ]:
            save(
                self.folder / p,
                {
                    "usage": {
                        "input_tokens": 123,
                        "cached_input_tokens": 100,
                        "output_tokens": 5,
                    }
                },
            )
        save(self.folder / "reviews/a/audit-run.json", {"usage": None})
        self.assertEqual(
            usage.totals(self.folder),
            {"calls": 3, "input": 246, "cached": 200, "output": 10, "unknown": 1},
        )

    def test_model_health_rejects_truncation(self):
        p = (
            self.folder
            / ("models--" + environment.MODEL.replace("/", "--"))
            / "snapshots"
            / "local"
        )
        save(p / "config.json", {"n_audio_ctx": 1})
        header = json.dumps({"sample": {"data_offsets": [0, 8]}}).encode()
        f = p / "weights.safetensors"
        f.write_bytes(len(header).to_bytes(8, "little") + header)
        with patch.object(environment, "cache_root", return_value=self.folder):
            self.assertIsNone(environment.find_model())
            f.write_bytes(f.read_bytes() + bytes(8))
            self.assertEqual(environment.require_model(), p)

    def test_legacy_restore_survives_unanimous_agent_and_overlap(self):
        cut = {"kind": "重复", "start": 60, "end": 90, "enabled": True, "review": False}
        plan = {
            "version": "source",
            "revision": 0,
            "fps": 30,
            "frames": 300,
            "cuts": [cut],
        }
        save(self.folder / "initial.json", plan)
        plan["cuts"] = [{**cut, "enabled": False}]
        save(self.folder / "edit.json", plan)
        save(self.folder / "wave.json", [-70] * 1000)
        save(
            self.folder / "asr.json",
            [{"window": 0, "start": 0, "end": 1, "text": "天气"}],
        )
        current = load_plan(self.folder)
        self.assertTrue(locked(current["cuts"][0]))
        self.assertNotIn(
            "locked", json.loads((self.folder / "edit.json").read_bytes())["cuts"][0]
        )
        item = {
            "id": 1,
            "action": "cut",
            "kind": "重复",
            "start": 2,
            "end": 3,
            "before": "天气",
            "after": "天气",
            "reason": "重复",
        }
        decision = {"decisions": [item], "additions": [], "summary": "已核对"}

        def judge(packet, _):
            self.assertTrue(packet["candidates"][0]["locked"])
            return {**decision, "additions": [{**item, "id": 0, "start": 1, "end": 4}]}

        out, _ = review(self.folder, current, lambda msg: None, judge)
        self.assertEqual(current["cuts"], out["cuts"])
        apply(
            current,
            {"revision": 0, "cuts": [{**cut, "enabled": False, "locked": False}]},
        )
        save(self.folder / "edit.json", current)
        updated, _ = merge(load_plan(self.folder), decision, np.full(1000, -70))
        self.assertTrue(updated["cuts"][0]["enabled"])

    def test_final_guard_and_explicit_unlock(self):
        c = {
            "kind": "停顿",
            "start": 60,
            "end": 90,
            "enabled": True,
            "review": False,
            "editId": "user",
        }
        self.assertTrue(locked(c))
        self.assertFalse(locked({**c, "locked": False}))
        with self.assertRaises(ValueError):
            validated_cuts([{**c, "locked": "true"}], 300)
        for changed in (
            [],
            [{**c, "start": 58}],
            [{**c, "enabled": False}],
            [c, {"start": 50, "end": 75}],
        ):
            with self.assertRaises(ValueError):
                ensure_preserved([c], changed)

    def test_local_review_cannot_change_locked_speech(self):
        cut = {"start": 32, "end": 55, "enabled": False, "locked": True}
        plan = {"fps": 30, "cuts": [cut], "frames": 240}
        packet = {"fps": 30, "types": ["长停顿"], "segments": [{"bounds": [0, 150]}]}
        result = {
            "cuts": [
                {
                    "kind": "长停顿",
                    "confirmed": True,
                    "start": 30,
                    "end": 60,
                    "reason": "静音",
                    "before": "",
                    "after": "",
                }
            ]
        }
        wave = np.full(800, -70)
        self.assertEqual(selection.resolve(plan, packet, result, wave), [])
        cut["locked"] = False
        self.assertEqual(len(selection.resolve(plan, packet, result, wave)), 1)

    def test_agent_errors_leave_settings_and_cuts_untouched(self):
        old = settings.read()
        config = {**old["agent"], "model": "test-model", "effort": "high"}
        proc = subprocess.CompletedProcess([], 1, "", "")
        with patch.object(
            codex, "invoke", return_value=(proc, None, None, [])
        ) as invoke:
            with self.assertRaises(ValueError):
                codex.test(config)
            self.assertNotIn("rows", invoke.call_args.args[1])
            with (
                settings.using({**old, "agent": config}),
                self.assertRaises(ValueError),
            ):
                reviewer.cli_call({"stage": "scan"}, self.folder)
            self.assertEqual(invoke.call_args.args[0], config)
        self.assertEqual(old, settings.read())
        self.assertFalse((self.folder / "edit.json").exists())

    def test_download_requires_a_complete_model(self):
        from contextlib import contextmanager

        @contextmanager
        def fake_process(cmd, **kw):
            self.assertIn(environment.MODEL, cmd)
            self.assertIn("install", cmd)
            yield type("Fake", (), {"wait": lambda _: 0})()

        task = Task("download")
        with (
            patch.object(task, "process", fake_process),
            patch.object(environment, "find_model", return_value=None),
        ):
            task.execute(environment.download)
        self.assertEqual(task.snapshot()["state"], "failed")

    def test_review_requires_consent_and_current_preset(self):
        valid = {"confirmed": True, "settingsRevision": 0, "preset": "speech"}
        for invalid in (
            {},
            {"confirmed": False},
            {"confirmed": 1},
            {"preset": "removed"},
            {"settingsRevision": 3},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                settings.confirmed_review({**valid, **invalid} if invalid else {})
        self.assertFalse(settings.FILE.exists())

    def test_temporary_choice_is_frozen_without_overwriting_the_default(self):
        saved = settings.update(
            {
                **settings.read(),
                "active": "demo",
                "custom": {"访谈 A": {**settings.BASE, "sentence": 1.2}},
            }
        )
        request = {
            "confirmed": True,
            "settingsRevision": saved["revision"],
            "preset": "访谈 A",
        }
        snapshot = settings.confirmed_review(request)
        self.assertEqual(settings.read(), saved)
        with settings.using(snapshot):
            self.assertEqual(settings.detection()["sentence"], 1.2)
            settings.update({**saved, "custom": {}})
            self.assertEqual(settings.detection()["sentence"], 1.2)
        self.assertEqual(settings.current()["active"], "demo")
        with self.assertRaisesRegex(ValueError, "更新"):
            settings.confirmed_review(request)
