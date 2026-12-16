# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cleardrive.config import Config, Paths
from cleardrive.engine import Engine, SyncError, MARKER
from fake_drive import FakeDrive


class Env:
    def __init__(self, **cfg):
        self.tmp = Path(tempfile.mkdtemp(prefix="cdtest-"))
        self.paths = Paths(self.tmp / "cfg", self.tmp / "data", self.tmp / "state")
        self.root = self.tmp / "Drive"
        self.cfg = Config(root=str(self.root), **({"mode": "two-way", "propagate_deletes": True} | cfg))
        self.drive = FakeDrive()

    def sync(self, **kw):
        return Engine(self.cfg, self.paths, self.drive).sync_once(**kw)

    def settle(self, n=3):
        """Sync until a pass changes nothing; return last stats."""
        for _ in range(n):
            s = self.sync()
            if not any(s.get(k) for k in ("uploaded", "downloaded", "moved", "deleted", "conflicts", "folders_created", "links")):
                return s
        raise AssertionError("did not converge: %s" % s)

    def w(self, rel, data):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())

    def r(self, rel):
        p = self.root / rel
        return p.read_bytes() if p.exists() else None

    def local(self):
        out = {}
        for base, dirs, files in os.walk(self.root):
            dirs[:] = [d for d in dirs if not d.startswith(".cleardrive")]
            for f in files:
                if f.startswith(".cleardrive"):
                    continue
                out[str((Path(base) / f).relative_to(self.root))] = (Path(base) / f).read_bytes()
        return out

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class Base(unittest.TestCase):
    def setUp(self, **cfg):
        self.e = Env(**cfg)
        self.addCleanup(self.e.cleanup)

    def assertConverged(self):
        remote = {k: v for k, v in self.e.drive.tree().items() if v is not None}
        self.assertEqual(self.e.local(), remote)


class TwoWay(Base):
    def test_initial_both_directions(self):
        self.e.w("local.txt", "L"); self.e.w("dir/sub/deep.txt", "D")
        self.e.drive.put("remote.txt", b"R"); self.e.drive.put("rdir/x.bin", b"X")
        self.e.settle()
        self.assertEqual(self.e.r("remote.txt"), b"R"); self.assertEqual(self.e.r("rdir/x.bin"), b"X")
        self.assertEqual(self.e.drive.read("local.txt"), b"L"); self.assertEqual(self.e.drive.read("dir/sub/deep.txt"), b"D")
        self.assertConverged()

    def test_idempotent_and_cheap(self):
        self.e.w("a.txt", "a"); self.e.drive.put("b.txt", b"b")
        self.e.settle()
        self.e.drive.calls.clear()
        s = self.e.sync()
        self.assertFalse(any(s.get(k) for k in ("uploaded", "downloaded", "deleted")))
        self.assertEqual(self.e.drive.calls["list_all"], 0)          # incremental via change feed
        self.assertEqual(self.e.drive.calls["upload_new"] + self.e.drive.calls["download"], 0)

    def test_edits_propagate(self):
        self.e.w("a.txt", "one"); self.e.drive.put("b.txt", b"one"); self.e.settle()
        self.e.w("a.txt", "two-local"); self.e.drive.put("b.txt", b"two-remote")
        self.e.settle()
        self.assertEqual(self.e.drive.read("a.txt"), b"two-local"); self.assertEqual(self.e.r("b.txt"), b"two-remote")

    def test_conflict_keeps_both(self):
        self.e.w("c.txt", "base"); self.e.settle()
        self.e.w("c.txt", "LOCAL edit"); self.e.drive.put("c.txt", b"REMOTE edit!")
        self.e.settle()
        self.assertEqual(self.e.r("c.txt"), b"REMOTE edit!")
        copies = [k for k in self.e.local() if "conflicted copy" in k]
        self.assertEqual(len(copies), 1)
        self.assertEqual(self.e.r(copies[0]), b"LOCAL edit")
        self.assertConverged()

    def test_identical_edits_are_not_conflicts(self):
        self.e.w("c.txt", "base"); self.e.settle()
        self.e.w("c.txt", "same!"); self.e.drive.put("c.txt", b"same!")
        s = self.e.settle()
        self.assertFalse([k for k in self.e.local() if "conflicted" in k])

    def test_local_delete_trashes_remote(self):
        self.e.w("gone.txt", "x"); self.e.w("keep.txt", "y"); self.e.settle()
        (self.e.root / "gone.txt").unlink()
        self.e.settle()
        self.assertIsNone(self.e.drive.find("gone.txt")); self.assertIsNotNone(self.e.drive.find("keep.txt"))

    def test_remote_delete_goes_to_local_trash(self):
        self.e.drive.put("gone.txt", b"payload"); self.e.settle()
        self.e.drive.remove("gone.txt")
        self.e.settle()
        self.assertFalse((self.e.root / "gone.txt").exists())
        kept = list(self.e.paths.trash.rglob("gone.txt"))
        self.assertEqual(len(kept), 1); self.assertEqual(kept[0].read_bytes(), b"payload")

    def test_remote_delete_but_local_edit_keeps_local(self):
        self.e.drive.put("f.txt", b"v1"); self.e.settle()
        self.e.drive.remove("f.txt"); self.e.w("f.txt", "my precious edit")
        self.e.settle()
        self.assertEqual(self.e.r("f.txt"), b"my precious edit"); self.assertEqual(self.e.drive.read("f.txt"), b"my precious edit")

    def test_local_delete_but_remote_edit_restores(self):
        self.e.w("f.txt", "v1"); self.e.settle()
        (self.e.root / "f.txt").unlink(); self.e.drive.put("f.txt", b"v2 from web")
        self.e.settle()
        self.assertEqual(self.e.r("f.txt"), b"v2 from web")

    def test_local_rename_is_a_move_not_reupload(self):
        self.e.w("old.txt", "content"); self.e.settle()
        ident = self.e.drive.find("old.txt")["id"]; self.e.drive.calls.clear()
        os.rename(self.e.root / "old.txt", self.e.root / "new.txt")
        self.e.settle()
        self.assertEqual(self.e.drive.find("new.txt")["id"], ident)
        self.assertEqual(self.e.drive.calls["upload_new"], 0); self.assertEqual(self.e.drive.calls["trash"], 0)

    def test_local_folder_rename_and_move_into_new_folder(self):
        self.e.w("A/x.txt", "x"); self.e.w("A/B/y.txt", "y"); self.e.w("z.txt", "z"); self.e.settle()
        ida = self.e.drive.find("A")["id"]; self.e.drive.calls.clear()
        os.rename(self.e.root / "A", self.e.root / "Renamed")
        (self.e.root / "NewDir").mkdir(); os.rename(self.e.root / "z.txt", self.e.root / "NewDir" / "z.txt")
        self.e.settle()
        self.assertEqual(self.e.drive.find("Renamed")["id"], ida)
        self.assertEqual(self.e.drive.read("Renamed/B/y.txt"), b"y"); self.assertEqual(self.e.drive.read("NewDir/z.txt"), b"z")
        self.assertEqual(self.e.drive.calls["upload_new"], 0); self.assertConverged()

    def test_move_and_edit_together(self):
        self.e.w("a.txt", "one"); self.e.settle()
        os.rename(self.e.root / "a.txt", self.e.root / "b.txt"); self.e.w("b.txt", "one edited")
        self.e.settle()
        self.assertEqual(self.e.drive.read("b.txt"), b"one edited"); self.assertIsNone(self.e.drive.find("a.txt"))

    def test_remote_rename_and_move_apply_locally(self):
        self.e.drive.put("d1/f.txt", b"f"); self.e.drive.put("top.txt", b"t"); self.e.settle()
        inode = (self.e.root / "d1/f.txt").stat().st_ino
        self.e.drive.rename("d1/f.txt", "d2/g.txt"); self.e.drive.rename("d1", "d1-renamed")
        self.e.settle()
        self.assertEqual(self.e.r("d2/g.txt"), b"f")
        self.assertEqual((self.e.root / "d2/g.txt").stat().st_ino, inode)   # renamed, not re-downloaded
        self.assertConverged()

    def test_remote_folder_rename_moves_children(self):
        self.e.drive.put("F/a.txt", b"a"); self.e.drive.put("F/s/b.txt", b"b"); self.e.settle()
        self.e.drive.rename("F", "G"); self.e.drive.calls.clear()
        self.e.settle()
        self.assertEqual(self.e.r("G/s/b.txt"), b"b"); self.assertFalse((self.e.root / "F").exists())
        self.assertEqual(self.e.drive.calls["download"], 0)

    def test_folder_deleted_locally_and_remotely(self):
        self.e.w("D/a.txt", "a"); self.e.w("E/b.txt", "b"); self.e.settle()
        shutil.rmtree(self.e.root / "D"); self.e.drive.remove("E")
        held = self.e.sync()
        self.assertEqual(held.get("held"), 4)
        self.assertIsNotNone(self.e.drive.find("D"))
        self.assertTrue((self.e.root / "E").exists())
        # Engine-only approval test; public batch approval remains disabled.
        self.e.sync(approve_deletes=True)
        self.assertIsNone(self.e.drive.find("D")); self.assertFalse((self.e.root / "E").exists())

    def test_remote_folder_deleted_but_new_local_file_inside_survives(self):
        self.e.drive.put("D/a.txt", b"a"); self.e.settle()
        self.e.drive.remove("D"); self.e.w("D/new.txt", "mine")
        self.e.settle()
        self.assertEqual(self.e.drive.read("D/new.txt"), b"mine"); self.assertFalse((self.e.root / "D/a.txt").exists())

    def test_mass_delete_guard(self):
        for i in range(40):
            self.e.w(f"f{i}.txt", str(i))
        self.e.settle()
        for i in range(40):
            (self.e.root / f"f{i}.txt").unlink()
        s = self.e.sync()
        self.assertEqual(s.get("held"), 40)
        self.assertEqual(len([v for v in self.e.drive.tree().values() if v is not None]), 40)
        s = self.e.sync(approve_deletes=True)
        self.assertEqual(s.get("deleted"), 40)
        self.assertEqual(len([v for v in self.e.drive.tree().values() if v is not None]), 0)

    def test_missing_marker_refuses_to_delete_everything(self):
        self.e.w("a.txt", "a"); self.e.settle()
        shutil.rmtree(self.e.root)             # simulates an unmounted disk
        with self.assertRaises(SyncError):
            self.e.sync()
        self.assertEqual(self.e.drive.read("a.txt"), b"a")

    def test_dry_run_changes_nothing(self):
        self.e.w("a.txt", "a"); self.e.drive.put("b.txt", b"b")
        self.e.sync(dry_run=True)
        self.assertIsNone(self.e.drive.find("a.txt")); self.assertFalse((self.e.root / "b.txt").exists())

    def test_native_docs_become_links_and_are_never_uploaded_or_deleted(self):
        ident = self.e.drive.put("Notes", b"", mime="application/vnd.google-apps.document")
        self.e.settle()
        link = self.e.root / "Notes.gdoc"
        self.assertTrue(link.exists()); self.assertIn(ident, link.read_text())
        link.unlink(); self.e.settle()
        self.assertFalse(self.e.drive.find("Notes")["trashed"])
        self.e.drive.calls.clear(); self.e.sync()
        self.assertEqual(self.e.drive.calls["upload_new"], 0)

    def test_duplicate_remote_names_get_distinct_local_names(self):
        self.e.drive.put("d/a.txt", b"1"); self.e.drive._new("a.txt", self.e.drive.find("d")["id"], "text/plain", b"2")
        self.e.settle()
        names = sorted(k for k in self.e.local() if k.startswith("d/"))
        self.assertEqual(len(names), 2)

    def test_invalid_names_sanitized(self):
        d = self.e.drive; d.put("weird", b"x"); item = d.find("weird"); item["name"] = "a/b:c?.txt"; d._bump(item["id"])
        self.e.settle()
        self.assertEqual(self.e.r("a_b:c?.txt"), b"x")

    def test_expired_change_token_triggers_full_rescan(self):
        self.e.drive.put("a.txt", b"a"); self.e.settle()
        self.e.drive.put("b.txt", b"b"); self.e.drive.token_valid_from = 10**6
        self.e.settle()
        self.assertEqual(self.e.r("b.txt"), b"b")

    def test_download_failure_leaves_no_partial_file_and_recovers(self):
        self.e.drive.put("big.bin", b"data"); self.e.drive.fail_download = IOError("network down")
        s = self.e.sync()
        self.assertEqual(s.get("errors"), 1); self.assertFalse((self.e.root / "big.bin").exists())
        self.assertEqual(os.listdir(self.e.root / ".cleardrive-tmp"), [])
        self.e.drive.fail_download = None; self.e.settle()
        self.assertEqual(self.e.r("big.bin"), b"data")

    def test_ignored_files_not_synced(self):
        self.e.w("doc.txt", "d"); self.e.w("doc.txt.swp", "x"); self.e.w("~$lock.docx", "x"); self.e.settle()
        self.assertEqual(sorted(k for k, v in self.e.drive.tree().items() if v is not None), ["doc.txt"])

    def test_symlinks_ignored(self):
        self.e.w("real.txt", "r"); os.symlink(self.e.root / "real.txt", self.e.root / "link.txt"); self.e.settle()
        self.assertIsNone(self.e.drive.find("link.txt"))

    def test_zero_byte_and_unicode(self):
        self.e.w("empty.txt", b""); self.e.w("日本語/файл ☃.txt", "u"); self.e.settle()
        self.assertEqual(self.e.drive.read("empty.txt"), b""); self.assertEqual(self.e.drive.read("日本語/файл ☃.txt"), b"u")

    def test_stop_event_interrupts_cleanly(self):
        for i in range(5):
            self.e.w(f"f{i}", "x")
        stop = threading.Event(); stop.set()
        s = Engine(self.e.cfg, self.e.paths, self.e.drive, stop=stop)
        with self.assertRaises(InterruptedError):
            s.sync_once()
        self.e.settle()
        self.assertConverged()


class BackupMode(Base):
    def setUp(self):
        super().setUp(mode="backup")

    def test_upload_only_and_no_deletes(self):
        self.e.w("mine.txt", "v1"); self.e.drive.put("remote-only.txt", b"r"); self.e.sync(); self.e.sync()
        self.assertEqual(self.e.drive.read("mine.txt"), b"v1"); self.assertFalse((self.e.root / "remote-only.txt").exists())
        (self.e.root / "mine.txt").unlink(); self.e.sync()
        self.assertEqual(self.e.drive.read("mine.txt"), b"v1")          # backup survives local deletion
        self.e.w("again.txt", "a1"); self.e.sync(); self.e.w("again.txt", "a2 edited"); self.e.sync()
        self.assertEqual(self.e.drive.read("again.txt"), b"a2 edited")
        self.e.drive.put("again.txt", b"changed on web"); self.e.w("again.txt", "a3 local wins"); self.e.sync()
        self.assertEqual(self.e.drive.read("again.txt"), b"a3 local wins")


class DownloadMode(Base):
    def setUp(self):
        super().setUp(mode="download")

    def test_mirror(self):
        self.e.drive.put("a.txt", b"a"); self.e.w("local-only.txt", "x"); self.e.sync()
        self.assertEqual(self.e.r("a.txt"), b"a"); self.assertIsNone(self.e.drive.find("local-only.txt"))
        (self.e.root / "a.txt").unlink(); self.e.sync()
        self.assertEqual(self.e.r("a.txt"), b"a")                       # restored
        self.e.drive.remove("a.txt"); self.e.sync()
        self.assertFalse((self.e.root / "a.txt").exists())


if __name__ == "__main__":
    unittest.main(verbosity=1)
