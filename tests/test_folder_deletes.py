# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Folders deleted on Drive: empty ones go to the recovery folder; new local files inside are never lost."""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_engine import Env


def trash_on_drive(e, path):
    """Delete a folder on 'Drive' the way the website does: it and its contents go to Drive's trash."""
    e.drive.remove(path)


def settle_approved(e, n=5):
    """Sync with the deletions approved (as in the review window) until nothing changes."""
    for _ in range(n):
        s = e.sync(approve_deletes=True)
        if not any(s.get(k) for k in ("uploaded", "downloaded", "moved", "deleted", "folders_created")):
            return s
    raise AssertionError("did not converge")


def recovered(e, name):
    return [p for p in e.paths.trash.rglob(name)] if e.paths.trash.exists() else []


class EmptyFolders(unittest.TestCase):
    def setUp(self):
        self.e = Env(); self.addCleanup(self.e.cleanup)

    def test_empty_folder_deleted_on_drive_goes_to_the_recovery_folder(self):
        (self.e.root / "TEST-2").mkdir(parents=True)
        self.e.settle()
        trash_on_drive(self.e, "TEST-2")
        self.assertEqual(self.e.sync()["deleted"], 1)
        self.assertFalse((self.e.root / "TEST-2").exists())
        found = recovered(self.e, "TEST-2")
        self.assertEqual(len(found), 1); self.assertTrue(found[0].is_dir())
        self.e.settle()                                   # nothing comes back on later passes
        self.assertFalse((self.e.root / "TEST-2").exists())

    def test_nested_empty_folders_all_end_up_recoverable(self):
        (self.e.root / "A" / "B" / "C").mkdir(parents=True)
        self.e.settle()
        trash_on_drive(self.e, "A")
        settle_approved(self.e)
        self.assertFalse((self.e.root / "A").exists())
        names = {p.name for p in self.e.paths.trash.rglob("*")}
        self.assertTrue({"A", "B", "C"} <= names, names)

    def test_folder_with_synced_files_moves_everything_to_recovery(self):
        self.e.w("Docs/a.txt", "a"); self.e.w("Docs/sub/b.txt", "b")
        self.e.settle()
        trash_on_drive(self.e, "Docs/sub"); trash_on_drive(self.e, "Docs")
        settle_approved(self.e)
        self.assertFalse((self.e.root / "Docs").exists())
        self.assertEqual(len(recovered(self.e, "a.txt")), 1); self.assertEqual(len(recovered(self.e, "b.txt")), 1)

    def test_folder_with_an_ignored_file_is_kept(self):
        (self.e.root / "Kept").mkdir(parents=True); self.e.settle()
        (self.e.root / "Kept" / ".directory").write_text("[Dolphin]\n")      # Dolphin view settings, never synced
        trash_on_drive(self.e, "Kept")
        self.e.sync()
        self.assertTrue((self.e.root / "Kept" / ".directory").exists())


class NewFileInFolderDeletedOnDrive(unittest.TestCase):
    def test_folder_is_recreated_on_drive_and_the_file_uploaded_into_it(self):
        e = Env(); self.addCleanup(e.cleanup)
        (e.root / "Test-1").mkdir(parents=True); e.settle()
        old_id = e.drive.find("Test-1")["id"]
        trash_on_drive(e, "Test-1")
        e.w("Test-1/TEST.txt", "hello")                   # created before TuxSync saw the deletion
        with self.assertLogs("cleardrive", "INFO") as logs:
            e.sync()
        live = e.drive.find("Test-1")
        self.assertIsNotNone(live); self.assertNotEqual(live["id"], old_id)
        f = [x for x in e.drive.items.values() if x["name"] == "TEST.txt" and not x["trashed"]]
        self.assertEqual(len(f), 1); self.assertEqual(f[0]["parent"], live["id"])
        self.assertEqual(e.r("Test-1/TEST.txt"), b"hello")
        self.assertTrue(any("MKDIR-REMOTE: Test-1" in m for m in logs.output), logs.output)
        e.settle()
        self.assertEqual(e.r("Test-1/TEST.txt"), b"hello")


if __name__ == "__main__":
    unittest.main()
