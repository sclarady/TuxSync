# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Tray / background-process split: control channel, live settings reload, real daemon process."""
import json, os, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_engine import Env
from cleardrive import control
from cleardrive.cli import single_instance, cmd_daemon
from cleardrive.config import Config, Paths
from cleardrive.runner import Runner


def wait(cond, sec=10):
    end = time.time() + sec
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class Harness:
    """A Runner + control server on a fake Drive, like the real background process."""
    def __init__(self, **cfg):
        self.e = Env(interval=10, **cfg)
        self.e.cfg.save(self.e.paths)
        self.runner = Runner(self.e.cfg, self.e.paths, lambda: self.e.drive)
        self.server = control.ControlServer(self.e.paths, self.runner)
        self.server.start()
        self.thread = threading.Thread(target=self.runner.run_forever, daemon=True)
        self.thread.start()
        assert wait(lambda: self.runner.status["state"] == "idle")

    def settled(self):
        before = self.runner.status.get("last_sync"), self.runner.status["state"]
        return lambda: self.runner.status["state"] == "idle"

    def close(self):
        self.runner.shutdown(); self.thread.join(5); self.server.stop(); self.e.cleanup()


class ControlChannel(unittest.TestCase):
    def setUp(self):
        self.h = Harness(mode="two-way"); self.addCleanup(self.h.close)
        self.paths = self.h.e.paths

    def test_ping_and_unknown_command(self):
        self.assertTrue(control.is_running(self.paths))
        self.assertEqual(control.send(self.paths, "ping")["pid"], os.getpid())
        self.assertFalse(control.send(self.paths, "format-disk")["ok"])

    def test_not_reachable_returns_none(self):
        other = Paths(Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()))
        self.assertIsNone(control.send(other, "ping")); self.assertFalse(control.is_running(other))

    def test_socket_is_private(self):
        mode = os.stat(control._addr(self.paths)).st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_pause_resume_sync_now_and_status_file(self):
        d, e = self.h.e.drive, self.h.e
        self.assertTrue(control.send(self.paths, "pause")["ok"])
        self.assertTrue(wait(lambda: control.read_status(self.paths).get("paused") is True))
        d.put("while-paused.txt", b"p"); control.send(self.paths, "sync_now"); time.sleep(0.7)
        self.assertFalse((e.root / "while-paused.txt").exists())
        control.send(self.paths, "resume")
        self.assertTrue(wait(lambda: (e.root / "while-paused.txt").exists()))
        self.assertTrue(wait(lambda: control.read_status(self.paths).get("paused") is False))
        d.put("now.txt", b"n"); control.send(self.paths, "sync_now")
        self.assertTrue(wait(lambda: (e.root / "now.txt").exists()))
        self.assertEqual(control.read_status(self.paths)["pid"], os.getpid())

    def test_shutdown_command_stops_the_runner(self):
        control.send(self.paths, "shutdown")
        self.h.thread.join(5); self.assertFalse(self.h.thread.is_alive())


class LiveSettings(unittest.TestCase):
    def test_changed_settings_apply_without_restart(self):
        h = Harness(mode="download", propagate_deletes=False); self.addCleanup(h.close)
        e, paths = h.e, h.e.paths
        e.w("mine.txt", "m"); control.send(paths, "sync_now"); time.sleep(1.0)
        self.assertTrue(wait(lambda: h.runner.status["state"] == "idle"))
        self.assertIsNone(e.drive.find("mine.txt"))                        # download mode never uploads
        c = Config.load(paths); c.mode = "two-way"; c.save(paths)          # what the tray's Save button does
        self.assertTrue(control.send(paths, "reload")["ok"])
        self.assertTrue(wait(lambda: e.drive.read("mine.txt") == b"m"))
        self.assertEqual(h.runner.cfg.mode, "two-way")

    def test_broken_settings_file_keeps_old_settings_and_syncing(self):
        h = Harness(mode="two-way"); self.addCleanup(h.close)
        e, paths = h.e, h.e.paths
        paths.config_file.write_text("{ this is not json")
        control.send(paths, "reload"); time.sleep(0.5)
        e.drive.put("web.txt", b"w"); control.send(paths, "sync_now")
        self.assertTrue(wait(lambda: (e.root / "web.txt").exists()))
        self.assertEqual(h.runner.cfg.mode, "two-way"); self.assertTrue(h.thread.is_alive())
        paths.config_file.write_text(json.dumps({"mode": "nonsense"}))     # valid JSON, invalid value
        control.send(paths, "reload"); time.sleep(0.5)
        self.assertEqual(h.runner.cfg.mode, "two-way")

    def test_missing_settings_file_is_ignored_not_replaced_by_defaults(self):
        h = Harness(mode="two-way"); self.addCleanup(h.close)
        h.e.paths.config_file.unlink()
        control.send(h.e.paths, "reload"); time.sleep(0.5)
        self.assertEqual(h.runner.cfg.mode, "two-way"); self.assertEqual(h.runner.cfg.root, str(h.e.root))

    def test_manual_edit_is_picked_up_on_the_next_wake(self):
        h = Harness(mode="download", propagate_deletes=False); self.addCleanup(h.close)
        c = Config.load(h.e.paths); c.mode = "backup"; c.save(h.e.paths)   # edited by hand, no command sent
        h.runner.sync_now()
        self.assertTrue(wait(lambda: h.runner.cfg.mode == "backup"))


class Locks(unittest.TestCase):
    def test_tray_and_daemon_locks_do_not_collide(self):
        e = Env(); self.addCleanup(e.cleanup)
        daemon = single_instance(e.paths); tray = single_instance(e.paths, "tray.lock")
        self.assertIsNotNone(daemon); self.assertIsNotNone(tray)
        self.assertIsNone(single_instance(e.paths)); self.assertIsNone(single_instance(e.paths, "tray.lock"))

    def test_second_daemon_exits_quietly_with_success(self):
        e = Env(); self.addCleanup(e.cleanup)
        held = single_instance(e.paths)
        self.assertIsNotNone(held)
        self.assertEqual(cmd_daemon(type("A", (), {"wait_for_signin": True})(), e.paths), 0)

    def test_ensure_daemon_spawns_once_and_waits_until_it_answers(self):
        e = Env(); self.addCleanup(e.cleanup)
        spawned = []
        servers = []
        def fake_spawn(paths):
            spawned.append(1)
            r = Runner(e.cfg, paths, lambda: e.drive); s = control.ControlServer(paths, r); s.start(); servers.append(s)
        self.assertTrue(control.ensure_daemon(e.paths, spawn=fake_spawn, wait=3, interval=0.05))
        self.assertTrue(control.ensure_daemon(e.paths, spawn=fake_spawn, wait=3, interval=0.05))
        self.assertEqual(len(spawned), 1)                                  # already running the second time
        servers[0].stop()
        self.assertFalse(control.ensure_daemon(e.paths, spawn=lambda p: None, wait=0.3, interval=0.05))


class RealDaemonProcess(unittest.TestCase):
    """Start `cleardrive daemon --wait-for-signin` as a separate process, like the tray does."""
    def test_lifecycle_signed_out_then_commands_then_stop(self):
        with tempfile.TemporaryDirectory() as home:
            env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")}
            env.update(HOME=home, PYTHONPATH=str(Path(__file__).resolve().parent.parent))
            paths = Paths(Path(home, ".config/cleardrive"), Path(home, ".local/share/cleardrive"),
                          Path(home, ".local/state/cleardrive"))
            cmd = [sys.executable, "-m", "cleardrive.cli"]
            proc = subprocess.Popen(cmd + ["daemon", "--wait-for-signin"], env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.addCleanup(lambda: proc.poll() is None and proc.kill())
            self.assertTrue(wait(lambda: control.is_running(paths), 15), "daemon never answered")
            # signed out: it must stay alive and report that the user has to sign in
            self.assertTrue(wait(lambda: control.read_status(paths).get("auth_failed") is True, 15))
            self.assertIsNone(proc.poll())
            self.assertEqual(control.read_status(paths)["state"], "error")
            # a second daemon exits quietly instead of fighting for the lock
            second = subprocess.run(cmd + ["daemon", "--wait-for-signin"], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(second.returncode, 0); self.assertIn("already", second.stdout)
            # CLI control + status
            r = subprocess.run(cmd + ["control", "ping"], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "OK"))
            self.assertTrue(control.send(paths, "signed_in")["ok"])        # still signed out: it fails again, stays alive
            self.assertTrue(wait(lambda: control.read_status(paths).get("auth_failed") is True))
            st = subprocess.run(cmd + ["status"], env=env, capture_output=True, text=True, timeout=30)
            self.assertIn("running", st.stdout); self.assertNotIn("not running", st.stdout)
            # stop
            r = subprocess.run(cmd + ["control", "stop"], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0)
            self.assertEqual(proc.wait(15), 0)
            self.assertFalse(control.is_running(paths))
            r = subprocess.run(cmd + ["control", "ping"], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 1); self.assertIn("not running", r.stdout)

    def test_systemd_style_daemon_exits_78_when_signed_out(self):
        with tempfile.TemporaryDirectory() as home:
            env = {k: v for k, v in os.environ.items() if not k.startswith("XDG_")}
            env.update(HOME=home, PYTHONPATH=str(Path(__file__).resolve().parent.parent))
            r = subprocess.run([sys.executable, "-m", "cleardrive.cli", "daemon"], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 78)


if __name__ == "__main__":
    unittest.main()
