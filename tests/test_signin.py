# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
import sys, threading, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_engine import Env
from cleardrive import drive as drive_mod
from cleardrive.drive import GoogleDrive, SignInRequired, AuthRequired
from cleardrive.runner import Runner


def wait(cond, sec=8):
    end = time.time() + sec
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


class SignInTest(unittest.TestCase):
    def test_not_signed_in_raises_signin_required(self):
        e = Env(); self.addCleanup(e.cleanup)
        d = GoogleDrive(e.paths)
        self.assertFalse(d.signed_in())
        with self.assertRaises(SignInRequired) as cm:
            d.credentials()
        self.assertIn("Not signed in", str(cm.exception))

    def test_client_file_prefers_user_override_then_bundled(self):
        e = Env(); self.addCleanup(e.cleanup)
        d = GoogleDrive(e.paths)
        orig = drive_mod.BUNDLED_CLIENT
        try:
            drive_mod.BUNDLED_CLIENT = Path(e.paths.config_dir, "no-such-bundled.json")
            self.assertIsNone(d.client_file())
            with self.assertRaises(AuthRequired) as cm:
                GoogleDrive(e.paths, interactive=True).credentials()
            self.assertNotIsInstance(cm.exception, SignInRequired)
            bundled = Path(e.paths.config_dir, "bundled.json"); bundled.parent.mkdir(parents=True, exist_ok=True)
            bundled.write_text("{}")
            drive_mod.BUNDLED_CLIENT = bundled
            self.assertEqual(d.client_file(), bundled)
            e.paths.client_secret.write_text("{}")
            self.assertEqual(d.client_file(), e.paths.client_secret)
        finally:
            drive_mod.BUNDLED_CLIENT = orig


class RunnerSignInTest(unittest.TestCase):
    def test_gui_runner_waits_for_signin_then_recovers(self):
        e = Env(interval=10); self.addCleanup(e.cleanup)
        e.drive.put("hello.txt", b"hi")
        state = {"signed_in": False}

        def factory():
            if not state["signed_in"]:
                raise SignInRequired("Not signed in (test)")
            return e.drive
        r = Runner(e.cfg, e.paths, factory)
        t = threading.Thread(target=r.run_forever, daemon=True); t.start()
        self.assertTrue(wait(lambda: r.auth_failed and r.status["state"] == "error"))
        time.sleep(0.5)
        self.assertTrue(t.is_alive(), "runner thread must stay alive while waiting for sign-in")
        state["signed_in"] = True
        r.signed_in()
        self.assertTrue(wait(lambda: (e.root / "hello.txt").exists()))
        self.assertTrue(wait(lambda: r.status["state"] == "idle"))
        self.assertFalse(r.auth_failed)
        r.shutdown(); t.join(5)

    def test_daemon_runner_exits_on_auth_failure(self):
        e = Env(interval=10); self.addCleanup(e.cleanup)

        def factory():
            raise SignInRequired("Not signed in (test)")
        r = Runner(e.cfg, e.paths, factory)
        r.exit_on_auth_failure = True
        t = threading.Thread(target=r.run_forever, daemon=True); t.start()
        t.join(8)
        self.assertFalse(t.is_alive())
        self.assertTrue(r.auth_failed)
        self.assertEqual(r.status["state"], "error")


if __name__ == "__main__":
    unittest.main()
