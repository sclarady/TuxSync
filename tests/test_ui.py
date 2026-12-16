# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""The control window: status text, theme/icons, and the real window driven offscreen."""
import importlib.util, json, os, subprocess, sys, unittest
from datetime import datetime, timedelta
from pathlib import Path
SRC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SRC))
from cleardrive import tray, theme

HAVE_QT = any(importlib.util.find_spec(n) is not None for n in ("PySide6", "PyQt6"))


class StatusText(unittest.TestCase):
    def test_next_check_wording(self):
        now = datetime(2026, 12, 9, 12, 0, 0)
        f = lambda s: tray.next_check_text((now + timedelta(seconds=s)).isoformat(), now)
        self.assertEqual(f(2), "checking again now"); self.assertEqual(f(30), "next check in under a minute")
        self.assertEqual(f(60), "next check in 1 min"); self.assertEqual(f(300), "next check in 5 min")
        self.assertEqual(f(3600), "next check in 60 min"); self.assertEqual(tray.next_check_text(None), ""); self.assertEqual(tray.next_check_text("junk"), "")

    def test_summaries(self):
        nxt = (datetime.now() + timedelta(minutes=5, seconds=2)).isoformat()
        v = tray.summarize({"state": "idle", "last_sync": "2026-12-09T14:32:10", "next_check": nxt})
        self.assertEqual((v["kind"], v["head"]), ("ok", "Up to date")); self.assertIn("last checked 14:32", v["sub"]); self.assertIn("next check in 5 min", v["sub"])
        v = tray.summarize({"state": "syncing", "progress": {"direction": "upload", "path": "a/b/c.txt", "done": 1, "total": 4}})
        self.assertEqual((v["kind"], v["head"], v["sub"]), ("busy", "Uploading c.txt", "25%"))
        v = tray.summarize({"state": "attention", "last_result": {"held": 3, "errors": 1, "conflicts": 2}})
        self.assertEqual(v["kind"], "warn"); self.assertIn("3 pending deletions", v["sub"])
        self.assertEqual(tray.summarize({"state": "error", "error": "boom"})["kind"], "bad")
        self.assertEqual(tray.summarize({"state": "signed_out", "signed_out": True})["head"], "Signed out")
        self.assertEqual(tray.summarize({"state": "idle"}, alive=False)["head"], "Background sync stopped — restarting…")
        v = tray.summarize({"state": "error", "account_mismatch": True, "error": "different account"})
        self.assertEqual((v["kind"], v["head"], v["sub"]), ("bad", "Different Google account", "different account"))
        self.assertEqual(tray.summarize({"state": "error", "auth_failed": True, "error": "x"})["head"], "Please sign in again")
        self.assertEqual(tray.summarize({})["head"], "Starting…")

    def test_sync_progress_summary(self):
        syncing = lambda **k: tray.summarize({"state": "syncing", **k})
        v = syncing()
        self.assertTrue(v["indeterminate"]); self.assertIsNone(v["fraction"]); self.assertIn("Checking", v["sub"])
        v = syncing(overall={"done": 0, "total": 100})
        self.assertEqual((v["fraction"], v["indeterminate"]), (0.0, False)); self.assertIn("0 of 100 done", v["sub"])
        v = syncing(overall={"done": 50, "total": 100}, progress={"direction": "download", "path": "a/b.jpg", "done": 1, "total": 2})
        self.assertAlmostEqual(v["fraction"], 0.505); self.assertEqual(v["head"], "Downloading b.jpg"); self.assertIn("50 of 100 done · 50%", v["sub"])
        v = syncing(overall={"done": 100, "total": 100}, progress={"direction": "upload", "path": "x", "done": 9, "total": 3})
        self.assertEqual(v["fraction"], 1.0)                     # never past 100%
        v = syncing(progress={"direction": "upload", "path": "a/b/c.txt", "done": 1, "total": 4})
        self.assertEqual((v["head"], v["sub"], v["fraction"]), ("Uploading c.txt", "25%", 0.25))
        for state in ("idle", "attention", "offline", "paused", "error"):
            v = tray.summarize({"state": state, "overall": {"done": 3, "total": 9}})
            self.assertIsNone(v["fraction"], state); self.assertFalse(v["indeterminate"], state)

    def test_every_state_has_a_style_and_a_drawable_icon(self):
        for state in tray.LABELS:
            kind, glyph = theme.style_for(state)
            self.assertIn(kind, theme.KINDS)
        self.assertEqual(theme.style_for("nonsense")[0], "idle")


@unittest.skipUnless(HAVE_QT, "no Qt library installed")
class Theme(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from cleardrive.qt import QtWidgets as W
        cls.app = W.QApplication.instance() or W.QApplication([])

    def test_progress_color_runs_from_blue_to_green(self):
        self.assertEqual(theme.progress_color(0), theme.KINDS["busy"].upper()); self.assertEqual(theme.progress_color(1), theme.KINDS["ok"].upper())
        self.assertEqual(theme.progress_color(-5), theme.progress_color(0)); self.assertEqual(theme.progress_color(9), theme.progress_color(1))
        mid = theme.progress_color(0.5)
        self.assertNotIn(mid, (theme.progress_color(0), theme.progress_color(1)))
        r, g, b = (int(mid[i:i + 2], 16) for i in (1, 3, 5))
        self.assertTrue(min(0x34, 0x4C) <= r <= max(0x34, 0x4C) and min(0x8D, 0xA8) <= g <= max(0x8D, 0xA8))
        self.assertIn(mid, theme.progress_card_qss(0.5)); self.assertIn("rgba(", theme.progress_card_qss(0.5))
        self.assertIn(mid, theme.progress_bar_qss(0.5))

    def test_icons_draw_something_in_every_color(self):
        from cleardrive.qt import QtGui
        names = ["sync", "pause", "play", "folder", "globe", "user", "signout", "switch", "log", "box", "warning", "check",
                 "cross", "plus", "minus", "edit", "clock", "shield", "clockwise", "trash", "cloud", "book"]
        for n in names:
            img = theme.icon(n, "#ffffff").pixmap(24, 24).toImage()
            opaque = sum(1 for x in range(img.width()) for y in range(img.height()) if QtGui.QColor(img.pixel(x, y)).alpha() > 40)
            self.assertGreater(opaque, 15, n)
        self.assertFalse(theme.badge("check", theme.KINDS["ok"]).isNull())

    def test_stylesheet_and_muted_color_follow_the_palette(self):
        from cleardrive.qt import QtGui
        light, dark = QtGui.QPalette(), QtGui.QPalette()
        light.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor("#f0f0f0")); light.setColor(QtGui.QPalette.ColorRole.WindowText, QtGui.QColor("#202020"))
        dark.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor("#26282c")); dark.setColor(QtGui.QPalette.ColorRole.WindowText, QtGui.QColor("#e6e8eb"))
        self.assertFalse(theme.is_dark(light)); self.assertTrue(theme.is_dark(dark))
        ml, md = QtGui.QColor(theme.muted_color(light)), QtGui.QColor(theme.muted_color(dark))
        self.assertLess(ml.lightness(), 160); self.assertGreater(md.lightness(), 120)     # readable on each background
        qss = theme.stylesheet(light)
        self.assertIn(theme.muted_color(light), qss); self.assertNotIn("palette(mid)", qss)


@unittest.skipUnless(HAVE_QT, "no Qt library installed")
class RealWindow(unittest.TestCase):
    def test_interval_signout_and_account_switch_through_the_real_window(self):
        env = dict(os.environ, TUXSYNC_SRC=str(SRC), QT_QPA_PLATFORM="offscreen")
        r = subprocess.run([sys.executable, str(Path(__file__).with_name("ui_smoke.py"))], env=env, capture_output=True, text=True, timeout=120)
        line = [l for l in r.stdout.splitlines() if l.startswith("RESULT ")]
        self.assertTrue(line, r.stdout[-1500:] + r.stderr[-1500:])
        R = json.loads(line[0][7:])
        self.assertTrue(R["account_label_shown"])
        self.assertEqual(R["interval_initial_minutes"], [1, 1]); self.assertEqual(R["interval_range"], [1, 60])
        self.assertTrue(R["slider_follows_spin"])
        self.assertEqual(R["interval_saved_seconds"], 420); self.assertTrue(R["interval_reload_sent"])      # 7 minutes, applied live
        self.assertEqual(R["slider_max_saved_seconds"], 3600)                                               # 60 minutes
        self.assertEqual(R["sign_out_command"], ["sign_out_revoke"])                                         # box was ticked in the fake
        self.assertEqual(R["same_account_message"], ["Same account"]); self.assertTrue(R["same_account_state_unchanged"])
        self.assertEqual(R["switched_account"], "B"); self.assertTrue(R["switched_folder"]); self.assertEqual(R["switched_mode"], "download")
        self.assertTrue(R["locations_paused"]); self.assertTrue(R["old_history_parked"]); self.assertTrue(R["new_token_installed"])
        self.assertTrue(R["old_folder_untouched"]); self.assertEqual(R["switch_message"], ["Account switched"])
        self.assertEqual(R["daemon_sequence"], ["quiesce", "reload", "signed_in"])
        self.assertTrue(R["label_after_switch"])


@unittest.skipUnless(HAVE_QT, "no Qt library installed")
class ProgressCard(unittest.TestCase):
    def test_status_card_shows_progress_and_turns_green(self):
        env = dict(os.environ, TUXSYNC_SRC=str(SRC), QT_QPA_PLATFORM="offscreen")
        r = subprocess.run([sys.executable, str(Path(__file__).with_name("ui_progress.py"))], env=env, capture_output=True, text=True, timeout=120)
        line = [l for l in r.stdout.splitlines() if l.startswith("RESULT ")]
        self.assertTrue(line, r.stdout[-1500:] + r.stderr[-1500:])
        R = json.loads(line[0][7:])
        self.assertFalse(R["idle"]["bar_visible"]); self.assertEqual(R["idle"]["card_qss"], "")
        self.assertTrue(R["checking"]["bar_visible"]); self.assertEqual(R["checking"]["bar_range"], [0, 0])      # busy animation
        self.assertEqual(R["start"]["bar_value"], 0); self.assertIn(theme.progress_color(0), R["start"]["card_qss"])
        self.assertEqual(R["middle"]["bar_value"], 505); self.assertEqual(R["middle"]["head"], "Downloading trip.jpg")
        self.assertIn(theme.progress_color(0.505), R["middle"]["card_qss"]); self.assertIn("50 of 100 done", R["middle"]["sub"])
        self.assertEqual(R["nearly"]["bar_value"], 950); self.assertIn(theme.progress_color(0.95), R["nearly"]["card_qss"])
        self.assertNotEqual(R["start"]["card_qss"], R["nearly"]["card_qss"])
        self.assertFalse(R["done"]["bar_visible"]); self.assertEqual(R["done"]["card_qss"], "")                  # back to the plain green card
        self.assertEqual(R["done"]["head"], "Up to date")
        self.assertNotIn("Traceback", r.stderr)


@unittest.skipUnless(HAVE_QT, "no Qt library installed")
class FirstRun(unittest.TestCase):
    def test_welcome_window_signs_in_closes_and_the_app_carries_on(self):
        env = dict(os.environ, TUXSYNC_SRC=str(SRC), QT_QPA_PLATFORM="offscreen")
        r = subprocess.run([sys.executable, str(Path(__file__).with_name("ui_firstrun.py"))], env=env, capture_output=True, text=True, timeout=120)
        line = [l for l in r.stdout.splitlines() if l.startswith("RESULT ")]
        self.assertTrue(line, r.stdout[-1500:] + r.stderr[-1500:])
        R = json.loads(line[0][7:])
        self.assertTrue(R["wizard_seen"]); self.assertTrue(R["wizard_closed"], "the welcome window must close after sign-in")
        self.assertTrue(R["main_window_built"]); self.assertTrue(R["token_saved"]); self.assertEqual(R["account_recorded"], "A")
        self.assertTrue(R["autostart_on"]); self.assertTrue(R["daemon_started"])
        self.assertNotIn("NameError", r.stderr)


if __name__ == "__main__":
    unittest.main()
