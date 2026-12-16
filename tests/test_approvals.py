# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
import hashlib, sqlite3, sys, threading, unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_engine import Env
from cleardrive import approvals, cli, locations
from cleardrive.config import Config
from cleardrive.engine import Engine, SyncError, SCHEMA_VERSION


def held(e):
    return {i["path"]: i for i in approvals.read_held(e.paths)}


class PerItemApproval(unittest.TestCase):
    def test_default_hold_then_approve_one_file(self):
        e = Env(propagate_deletes=False); self.addCleanup(e.cleanup)
        e.w("a.txt", "a"); e.w("b.txt", "b"); e.sync()
        (e.root / "a.txt").unlink(); (e.root / "b.txt").unlink()
        s = e.sync()
        self.assertEqual(s.get("held"), 2)
        self.assertEqual(set(held(e)), {"a.txt", "b.txt"})
        self.assertEqual(e.drive.read("a.txt"), b"a")                      # nothing deleted yet
        approvals.decide(e.paths, [held(e)["a.txt"]], approvals.APPROVE)
        s = e.sync()
        self.assertIsNone(e.drive.find("a.txt"))                           # approved one is trashed
        self.assertEqual(e.drive.read("b.txt"), b"b")                      # the other is still held
        self.assertEqual(s.get("held"), 1); self.assertEqual(set(held(e)), {"b.txt"})
        self.assertEqual(approvals.load_decisions(e.paths), {})            # used approval is pruned

    def test_keep_restores_locally_deleted_file(self):
        e = Env(propagate_deletes=False); self.addCleanup(e.cleanup)
        e.w("a.txt", "precious"); e.sync(); (e.root / "a.txt").unlink(); e.sync()
        approvals.decide(e.paths, [held(e)["a.txt"]], approvals.REJECT)
        e.sync()
        self.assertEqual(e.r("a.txt"), b"precious"); self.assertEqual(e.drive.read("a.txt"), b"precious")
        self.assertEqual(approvals.read_held(e.paths), [])
        s = e.sync(); self.assertFalse(s.get("held"))

    def test_keep_a_file_deleted_on_drive_reuploads_it(self):
        e = Env(propagate_deletes=False); self.addCleanup(e.cleanup)
        e.drive.put("f.txt", b"mine"); e.sync(); e.drive.remove("f.txt")
        s = e.sync(); self.assertEqual(s.get("held"), 1)
        approvals.decide(e.paths, [held(e)["f.txt"]], approvals.REJECT)
        e.sync(); e.sync()
        self.assertEqual(e.r("f.txt"), b"mine"); self.assertEqual(e.drive.read("f.txt"), b"mine")

    def test_approve_deletion_that_happened_on_drive(self):
        e = Env(propagate_deletes=False); self.addCleanup(e.cleanup)
        e.drive.put("f.txt", b"x"); e.sync(); e.drive.remove("f.txt"); e.sync()
        approvals.decide(e.paths, [held(e)["f.txt"]], approvals.APPROVE)
        e.sync()
        self.assertFalse((e.root / "f.txt").exists())
        self.assertEqual(len(list(e.paths.trash.rglob("f.txt"))), 1)       # recoverable

    def test_mass_delete_guard_lets_individually_approved_items_through(self):
        e = Env(); self.addCleanup(e.cleanup)
        for i in range(20): e.w(f"f{i}.txt", str(i))
        e.sync()
        for i in range(8): (e.root / f"f{i}.txt").unlink()
        s = e.sync(); self.assertEqual(s.get("held"), 8)
        approvals.decide(e.paths, [held(e)[f"f{i}.txt"] for i in range(3)], approvals.APPROVE)
        s = e.sync()
        self.assertEqual(s.get("deleted"), 3); self.assertEqual(s.get("held"), 5)
        self.assertEqual(len([v for v in e.drive.tree().values() if v is not None]), 17)

    def test_stale_decision_is_pruned_and_never_applies_to_a_different_file(self):
        e = Env(propagate_deletes=False); self.addCleanup(e.cleanup)
        e.w("a.txt", "1"); e.sync(); (e.root / "a.txt").unlink(); e.sync()
        approvals.decide(e.paths, [held(e)["a.txt"]], approvals.APPROVE)
        e.w("a.txt", "1")                                                  # file is back as it was: deletion no longer planned
        e.sync()
        self.assertEqual(approvals.load_decisions(e.paths), {})
        self.assertEqual(e.drive.read("a.txt"), b"1")                      # and was not deleted

    def test_dry_run_writes_nothing(self):
        e = Env(propagate_deletes=False); self.addCleanup(e.cleanup)
        e.w("a.txt", "1"); e.sync(); (e.root / "a.txt").unlink()
        e.sync(dry_run=True)
        self.assertEqual(approvals.read_held(e.paths), [])

    def test_cli_pending_approve_keep(self):
        e = Env(propagate_deletes=False); self.addCleanup(e.cleanup)
        e.w("a.txt", "a"); e.w("b.txt", "b"); e.sync()
        (e.root / "a.txt").unlink(); (e.root / "b.txt").unlink(); e.sync()
        self.assertEqual(cli.cmd_pending(Namespace(), e.paths), 0)
        cli.cmd_approve(Namespace(paths=["a.txt"], all=False), e.paths)
        cli.cmd_keep(Namespace(paths=["b.txt"], all=False), e.paths)
        with self.assertRaises(ValueError): cli.cmd_approve(Namespace(paths=["nope"], all=False), e.paths)
        with self.assertRaises(ValueError): cli.cmd_approve(Namespace(paths=[], all=False), e.paths)
        e.sync()
        self.assertIsNone(e.drive.find("a.txt")); self.assertEqual(e.r("b.txt"), b"b")


class SchemaVersion(unittest.TestCase):
    def test_version_recorded_and_newer_database_refused(self):
        e = Env(); self.addCleanup(e.cleanup)
        e.w("a", "a"); e.sync()
        db = sqlite3.connect(e.paths.db)
        self.assertEqual(db.execute("select v from meta where k='schema_version'").fetchone()[0], str(SCHEMA_VERSION))
        db.execute("update meta set v=? where k='schema_version'", (str(SCHEMA_VERSION + 1),)); db.commit(); db.close()
        with self.assertRaises(SyncError) as cm: e.sync()
        self.assertIn("newer TuxSync", str(cm.exception))
        self.assertEqual(e.drive.read("a"), b"a")


class BackupPerformance(unittest.TestCase):
    def test_no_full_listing_and_no_rehash_of_unchanged_files(self):
        e = Env(); self.addCleanup(e.cleanup)
        ext = e.tmp / "external"; ext.mkdir()
        for i in range(5): (ext / f"f{i}").write_text("x" * 100 + str(i))
        cfg = Config(root=str(e.root)); entry = locations.add_location(cfg, ext)
        e.sync()                                                           # builds the Drive mirror (one full listing)
        listed = e.drive.calls["list_all"]
        stop = threading.Event()
        calls = {"n": 0}
        real = hashlib.md5
        def counting(*a, **k):
            calls["n"] += 1
            return real(*a, **k)
        class CountingHashlib:                                             # only affects the locations module
            md5 = staticmethod(counting)
        with patch.object(locations, "hashlib", CountingHashlib):
            self.assertIn("uploaded=5", locations.backup(entry, e.drive, stop, e.paths))
            first = calls["n"]
            e.sync()                                                       # change feed brings in the backup items
            self.assertIn("uploaded=0", locations.backup(entry, e.drive, stop, e.paths))
            self.assertEqual(calls["n"], first, "unchanged files must not be hashed again")
            (ext / "f0").write_text("changed content")
            self.assertIn("uploaded=1", locations.backup(entry, e.drive, stop, e.paths))
            self.assertEqual(calls["n"], first + 1, "only the changed file is hashed")
        self.assertEqual(e.drive.calls["list_all"], listed, "backup must not list the whole Drive")


if __name__ == "__main__":
    unittest.main()
