"""Upstream 0.7.7 scan rules ported onto the fork's scoped walker.

Hidden directories (Syncthing's .stversions, app metadata) are never walked,
and files modified after ``settled_before`` wait for the next scan because
they may still be copying in.
"""
import os
import tempfile
import time
import unittest
from pathlib import Path

from app.tasks.scan import _walk_media_candidates


class ScanSettleAndHiddenDirTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def walk(self, settled_before=None) -> set[str]:
        return {
            p.relative_to(self.root).as_posix()
            for p in _walk_media_candidates(
                [self.root], frozenset({".jpg"}), skip_thumbnails=False,
                settled_before=settled_before,
            )
        }

    def test_hidden_directories_are_not_walked(self) -> None:
        (self.root / ".stversions").mkdir()
        (self.root / ".stversions" / "old.jpg").touch()
        (self.root / "album").mkdir()
        (self.root / "album" / "kept.jpg").touch()
        self.assertEqual(self.walk(), {"album/kept.jpg"})

    def test_recently_modified_files_wait_for_the_next_scan(self) -> None:
        settled, copying = self.root / "settled.jpg", self.root / "copying.jpg"
        settled.touch()
        copying.touch()
        now = time.time()
        os.utime(settled, (now - 600, now - 600))
        self.assertEqual(self.walk(settled_before=now - 60), {"settled.jpg"})
        self.assertEqual(self.walk(), {"settled.jpg", "copying.jpg"})


if __name__ == "__main__":
    unittest.main()
