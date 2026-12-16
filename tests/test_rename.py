# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Local renames must reach Drive as renames, even when the filesystem's inode numbers cannot be trusted."""
import os, sqlite3, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_engine import Env


def scramble(env, how):
    """Make the stored inode / device numbers wrong, as after a remount or on a filesystem without stable inodes."""
    sql = {"ino": "update base set ino=ino+7777777", "dev": "update base set dev=dev+99", "zero": "update base set ino=0, dev=0"}[how]
    with sqlite3.connect(env.paths.db) as db:
        db.execute(sql)


def live_names(env):
    return sorted(i["name"] for i in env.drive.items.values() if not i.get("trashed"))


class RenameWithoutInodes(unittest.TestCase):
    def setUp(self):
        self.e = Env()

    def tearDown(self):
        self.e.cleanup()

    def assertCalm(self):
        """Nothing is left to do, and Drive and the local folder agree."""
        s = self.e.settle()
        self.assertFalse(any(s.get(k) for k in ("uploaded", "downloaded", "moved", "deleted", "conflicts")), s)

    def test_file_rename_survives_unstable_inodes(self):
        for how in ("ino", "dev", "zero"):
            with self.subTest(how=how):
                self.setUp(); self.e.drive.put("top.txt", b"t"); self.e.settle()
                ident = self.e.drive.find("top.txt")["id"]; scramble(self.e, how); self.e.drive.calls.clear()
                os.rename(self.e.root / "top.txt", self.e.root / "top-renamed.txt"); self.e.settle()
                self.assertEqual(self.e.drive.find("top-renamed.txt")["id"], ident)
                self.assertEqual((self.e.drive.calls["upload_new"], self.e.drive.calls["trash"], self.e.drive.calls["download"]), (0, 0, 0))
                self.assertCalm(); self.tearDown()

    def test_folder_rename_survives_unstable_inodes(self):
        for how in ("ino", "dev", "zero"):
            with self.subTest(how=how):
                self.setUp()
                self.e.drive.put("P/a.jpg", b"aaa"); self.e.drive.put("P/s/b.jpg", b"bb"); self.e.drive.put("P/s/t/c.jpg", b"c"); self.e.settle()
                ida, idb = self.e.drive.find("P")["id"], self.e.drive.find("P/s/b.jpg")["id"]
                scramble(self.e, how); self.e.drive.calls.clear()
                os.rename(self.e.root / "P", self.e.root / "Q"); self.e.settle()
                self.assertEqual(self.e.drive.find("Q")["id"], ida); self.assertEqual(self.e.drive.find("Q/s/b.jpg")["id"], idb)
                self.assertEqual(live_names(self.e), ["Q", "a.jpg", "b.jpg", "c.jpg", "s", "t"])
                self.assertEqual((self.e.drive.calls["upload_new"], self.e.drive.calls["trash"], self.e.drive.calls["download"]), (0, 0, 0))
                self.assertCalm(); self.tearDown()

    def test_move_into_other_folder_and_rename_together(self):
        self.e.drive.put("A/x.txt", b"xx"); self.e.drive.put("B/y.txt", b"y"); self.e.settle()
        idx = self.e.drive.find("A/x.txt")["id"]; scramble(self.e, "zero"); self.e.drive.calls.clear()
        os.rename(self.e.root / "A" / "x.txt", self.e.root / "B" / "x-moved.txt"); self.e.settle()
        self.assertEqual(self.e.drive.find("B/x-moved.txt")["id"], idx)
        self.assertEqual(self.e.drive.calls["upload_new"], 0); self.assertCalm()

    def test_folder_moved_into_new_parent_with_new_name(self):
        self.e.drive.put("P/a.txt", b"a"); self.e.drive.put("P/q/b.txt", b"bb"); self.e.settle()
        idp = self.e.drive.find("P")["id"]; scramble(self.e, "ino"); self.e.drive.calls.clear()
        (self.e.root / "Archive").mkdir(); os.rename(self.e.root / "P", self.e.root / "Archive" / "P-old"); self.e.settle()
        self.assertEqual(self.e.drive.find("Archive/P-old")["id"], idp)
        self.assertEqual(self.e.drive.read("Archive/P-old/q/b.txt"), b"bb"); self.assertEqual(self.e.drive.calls["upload_new"], 0)
        self.assertCalm()

    def test_rename_and_edit_together_still_uploads_the_edit(self):
        self.e.w("a.txt", "one"); self.e.settle(); scramble(self.e, "zero")
        os.rename(self.e.root / "a.txt", self.e.root / "b.txt"); self.e.w("b.txt", "one edited"); self.e.settle()
        self.assertEqual(self.e.drive.read("b.txt"), b"one edited"); self.assertIsNone(self.e.drive.find("a.txt"))
        self.assertCalm()

    def test_different_content_with_same_size_and_time_is_not_a_rename(self):
        self.e.w("x.txt", "aaaa"); self.e.settle()
        st = os.stat(self.e.root / "x.txt"); old_id = self.e.drive.find("x.txt")["id"]; scramble(self.e, "zero"); self.e.drive.calls.clear()
        (self.e.root / "x.txt").unlink(); self.e.w("y.txt", "bbbb"); os.utime(self.e.root / "y.txt", ns=(st.st_atime_ns, st.st_mtime_ns))
        self.e.settle()
        self.assertEqual(self.e.drive.read("y.txt"), b"bbbb"); self.assertNotEqual(self.e.drive.find("y.txt")["id"], old_id)
        self.assertEqual(self.e.drive.calls["upload_new"], 1)

    def test_ambiguous_identical_files_are_never_paired_wrongly(self):
        for i in range(10):                              # unrelated files, so the deletion guard does not hold anything back
            self.e.w(f"keep{i}.txt", f"keep {i}")
        self.e.w("one.txt", "same"); self.e.w("two.txt", "same")
        t = os.stat(self.e.root / "one.txt").st_mtime_ns; os.utime(self.e.root / "two.txt", ns=(t, t)); self.e.settle()
        scramble(self.e, "zero")
        os.rename(self.e.root / "one.txt", self.e.root / "uno.txt"); os.rename(self.e.root / "two.txt", self.e.root / "dos.txt")
        self.e.settle()
        names = live_names(self.e)
        self.assertEqual([n for n in names if not n.startswith("keep")], ["dos.txt", "uno.txt"])
        self.assertEqual(self.e.drive.read("uno.txt"), b"same"); self.assertEqual(self.e.drive.read("dos.txt"), b"same")
        self.assertCalm()

    def test_one_file_leaving_a_deleted_folder_does_not_rename_the_folder(self):
        import shutil
        for i in range(10):                              # unrelated files, so the deletion guard does not hold anything back
            self.e.w(f"keep{i}.txt", f"keep {i}")
        self.e.w("x/z/d.md", "dd"); self.e.w("x/z/e.md", "ee"); self.e.settle()
        idz = self.e.drive.find("x/z")["id"]; scramble(self.e, "zero"); self.e.drive.calls.clear()
        (self.e.root / "y").mkdir(); os.rename(self.e.root / "x" / "z" / "d.md", self.e.root / "y" / "d.md")
        shutil.rmtree(self.e.root / "x" / "z")           # z is deleted, and only one of its two files lives on elsewhere
        self.e.settle()
        self.assertNotEqual(self.e.drive.items[idz]["name"], "y")                # z was not "renamed" to y
        self.assertEqual(self.e.drive.read("y/d.md"), b"dd"); self.assertIsNone(self.e.drive.find("x/z/e.md"))
        self.assertCalm()

    def test_a_move_never_lands_on_a_path_that_is_already_tracked(self):
        self.e.w("a.txt", "A"); self.e.w("b.txt", "B"); self.e.settle()
        scramble(self.e, "zero")
        os.rename(self.e.root / "a.txt", self.e.root / "tmp.txt")
        os.rename(self.e.root / "b.txt", self.e.root / "a.txt")           # a.txt now holds B's content
        self.e.settle()
        self.assertEqual(self.e.drive.read("a.txt"), b"B"); self.assertEqual(self.e.drive.read("tmp.txt"), b"A")
        self.assertIsNone(self.e.drive.find("b.txt")); self.assertCalm()

    def test_inode_matching_still_used_when_numbers_are_good(self):
        self.e.w("old.txt", "content"); self.e.settle()
        os.rename(self.e.root / "old.txt", self.e.root / "new.txt")
        with self.assertLogs("cleardrive", level="INFO") as cm:
            self.e.settle()
        self.assertTrue(any("matched by inode" in m for m in cm.output), cm.output)

    def test_content_matching_is_reported_in_the_log(self):
        self.e.w("old.txt", "content"); self.e.settle(); scramble(self.e, "zero")
        os.rename(self.e.root / "old.txt", self.e.root / "new.txt")
        with self.assertLogs("cleardrive", level="INFO") as cm:
            self.e.settle()
        self.assertTrue(any("matched by content" in m for m in cm.output), cm.output)


if __name__ == "__main__":
    unittest.main()
