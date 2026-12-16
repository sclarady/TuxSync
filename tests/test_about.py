# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""About section, user guide file and the commands/buttons that open it."""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SRC))
from cleardrive import about, __version__

import importlib.util
HAVE_QT = any(importlib.util.find_spec(n) is not None for n in ("PySide6", "PyQt6"))

GUIDE = SRC / "cleardrive" / "docs" / about.GUIDE_NAME


class AboutModule(unittest.TestCase):
    def test_developer_and_notice(self):
        self.assertEqual(about.DEVELOPER, "Shawn M. Clarady")
        text = about.about_text()
        self.assertIn("Shawn M. Clarady", text); self.assertIn(__version__, text)
        self.assertIn("not affiliated with", about.NOTICE)

    def test_guide_is_found_inside_the_package(self):
        self.assertTrue(GUIDE.is_file(), "build it with: python3 tools/build_guide.py")
        self.assertEqual(about.guide_path(), GUIDE)

    def test_missing_guide_is_reported_not_crashed(self):
        with patch.object(about, "guide_candidates", return_value=[Path("/nonexistent/x.pdf")]):
            self.assertIsNone(about.guide_path()); self.assertIn("not found", about.about_text())


class GuideFile(unittest.TestCase):
    """The guide must be a real, searchable PDF about this version."""
    @classmethod
    def setUpClass(cls):
        try:
            from pypdf import PdfReader
        except ImportError:
            raise unittest.SkipTest("pypdf not installed")
        cls.r = PdfReader(str(GUIDE))
        cls.text = "\n".join(p.extract_text() or "" for p in cls.r.pages)

    def test_text_is_searchable(self):
        for needle in ("Shawn M. Clarady", "About TuxSync", "Quick start", "Troubleshooting", "tuxsync guide"):
            self.assertIn(needle, self.text)
        self.assertGreater(len(self.text.split()), 5000)

    def test_version_and_metadata(self):
        self.assertIn(__version__, self.text)
        self.assertEqual(self.r.metadata.author, "Shawn M. Clarady"); self.assertIn("TuxSync", self.r.metadata.title)

    def test_has_bookmarks_and_every_page_has_text(self):
        self.assertGreater(len(self.r.outline), 15)
        for i, p in enumerate(self.r.pages):
            self.assertGreater(len((p.extract_text() or "").strip()), 80, f"page {i + 1} is nearly empty")


class AboutCommands(unittest.TestCase):
    def run_cli(self, *args):
        env = dict(os.environ, HOME=tempfile.mkdtemp(), PYTHONPATH=str(SRC))
        for k in [k for k in env if k.startswith("XDG_")]: del env[k]
        return subprocess.run([sys.executable, "-c", "import sys; from cleardrive.cli import main; sys.exit(main())", *args], env=env, capture_output=True, text=True, timeout=60)

    def test_about_command(self):
        r = self.run_cli("about")
        self.assertEqual(r.returncode, 0, r.stderr); self.assertIn("Developer: Shawn M. Clarady", r.stdout)

    def test_guide_print_path(self):
        r = self.run_cli("guide", "--print-path")
        self.assertEqual(r.returncode, 0, r.stderr); self.assertEqual(Path(r.stdout.strip()), GUIDE)


@unittest.skipUnless(HAVE_QT, "no Qt library installed")
class AboutWindow(unittest.TestCase):
    def test_about_card_and_button_open_the_guide(self):
        env = dict(os.environ, TUXSYNC_SRC=str(SRC), QT_QPA_PLATFORM="offscreen")
        r = subprocess.run([sys.executable, str(Path(__file__).with_name("ui_about.py"))], env=env, capture_output=True, text=True, timeout=120)
        line = [l for l in r.stdout.splitlines() if l.startswith("RESULT ")]
        self.assertTrue(line, r.stdout[-1500:] + r.stderr[-1500:])
        R = json.loads(line[0][7:])
        joined = "\n".join(R["labels"])
        self.assertIn("Developer: Shawn M. Clarady", joined); self.assertIn("About TuxSync", joined)
        self.assertEqual(R["buttons"], 1); self.assertEqual(R["opened"], [str(GUIDE)])
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
