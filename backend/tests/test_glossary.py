import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from snowfoxcut import asr, glossary, settings


class Terminology(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(settings, "FILE", self.root / "prefs.json"))
        self.entries = glossary.validate(
            [
                {"term": "PhotoBook", "aliases": ["Photo Book", "photo book"]},
                {"term": "Photo"},
            ]
        )

    def test_recommended_and_local_persistence(self):
        config = settings.read()
        self.assertEqual(config["transcriber"], "qwen-large")
        config = settings.update({**config, "glossary": self.entries})
        self.assertEqual(config, settings.read())
        self.assertEqual(config["glossary"][0]["aliases"], ["Photo Book"])
        config.pop("glossary")
        self.assertEqual(settings.update(config)["glossary"], self.entries)

    def test_conflicts_and_identifier_boundaries(self):
        with self.assertRaises(ValueError):
            glossary.validate(
                [*self.entries, {"term": "Album", "aliases": ["photo  BOOK"]}]
            )
        correct = glossary.corrector(self.entries)
        self.assertEqual(
            correct("用photo book和photobook看photo，photo_1和xphoto"),
            "用PhotoBook和PhotoBook看Photo，photo_1和xphoto",
        )

    def test_hints_and_short_clip_spelling_preserve_timing(self):
        with (
            settings.using({**settings.read(), "glossary": self.entries}),
            patch.object(asr, "_decode", return_value="photo book") as recognize,
        ):
            self.assertEqual(asr.decode(range(64000), "text"), "PhotoBook")
            self.assertEqual(recognize.call_args.args[-1], "PhotoBook、Photo")
            recognize.return_value = [{"start": 0, "end": 1, "text": "photobook"}]
            self.assertEqual(
                asr.decode(range(16000)), [{"start": 0, "end": 1, "text": "PhotoBook"}]
            )
            self.assertEqual(recognize.call_args.args[-1], "")

    def test_cache_version_depends_on_spelling_and_aliases(self):
        def path(entries):
            return asr.transcript_path(
                self.root,
                {
                    "transcriber": "qwen-large",
                    "glossaryVersion": glossary.fingerprint(entries),
                },
            )

        self.assertEqual(path([]).name, "asr-qwen-large.json")
        self.assertNotEqual(path([]), path(self.entries))
        self.assertNotEqual(
            path(self.entries), path([dict(e, aliases=[]) for e in self.entries])
        )
