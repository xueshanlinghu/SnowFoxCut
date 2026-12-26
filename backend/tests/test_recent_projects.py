"""Opening a preview updates recency without writing the edit or the source."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from snowfoxcut import server
from snowfoxcut.library import save


class RecentProjects(unittest.TestCase):
    def test_open_then_edit(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(server, "JOBS", Path(tmp)),
        ):
            older = Path(tmp) / "a" / "edit.json"
            newer = Path(tmp) / "b" / "edit.json"
            for index, path in enumerate((older, newer), 1):
                save(path, {"revision": index})
                os.utime(path, (index, index))
            self.assertEqual(server.plans(), [newer, older])
            opened = older.with_name("last-opened")
            opened.touch()
            os.utime(opened, (3, 3))
            self.assertEqual(server.plans(), [older, newer])
            self.assertEqual(older.stat().st_mtime, 1)
            os.utime(newer, (4, 4))
            self.assertEqual(server.plans(), [newer, older])
