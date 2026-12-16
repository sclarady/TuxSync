# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""File-manager integration: Drive links for local files, opening and copying them, the sync folder icon,
the Dolphin / Nemo / Nautilus menu entries and the Google link file type."""
import configparser, json, os, shutil, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(Path(__file__).resolve().parent))
from cleardrive import cli, fileshell
from cleardrive.config import Config, Paths

SCHEMA = """create table meta(k text primary key, v text);
create table base(id text primary key, path text unique, kind text, md5 text, size integer, mtime_ns integer, dev integer, ino integer);"""


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "Google Drive"; (self.root / "Photos").mkdir(parents=True)
        (self.root / "Photos" / "trip one.jpg").write_text("x"); (self.root / "new.txt").write_text("n")
        self.paths = Paths(self.tmp / "cfg", self.tmp / "data", self.tmp / "state"); self.paths.ensure()
        self.cfg = Config(root=str(self.root)); self.cfg.save(self.paths)
        db = sqlite3.connect(self.paths.db); db.executescript(SCHEMA)
        db.execute("insert into base values('F1','Photos','dir',null,0,0,0,0)")
        db.execute("insert into base values('F2','Photos/trip one.jpg','file','m',1,0,0,0)")
        db.execute("insert into base values('D1','Plan.gdoc','link',null,0,0,0,0)")
        db.execute("insert into meta values('remote_root_id','ROOT1')"); db.commit(); db.close()


class Resolve(Env):
    def test_file_folder_and_link_urls(self):
        r = lambda p: fileshell.resolve(self.paths, self.cfg, p)
        self.assertEqual(r(self.root / "Photos" / "trip one.jpg"), ("trip one.jpg", "https://drive.google.com/file/d/F2/view"))
        self.assertEqual(r(self.root / "Photos")[1], "https://drive.google.com/drive/folders/F1")
        self.assertEqual(r(self.root)[1], "https://drive.google.com/drive/my-drive")

    def test_file_urls_from_file_managers_are_decoded(self):
        uri = (self.root / "Photos" / "trip one.jpg").as_uri()
        self.assertIn("trip%20one", uri)
        self.assertEqual(fileshell.resolve(self.paths, self.cfg, uri)[1], "https://drive.google.com/file/d/F2/view")
        with self.assertRaises(fileshell.NotSynced):
            fileshell.resolve(self.paths, self.cfg, "smb://server/share/x.txt")
        with self.assertRaises(fileshell.NotSynced):
            fileshell.resolve(self.paths, self.cfg, "file://otherhost/etc/passwd")

    def test_google_docs_link_files_open_their_own_url(self):
        f = self.root / "Plan.gdoc"; f.write_text(json.dumps({"url": "https://drive.google.com/open?id=D1", "doc_id": "D1"}))
        self.assertEqual(fileshell.resolve(self.paths, self.cfg, f), ("Plan.gdoc", "https://drive.google.com/open?id=D1"))
        outside = self.tmp / "Elsewhere.gsheet"; outside.write_text(json.dumps({"url": "https://docs.google.com/spreadsheets/d/S/edit"}))
        self.assertEqual(fileshell.resolve(self.paths, self.cfg, outside)[1], "https://docs.google.com/spreadsheets/d/S/edit")
        bad = self.root / "Bad.gdoc"; bad.write_text("not json")
        with self.assertRaises(fileshell.NotSynced):
            fileshell.resolve(self.paths, self.cfg, bad)
        evil = self.root / "Evil.gdoc"; evil.write_text(json.dumps({"url": "javascript:alert(1)"}))
        with self.assertRaises(fileshell.NotSynced):
            fileshell.resolve(self.paths, self.cfg, evil)

    def test_helpful_reasons_when_there_is_no_link(self):
        with self.assertRaisesRegex(fileshell.NotSynced, "not inside your TuxSync folder"):
            fileshell.resolve(self.paths, self.cfg, self.tmp / "other.txt")
        with self.assertRaisesRegex(fileshell.NotSynced, "not been synced"):
            fileshell.resolve(self.paths, self.cfg, self.root / "new.txt")
        self.paths.db.unlink()
        with self.assertRaisesRegex(fileshell.NotSynced, "has not synced yet"):
            fileshell.resolve(self.paths, self.cfg, self.root / "new.txt")

    def test_symlinked_sync_folder_and_never_writes_the_database(self):
        link = self.tmp / "Link"; link.symlink_to(self.root)
        self.assertEqual(fileshell.resolve(self.paths, self.cfg, link / "Photos")[1], "https://drive.google.com/drive/folders/F1")
        before = self.paths.db.read_bytes()
        fileshell.resolve(self.paths, self.cfg, self.root / "Photos")
        self.assertEqual(self.paths.db.read_bytes(), before)
        self.assertFalse(Path(str(self.paths.db) + "-journal").exists())


class Commands(Env):
    def run_cmd(self, *argv, stdin=None):
        import io
        out, err = io.StringIO(), io.StringIO()
        with patch.object(cli.Paths, "default", staticmethod(lambda: self.paths)), \
                patch("sys.stdout", out), patch("sys.stderr", err), patch("sys.stdin", io.StringIO(stdin or "")):
            code = cli.main(list(argv))
        return code or 0, out.getvalue(), err.getvalue()

    def test_link_prints_urls(self):
        code, out, err = self.run_cmd("link", str(self.root / "Photos"))
        self.assertEqual((code, out.strip()), (0, "https://drive.google.com/drive/folders/F1"))
        code, out, err = self.run_cmd("link", str(self.root / "new.txt"))
        self.assertEqual(code, 1); self.assertIn("not been synced", err)

    def test_open_opens_every_link_and_limits_tabs(self):
        with patch.object(fileshell, "open_url", return_value=True) as o:
            code, *_ = self.run_cmd("open", str(self.root / "Photos"), (self.root / "Photos" / "trip one.jpg").as_uri())
        self.assertEqual(code, 0); self.assertEqual([c.args[0] for c in o.call_args_list],
                                                    ["https://drive.google.com/drive/folders/F1", "https://drive.google.com/file/d/F2/view"])
        with patch.object(fileshell, "open_url", return_value=True) as o:
            code, _o, err = self.run_cmd("open", *[str(self.root / "Photos")] * 9)
        self.assertEqual(code, 1); o.assert_not_called(); self.assertIn("browser tabs", err)

    def test_open_reads_paths_from_stdin_for_nautilus(self):
        with patch.object(fileshell, "open_url", return_value=True) as o:
            code, *_ = self.run_cmd("open", "--stdin", stdin=f"{self.root / 'Photos'}\n\n")
        self.assertEqual(code, 0); o.assert_called_once()

    def test_problems_are_announced_when_started_from_a_menu(self):
        with patch.object(fileshell, "notify") as n:
            code, *_ = self.run_cmd("open", "--notify", str(self.tmp / "x.txt"))
        self.assertEqual(code, 1); n.assert_called_once(); self.assertIn("not inside your TuxSync folder", n.call_args.args[1])

    def test_copy_uses_the_clipboard_and_reports_failure(self):
        with patch.object(fileshell, "copy_text", return_value=True) as c, patch.object(fileshell, "notify") as n:
            code, out, _ = self.run_cmd("link", "--copy", "--notify", str(self.root / "Photos"))
        self.assertEqual(code, 0); c.assert_called_once_with("https://drive.google.com/drive/folders/F1")
        self.assertIn("Link copied", n.call_args.args[1])
        with patch.object(fileshell, "copy_text", return_value=False), patch.object(fileshell, "notify"):
            code, *_ = self.run_cmd("link", "--copy", str(self.root / "Photos"))
        self.assertEqual(code, 1)

    def test_not_set_up_yet_is_explained(self):
        self.paths.config_file.write_text("{ not json")
        code, _o, err = self.run_cmd("open", str(self.root))
        self.assertEqual(code, 1); self.assertIn("not set up yet", err)


class Clipboard(unittest.TestCase):
    def test_tries_tools_in_order_and_gives_up_cleanly(self):
        calls = []
        def fake_pipe(cmd, text): calls.append(cmd[0]); return cmd[0] == "xclip"
        with patch.dict(os.environ, {"DISPLAY": ":0"}, clear=False), patch.object(fileshell, "_pipe_to", fake_pipe), \
                patch.object(fileshell.shutil, "which", lambda n: "/usr/bin/" + n):
            os.environ.pop("WAYLAND_DISPLAY", None)
            self.assertTrue(fileshell.copy_text("https://x"))
        self.assertEqual(calls, ["xclip"])
        with patch.dict(os.environ, {"DISPLAY": ""}, clear=False), patch.object(fileshell.shutil, "which", lambda n: None), \
                patch("cleardrive.qt.available", return_value=False):
            os.environ.pop("WAYLAND_DISPLAY", None)
            self.assertFalse(fileshell.copy_text("https://x"))

    def test_qt_fallback_holds_the_text(self):
        from cleardrive import qt
        if not qt.available():
            self.skipTest("no Qt")
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=str(SRC))
        code = ("from cleardrive import fileshell, qt\n"
                "app = qt.QtWidgets.QApplication([])\n"
                "qt.QtCore.QTimer.singleShot(300, lambda: (print('CLIP', app.clipboard().text()), app.quit()))\n"
                "fileshell.serve_clipboard('https://example.test/x', seconds=5)\n")
        r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
        self.assertIn("CLIP https://example.test/x", r.stdout, r.stderr[-500:])


class FolderIcon(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.d, True); fileshell._decorated.clear()
        p = patch.object(fileshell.shutil, "which", lambda n: None); p.start(); self.addCleanup(p.stop)

    def test_creates_directory_file_and_is_idempotent(self):
        self.assertTrue(fileshell.decorate_folder(self.d))
        self.assertEqual((self.d / ".directory").read_text(), "[Desktop Entry]\nIcon=tuxsync\n")
        fileshell._decorated.clear(); fileshell.decorate_folder(self.d)
        self.assertEqual((self.d / ".directory").read_text().count("Icon="), 1)

    def test_keeps_dolphin_view_settings(self):
        (self.d / ".directory").write_text("[Dolphin]\nViewMode=1\nSortRole=size\n\n[Desktop Entry]\nIcon=folder-red\nName=Mine\n")
        fileshell.decorate_folder(self.d)
        t = (self.d / ".directory").read_text()
        self.assertIn("ViewMode=1", t); self.assertIn("SortRole=size", t); self.assertIn("Name=Mine", t)
        self.assertIn("Icon=tuxsync", t); self.assertNotIn("folder-red", t)
        (self.d / ".directory").write_text("[Dolphin]\nViewMode=2\n"); fileshell._decorated.clear(); fileshell.decorate_folder(self.d)
        t = (self.d / ".directory").read_text(); self.assertIn("ViewMode=2", t); self.assertIn("[Desktop Entry]\nIcon=tuxsync", t)

    def test_undo_restores_the_file(self):
        (self.d / ".directory").write_text("[Dolphin]\nViewMode=1\n")
        fileshell.decorate_folder(self.d); fileshell.undecorate_folder(self.d)
        self.assertNotIn("tuxsync", (self.d / ".directory").read_text()); self.assertIn("ViewMode=1", (self.d / ".directory").read_text())
        fresh = self.d / "b"; fresh.mkdir(); fileshell.decorate_folder(fresh); fileshell.undecorate_folder(fresh)
        self.assertFalse((fresh / ".directory").exists())

    def test_never_decorates_a_missing_folder_or_symlink(self):
        self.assertFalse(fileshell.decorate_folder(self.d / "nope"))
        link = self.d.parent / (self.d.name + "-l"); link.symlink_to(self.d); self.addCleanup(link.unlink)
        self.assertFalse(fileshell.decorate_folder(link))

    def test_directory_file_is_never_synced(self):
        from cleardrive.engine import DEFAULT_IGNORE
        self.assertIn(".directory", DEFAULT_IGNORE)


class MenuFiles(unittest.TestCase):
    def test_every_template_is_valid(self):
        d = fileshell.SHELL_DIR
        cp = configparser.RawConfigParser(strict=False); cp.optionxform = str
        cp.read(d / "tuxsync-servicemenu.desktop")
        self.assertEqual(cp["Desktop Entry"]["Type"], "Service"); self.assertIn("inode/directory", cp["Desktop Entry"]["MimeType"])
        for action in cp["Desktop Entry"]["Actions"].strip(";").split(";"):
            sec = cp[f"Desktop Action {action}"]; self.assertTrue(sec["Exec"].startswith("@TUXSYNC@ ")); self.assertTrue(sec["Name"])
        for f in d.glob("*.nemo_action"):
            n = configparser.RawConfigParser(strict=False); n.optionxform = str; n.read(f)
            self.assertTrue(n["Nemo Action"]["Exec"].startswith("@TUXSYNC@ "), f.name); self.assertIn("Selection", n["Nemo Action"])
        o = configparser.RawConfigParser(strict=False); o.optionxform = str; o.read(d / "tuxsync-open-link.desktop")
        self.assertEqual(o["Desktop Entry"]["MimeType"], "application/x-tuxsync-link;"); self.assertIn("%U", o["Desktop Entry"]["Exec"])
        import xml.etree.ElementTree as ET
        xml = ET.parse(d / "tuxsync-links.xml").getroot()
        globs = {g.get("pattern") for g in xml.iter("{http://www.freedesktop.org/standards/shared-mime-info}glob")}
        self.assertEqual(globs, {"*" + e for e in fileshell.LINK_EXTS})

    def test_user_install_remove_and_status(self):
        home = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, home, True)
        with patch.dict(fileshell.SYSTEM_MARKERS, {k: "/nonexistent/" + k for k in fileshell.SYSTEM_MARKERS}):
            done = fileshell.install_user(home, exe='"/opt/my tux/tuxsync"')
            self.assertGreaterEqual(len(done), 8)
            menu = home / ".local/share/kio/servicemenus/tuxsync.desktop"
            self.assertIn('Exec="/opt/my tux/tuxsync" open --notify %U', menu.read_text()); self.assertNotIn("@TUXSYNC@", menu.read_text())
            self.assertTrue(os.access(menu, os.X_OK))                       # KDE ignores service menus that are not executable
            script = home / ".local/share/nautilus/scripts/Open in Google Drive"
            self.assertTrue(os.access(script, os.X_OK)); self.assertIn("--stdin --notify", script.read_text())
            self.assertTrue(all(s == "installed for you" for _g, s in fileshell.status(home)))
            fileshell.remove_user(home)
            self.assertTrue(all(s == "not installed" for _g, s in fileshell.status(home)))
            (home / ".local/share/nautilus/scripts").mkdir(parents=True, exist_ok=True)
            mine = home / ".local/share/nautilus/scripts/Open in Google Drive"; mine.write_text("#!/bin/sh\necho mine\n")
            fileshell.remove_user(home); self.assertTrue(mine.exists())   # never deletes a script that is not ours

    def test_package_provided_entries_are_not_duplicated(self):
        home = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, home, True)
        marker = home / "pkg"; marker.write_text("x")
        with patch.dict(fileshell.SYSTEM_MARKERS, {k: str(marker) for k in fileshell.SYSTEM_MARKERS}):
            done = fileshell.install_user(home, only=["dolphin", "nemo", "links"])
        self.assertEqual(done, [])


class RunnerHook(unittest.TestCase):
    def test_pass_marks_the_folder_and_survives_a_failure_to_do_so(self):
        from test_engine import Env as EngineEnv
        from cleardrive.runner import Runner
        e = EngineEnv(); self.addCleanup(e.cleanup)
        r = Runner(e.cfg, e.paths, lambda: e.drive)
        with patch.object(fileshell, "decorate_folder") as d:
            r._one_pass()
        d.assert_called_once_with(e.cfg.root)
        self.assertEqual(r.status["state"], "idle")
        with patch.object(fileshell, "decorate_folder", side_effect=RuntimeError("boom")):
            r._one_pass()
        self.assertEqual(r.status["state"], "idle")                 # a cosmetic failure never stops syncing
        e.cfg.folder_icon = False
        with patch.object(fileshell, "decorate_folder") as d:
            r._one_pass()
        d.assert_not_called()

    def test_setting_defaults_on_and_round_trips(self):
        self.assertTrue(Config().folder_icon)
        tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, tmp, True)
        paths = Paths(tmp / "c", tmp / "d", tmp / "s"); paths.ensure(); cfg = Config(root=str(tmp / "r")); cfg.folder_icon = False
        cfg.save(paths); self.assertFalse(Config.load(paths).folder_icon)


if __name__ == "__main__":
    unittest.main()
