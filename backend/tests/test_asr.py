import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from snowfoxcut import asr, environment, settings, workspace
from snowfoxcut.library import save
from snowfoxcut.tasks import Task


class SpeechModels(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.enterContext(
            patch.object(settings, "FILE", self.folder / "preferences.json")
        )
        self.enterContext(
            patch.object(environment, "cache_root", return_value=self.folder)
        )

    def test_legacy_settings_and_unknown_or_uninstalled_model(self):
        old = settings.read()
        old.pop("transcriber")
        save(settings.FILE, old)
        self.assertEqual(settings.read()["transcriber"], "whisper")
        for name in ("../../weights", "qwen-small", [], None):
            with self.assertRaises(ValueError):
                settings.update({**old, "transcriber": name})
        self.assertEqual(settings.read()["revision"], 0)

    def test_sharded_weights_need_complete_aligner_and_tokenizer(self):
        def repo(name, shards):
            d = (
                self.folder
                / ("models--" + name.replace("/", "--"))
                / "snapshots"
                / "local"
            )
            save(d / "config.json", {"model_type": "qwen3_asr"})
            for f in ("merges.txt", "tokenizer_config.json", "vocab.json"):
                (d / f).write_text("{}")
            header = json.dumps({"w": {"data_offsets": [0, 8]}}).encode()
            for f in shards:
                (d / f).write_bytes(
                    len(header).to_bytes(8, "little") + header + bytes(8)
                )
            if len(shards) > 1:
                save(
                    d / "model.safetensors.index.json",
                    {"weight_map": dict(enumerate(shards))},
                )
            return d

        primary = repo(
            environment.MODELS["qwen-large"], ["a.safetensors", "b.safetensors"]
        )
        self.assertFalse(environment.catalog()["qwen-large"]["installed"])
        repo(environment.ALIGNER, ["model.safetensors"])
        self.assertTrue(environment.catalog()["qwen-large"]["installed"])
        (primary / "a.safetensors").write_bytes(b"truncated")
        self.assertFalse(environment.catalog()["qwen-large"]["installed"])

    def test_switch_does_not_overwrite_original_transcript_or_locked_cut(self):
        original = [{"text": "原来的内容"}]
        save(self.folder / "asr.json", original)
        locked = {
            "kind": "手动剪切",
            "start": 25,
            "end": 36,
            "enabled": True,
            "locked": True,
        }
        plan = {"frames": 120, "fps": 30, "cuts": [locked], "analyzed": True}
        with (
            settings.using({**settings.read(), "transcriber": "qwen-small"}),
            patch.object(workspace, "pcm", return_value=np.ones(64000)),
            patch.object(
                workspace, "transcribe", return_value=[{"text": "新的内容"}]
            ) as decode,
            patch.object(workspace, "detect", return_value=[]),
        ):
            new = workspace.prepare_review(self.folder, plan, Task("edit"))
            workspace.prepare_review(self.folder, new, Task("edit"))
            decode.assert_called_once()
        self.assertEqual(new["cuts"], [locked])
        self.assertEqual(
            json.loads(asr.transcript_path(self.folder, plan).read_bytes()), original
        )
        self.assertEqual(
            json.loads(asr.transcript_path(self.folder, new).read_bytes())[0]["text"],
            "新的内容",
        )

    def test_aligned_characters_are_grouped_without_losing_punctuation(self):
        tokens = [
            {"start": s, "end": s + 0.12, "text": word}
            for s, word in [
                (0, "你"),
                (0.15, "好"),
                (0.3, "AI"),
                (0.85, "再"),
                (1, "见"),
            ]
        ]
        rows = asr._phrases("你好，AI 再见。", tokens)
        self.assertEqual([r["text"] for r in rows], ["你好，", "AI", "再见。"])
        self.assertEqual(rows[-1]["start"], 0.85)
