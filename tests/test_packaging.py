# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Autostart, launcher entry and .deb packaging."""
import configparser, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from cleardrive import autostart, __version__
from cleardrive.config import Paths


def parse_desktop(text):
    cp = configparser.RawConfigParser(); cp.optionxform = str
    cp.read_string(text); return cp["Desktop Entry"]


class Autostart(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.tmp, True)
        p = patch.dict(os.environ, {"XDG_CONFIG_HOME": self.tmp}); p.start(); self.addCleanup(p.stop)

    def test_enable_disable_roundtrip_and_idempotent(self):
        self.assertFalse(autostart.is_enabled())
        path = autostart.enable(["/usr/bin/tuxsync", "tray", "--minimized"])
        self.assertEqual(path, Path(self.tmp) / "autostart" / "tuxsync.desktop")
        autostart.enable(["/usr/bin/tuxsync", "tray", "--minimized"])        # again: no error, still one file
        self.assertTrue(autostart.is_enabled())
        entry = parse_desktop(path.read_text())
        self.assertEqual(entry["Type"], "Application"); self.assertEqual(entry["Exec"], "/usr/bin/tuxsync tray --minimized")
        self.assertEqual(entry["Icon"], "tuxsync"); self.assertEqual(entry["Terminal"], "false")
        autostart.disable(); autostart.disable()                              # disabling twice is fine
        self.assertFalse(autostart.is_enabled())
        self.assertEqual(list((Path(self.tmp) / "autostart").iterdir()), [])  # no temp file left behind

    def test_exec_quoting_for_paths_with_spaces_and_specials(self):
        self.assertEqual(autostart._quote("/usr/bin/tuxsync"), "/usr/bin/tuxsync")
        self.assertEqual(autostart._quote("/home/a b/venv/bin/tuxsync"), '"/home/a b/venv/bin/tuxsync"')
        self.assertEqual(autostart._quote('/x/"y"$z'), '"/x/\\\\"y\\\\"\\\\$z"')   # escaped, then backslashes doubled
        self.assertEqual(autostart._quote("100%"), "100%%")
        text = autostart.render(["/home/a b/tuxsync", "tray", "--minimized"])
        self.assertIn('Exec="/home/a b/tuxsync" tray --minimized', text)

    def test_command_prefers_the_running_installation(self):
        with tempfile.TemporaryDirectory() as d:
            fake_python = Path(d, "python3"); fake_python.write_text("")
            Path(d, "tuxsync").write_text("")
            with patch.object(sys, "executable", str(fake_python)):
                self.assertEqual(autostart.command(), [str(Path(d, "tuxsync")), "tray", "--minimized"])
        with tempfile.TemporaryDirectory() as d, patch.object(sys, "executable", str(Path(d, "python3"))), \
                patch("shutil.which", return_value=None):
            self.assertEqual(autostart.command(), [str(Path(d, "python3")), "-m", "cleardrive.cli", "tray", "--minimized"])

    def test_cli_autostart_command(self):
        env = dict(os.environ, XDG_CONFIG_HOME=self.tmp, PYTHONPATH=str(ROOT), HOME=self.tmp)
        run = lambda *a: subprocess.run([sys.executable, "-m", "cleardrive.cli", *a], env=env, capture_output=True, text=True, timeout=60)
        self.assertIn("off", run("autostart", "status").stdout)
        self.assertEqual(run("autostart", "on").returncode, 0); self.assertIn("on", run("autostart", "status").stdout)
        self.assertEqual(run("autostart", "off").returncode, 0); self.assertIn("off", run("autostart", "status").stdout)

    def test_tray_accepts_minimized_flag(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT), HOME=self.tmp)
        r = subprocess.run([sys.executable, "-m", "cleardrive.cli", "tray", "--help"], env=env, capture_output=True, text=True, timeout=60)
        self.assertIn("--minimized", r.stdout)


class LauncherFile(unittest.TestCase):
    def test_desktop_file_is_valid(self):
        entry = parse_desktop((ROOT / "packaging" / "tuxsync.desktop").read_text())
        for key in ("Type", "Name", "Exec", "Icon", "Categories"):
            self.assertIn(key, entry)
        self.assertEqual(entry["Exec"].split()[0], "tuxsync"); self.assertTrue(entry["Categories"].endswith(";"))

    def test_icons_exist_at_each_size(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow not installed")
        for n in (16, 22, 24, 32, 48, 64, 128, 256, 512):
            with Image.open(ROOT / "packaging" / "icons" / f"{n}x{n}" / "tuxsync.png") as im:
                self.assertEqual(im.size, (n, n))


@unittest.skipUnless(shutil.which("dpkg-deb"), "dpkg-deb not available")
class DebPackage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = tempfile.mkdtemp(); cls.extract = tempfile.mkdtemp()
        env = dict(os.environ, TUXSYNC_DEB_OUT=cls.out)
        cls.build = subprocess.run(["bash", str(ROOT / "packaging" / "build-deb.sh"), "--allow-no-client"],
                                   env=env, capture_output=True, text=True, timeout=120)
        cls.deb = Path(cls.out) / f"tuxsync_{__version__}_all.deb"
        if cls.deb.exists():
            subprocess.run(["dpkg-deb", "-x", str(cls.deb), cls.extract], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.out, True); shutil.rmtree(cls.extract, True)

    def test_built(self):
        self.assertEqual(self.build.returncode, 0, self.build.stderr); self.assertTrue(self.deb.exists())

    def test_control_fields(self):
        info = subprocess.run(["dpkg-deb", "-f", str(self.deb)], capture_output=True, text=True).stdout
        self.assertIn("Package: tuxsync", info); self.assertIn(f"Version: {__version__}", info)
        self.assertIn("Architecture: all", info)
        depends = [l for l in info.splitlines() if l.startswith("Depends:")][0]
        for dep in ("python3 (>= 3.10)", "python3-googleapi", "python3-google-auth-oauthlib"):
            self.assertIn(dep, depends)
        self.assertIn("python3-pyqt6 | python3-pyside6.qtwidgets", depends)  # apt installs the window's Qt library by itself

    def test_expected_files_and_modes(self):
        x = Path(self.extract)
        for rel in ("usr/bin/tuxsync", "usr/lib/python3/dist-packages/cleardrive/cli.py",
                    "usr/lib/python3/dist-packages/cleardrive/autostart.py", "usr/lib/python3/dist-packages/cleardrive/tuxsync.png",
                    "usr/lib/python3/dist-packages/cleardrive/tray-idle-dark-22.png",
                    "usr/share/applications/tuxsync.desktop", "usr/lib/systemd/user/tuxsync.service",
                    "usr/share/icons/hicolor/256x256/apps/tuxsync.png", "usr/share/icons/hicolor/16x16/apps/tuxsync.png",
                    "usr/share/icons/hicolor/512x512/apps/tuxsync.png", "usr/share/doc/tuxsync/copyright",
                    "usr/share/doc/tuxsync/changelog.Debian.gz"):
            self.assertTrue((x / rel).exists(), rel)
        self.assertTrue((x / "usr/bin/cleardrive").is_symlink())
        self.assertEqual((x / "usr/bin/tuxsync").stat().st_mode & 0o777, 0o755)
        self.assertEqual((x / "usr/lib/python3/dist-packages/cleardrive/cli.py").stat().st_mode & 0o777, 0o644)
        self.assertFalse((x / "usr/lib/python3/dist-packages/cleardrive/client_secret.json").exists())   # --allow-no-client
        self.assertFalse(list(x.rglob("__pycache__")))
        self.assertFalse(list(x.rglob("*.example.json")))

    def test_update_source_is_added_on_install_and_removed_on_uninstall(self):
        x = Path(self.extract)
        if not (ROOT / "packaging" / "tuxsync-archive-keyring.gpg").exists():
            self.skipTest("no update-source key in this source tree")
        key = x / "usr/share/keyrings/tuxsync-archive-keyring.gpg"
        self.assertTrue(key.is_file())
        source = (x / "usr/share/tuxsync/tuxsync.sources").read_text()
        for line in ("URIs: https://tuxsync.com/apt", "Suites: stable", "Components: main", "Architectures: all",
                     "Signed-By: /usr/share/keyrings/tuxsync-archive-keyring.gpg"):
            self.assertIn(line, source)
        self.assertFalse((x / "etc").exists())                        # postinst writes it, so uninstall can remove it
        ctl = Path(self.extract + "-ctl"); shutil.rmtree(ctl, True)
        subprocess.run(["dpkg-deb", "-e", str(self.deb), str(ctl)], check=True)
        self.addCleanup(shutil.rmtree, ctl, True)
        post = (ctl / "postinst").read_text()
        self.assertIn('[ ! -e "$SRC" ]', post)                         # a source switched off stays off
        self.assertIn("rm -f /etc/apt/sources.list.d/tuxsync.sources", (ctl / "postrm").read_text())
        self.assertEqual((ctl / "postrm").stat().st_mode & 0o777, 0o755)
        self.assertFalse((ctl / "conffiles").exists())

    def test_user_guide_is_installed_and_linked(self):
        x = Path(self.extract)
        guide = x / "usr/lib/python3/dist-packages/cleardrive/docs/TuxSync-User-Guide.pdf"
        self.assertTrue(guide.is_file()); self.assertEqual(guide.read_bytes()[:5], b"%PDF-")
        link = x / "usr/share/doc/tuxsync/TuxSync-User-Guide.pdf"
        self.assertTrue(link.is_symlink()); self.assertEqual(link.resolve(), guide.resolve())

    def test_file_manager_entries_are_installed_and_valid(self):
        x = Path(self.extract)
        menu = x / "usr/share/kio/servicemenus/tuxsync.desktop"
        self.assertTrue(menu.is_file()); self.assertEqual(menu.stat().st_mode & 0o777, 0o755)
        self.assertNotIn("@TUXSYNC@", menu.read_text()); self.assertIn("Exec=tuxsync open --notify %U", menu.read_text())
        for n in ("tuxsync-open", "tuxsync-copy-link", "tuxsync-sync-now"):
            t = (x / f"usr/share/nemo/actions/{n}.nemo_action").read_text()
            self.assertNotIn("@TUXSYNC@", t); self.assertIn("Exec=tuxsync ", t)
        opener = (x / "usr/share/applications/tuxsync-open-link.desktop").read_text()
        self.assertIn("MimeType=application/x-tuxsync-link;", opener); self.assertNotIn("@TUXSYNC@", opener)
        lib = x / "usr/lib/python3/dist-packages/cleardrive"
        self.assertTrue((lib / "shell/tuxsync-servicemenu.desktop").is_file()); self.assertTrue((lib / "fileshell.py").is_file())
        mime = x / "usr/share/mime"
        r = subprocess.run(["update-mime-database", str(mime)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("application/x-tuxsync-link", (mime / "globs2").read_text()); self.assertIn("*.gdoc", (mime / "globs2").read_text())
        shutil.rmtree(mime / "packages", ignore_errors=True)

    def test_desktop_file_has_a_guide_action(self):
        cp = configparser.RawConfigParser(strict=False); cp.optionxform = str
        cp.read(Path(self.extract) / "usr/share/applications/tuxsync.desktop")
        self.assertIn("Guide", cp["Desktop Entry"]["Actions"])
        self.assertEqual(cp["Desktop Action Guide"]["Exec"], "tuxsync guide")
        self.assertEqual(cp["Desktop Entry"]["Exec"], "tuxsync tray")

    def test_maintainer_scripts_are_valid_shell(self):
        ctl = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, ctl, True)
        subprocess.run(["dpkg-deb", "-e", str(self.deb), ctl], check=True)
        for name in ("postinst", "prerm"):
            self.assertEqual(subprocess.run(["sh", "-n", str(Path(ctl, name))]).returncode, 0)

    def test_installed_launcher_runs_like_the_real_thing(self):
        x = Path(self.extract)
        env = dict(os.environ, PYTHONPATH=str(x / "usr/lib/python3/dist-packages"), HOME=self.extract)
        env.pop("XDG_CONFIG_HOME", None)
        r = subprocess.run([sys.executable, str(x / "usr/bin/tuxsync"), "--version"], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, __version__), r.stderr)
        r = subprocess.run([sys.executable, str(x / "usr/bin/tuxsync"), "status"], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr); self.assertIn("not running", r.stdout)

    def test_release_build_refuses_without_client_id(self):
        with tempfile.TemporaryDirectory() as out:
            r = subprocess.run(["bash", str(ROOT / "packaging" / "build-deb.sh")], env=dict(os.environ, TUXSYNC_DEB_OUT=out),
                               capture_output=True, text=True, timeout=120)
            if (ROOT / "cleardrive" / "client_secret.json").exists():
                self.skipTest("this tree has a client_secret.json")
            self.assertNotEqual(r.returncode, 0); self.assertIn("client_secret.json", r.stdout)
            self.assertEqual(list(Path(out).iterdir()), [])

    def test_bundled_client_is_validated_and_included(self):
        with tempfile.TemporaryDirectory() as tree:
            tree = Path(tree) / "src"; shutil.copytree(ROOT, tree, ignore=shutil.ignore_patterns("__pycache__", "dist", ".git"))
            good = {"installed": {"client_id": "123.apps.googleusercontent.com", "client_secret": "s3cret"}}
            import json
            (tree / "cleardrive" / "client_secret.json").write_text(json.dumps(good))
            with tempfile.TemporaryDirectory() as out:
                env = dict(os.environ, TUXSYNC_DEB_OUT=out)
                r = subprocess.run(["bash", str(tree / "packaging" / "build-deb.sh")], env=env, capture_output=True, text=True, timeout=120)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                listing = subprocess.run(["dpkg-deb", "-c", str(Path(out) / f"tuxsync_{__version__}_all.deb")], capture_output=True, text=True).stdout
                self.assertIn("cleardrive/client_secret.json", listing)
            bad = {"installed": {"client_id": "REPLACE-WITH-YOUR-CLIENT-ID.apps.googleusercontent.com", "client_secret": "REPLACE"}}
            (tree / "cleardrive" / "client_secret.json").write_text(json.dumps(bad))
            with tempfile.TemporaryDirectory() as out:
                r = subprocess.run(["bash", str(tree / "packaging" / "build-deb.sh")], env=dict(os.environ, TUXSYNC_DEB_OUT=out),
                                   capture_output=True, text=True, timeout=120)
                self.assertNotEqual(r.returncode, 0); self.assertIn("not a usable", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()


class PlainCommand(unittest.TestCase):
    def test_running_tuxsync_with_no_command_opens_the_tray(self):
        from cleardrive import cli
        seen = []
        orig_tray, orig_paths = cli.cmd_tray, cli.Paths.default
        try:
            cli.cmd_tray = lambda a, p: seen.append(a.cmd) or 0
            cli.Paths.default = staticmethod(lambda: Paths(Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())))
            self.assertEqual(cli.main([]), 0)
        finally:
            cli.cmd_tray, cli.Paths.default = orig_tray, orig_paths
        self.assertEqual(seen, ["tray"])


class MissingQt(unittest.TestCase):
    def test_missing_qt_gives_advice_not_a_traceback(self):
        import io
        from contextlib import redirect_stderr
        from cleardrive import cli, qt
        with patch.object(qt, "available", return_value=False):
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(cli.cmd_tray(type("A", (), {"minimized": False})(), None), 3)
        self.assertIn("sudo apt install python3-pyqt6", err.getvalue()); self.assertIn("PySide6-Essentials", err.getvalue())

    def test_shim_prefers_pyside_then_falls_back_to_pyqt(self):
        import importlib
        from cleardrive import qt
        real = importlib.import_module

        def fake(name, *a, **k):
            if name.startswith("PySide6"):
                raise ImportError(name)
            return real(name, *a, **k)
        with patch.dict(os.environ, {}, clear=False), patch.object(qt.importlib, "import_module", fake):
            os.environ.pop("TUXSYNC_QT", None)
            try:
                found = qt._load()
            except ImportError:
                self.skipTest("PyQt6 not installed")
        self.assertEqual(found[0], "PyQt6")
        with patch.object(qt.importlib, "import_module", side_effect=ImportError("none")):
            os.environ.pop("TUXSYNC_QT", None)
            with self.assertRaises(ImportError):
                qt._load()
