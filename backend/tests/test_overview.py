import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from snowfoxcut import filmstrip


class OverviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.plan = {"frames": 300, "fps": 30}

    def test_visible_samples_are_cached_and_ordered(self):
        def sample(path, second):
            self.assertEqual(path, self.folder / "source.mp4")
            return Image.new("RGB", (176, 99), "green" if second else "red")

        with patch.object(filmstrip, "_sample", side_effect=sample) as read:
            f = filmstrip.overview(self.folder, self.plan, [[0, 1], [0, 0]])
            with Image.open(f) as image:
                self.assertGreater(image.getpixel((50, 50))[1], 100)
                self.assertGreater(image.getpixel((220, 50))[0], 200)
            self.assertEqual(
                filmstrip.overview(self.folder, self.plan, [[0, 1], [0, 0]]), f
            )
            self.assertEqual(read.call_count, 2)

    def test_invalid_tiles_are_rejected_before_decoding(self):
        for bad in [[], [[0, 3]], [[0, -1]], [[1, 0]], [[True, 0]], [[0, 0]] * 257]:
            with self.assertRaises(ValueError):
                filmstrip.overview(self.folder, self.plan, bad)

    def test_failure_does_not_publish_a_blank_sheet(self):
        with (
            patch.object(filmstrip, "_sample", side_effect=ValueError("read")),
            self.assertRaises(ValueError),
        ):
            filmstrip.overview(self.folder, self.plan, [[0, 1]])
        self.assertFalse(list(self.folder.glob("*.jpg")))
