# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Regressions found in a real-Drive log (Dec 2026)."""
import dataclasses, sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_engine import Env


class HeldListLogging(unittest.TestCase):
    def test_same_held_set_is_logged_once_not_every_pass(self):
        e = Env(propagate_deletes=False); self.addCleanup(e.cleanup)
        for n in "abc": e.w(n, n)
        e.sync()
        for n in "abc": (e.root / n).unlink()
        with self.assertLogs("cleardrive", level="WARNING") as first:
            self.assertEqual(e.sync().get("held"), 3)
        self.assertEqual(sum("PENDING DELETE" in m for m in first.output), 3)
        with self.assertNoLogs("cleardrive", level="WARNING"):             # 2nd pass: same set, stays quiet
            self.assertEqual(e.sync().get("held"), 3)
        e.w("d", "d"); e.sync(); (e.root / "d").unlink()                   # the held set changes -> listed again
        with self.assertLogs("cleardrive", level="WARNING") as third:
            e.sync()
        self.assertTrue(any("PENDING DELETE" in m for m in third.output))

    def test_dry_run_always_lists(self):
        e = Env(propagate_deletes=False); self.addCleanup(e.cleanup)
        e.w("a", "a"); e.sync(); (e.root / "a").unlink(); e.sync()
        with self.assertLogs("cleardrive", level="WARNING") as cm:
            e.sync(dry_run=True)
        self.assertTrue(any("PENDING DELETE" in m for m in cm.output))


class VerifyRemote(unittest.TestCase):
    def drift(self, e, **changes):
        orig = e.drive.get_item
        def get_item(ident):
            it = orig(ident)
            return dataclasses.replace(it, **changes) if it else it
        return patch.object(e.drive, "get_item", get_item)

    def test_harmless_metadata_drift_does_not_block_a_trash(self):
        e = Env(); self.addCleanup(e.cleanup)
        e.w("gone.txt", "x"); e.w("keep.txt", "y"); e.sync(); (e.root / "gone.txt").unlink()
        with self.drift(e, version="999", modified="2030-01-01T00:00:00.000Z", size=12345):
            s = e.sync()
        self.assertFalse(s.get("errors")); self.assertIsNone(e.drive.find("gone.txt"))

    def test_changed_content_still_blocks(self):
        e = Env(); self.addCleanup(e.cleanup)
        e.w("gone.txt", "x"); e.sync(); (e.root / "gone.txt").unlink()
        with self.drift(e, md5="0" * 32):
            s = e.sync()
        self.assertEqual(s.get("errors"), 1)
        self.assertEqual(e.drive.read("gone.txt"), b"x")                   # not trashed

    def test_item_trashed_meanwhile_gives_clear_error(self):
        e = Env(); self.addCleanup(e.cleanup)
        e.w("gone.txt", "x"); e.sync(); (e.root / "gone.txt").unlink()
        with patch.object(e.drive, "get_item", lambda ident: None), self.assertLogs("cleardrive", level="ERROR") as cm:
            e.sync()
        self.assertTrue(any("removed or trashed" in m for m in cm.output))


if __name__ == "__main__":
    unittest.main()
