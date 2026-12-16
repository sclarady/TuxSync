# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
import json, os, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_engine import Env
from cleardrive.runner import Runner


class RunnerTest(unittest.TestCase):
    def test_background_loop_syncs_on_wake_pause_and_recovers(self):
        e = Env(interval=10); self.addCleanup(e.cleanup)
        e.drive.put("from-web.txt", b"web")
        r = Runner(e.cfg, e.paths, lambda: e.drive)
        t = threading.Thread(target=r.run_forever, daemon=True); t.start()
        def wait(cond, sec=8):
            end = time.time() + sec
            while time.time() < end:
                if cond(): return True
                time.sleep(0.1)
            return False
        self.assertTrue(wait(lambda: (e.root / "from-web.txt").exists()))
        self.assertTrue(wait(lambda: r.status["state"] == "idle"))
        r.pause(); e.drive.put("while-paused.txt", b"p"); r.sync_now(); time.sleep(0.6)
        self.assertFalse((e.root / "while-paused.txt").exists())
        r.resume(); self.assertTrue(wait(lambda: (e.root / "while-paused.txt").exists()))
        e.drive.fail_download = IOError("offline"); e.drive.put("flaky.txt", b"f"); r.sync_now()
        self.assertTrue(wait(lambda: r.status["state"] == "attention"))
        e.drive.fail_download = None; r.sync_now()
        self.assertTrue(wait(lambda: (e.root / "flaky.txt").exists()))
        r.shutdown(); t.join(5)
        self.assertEqual(json.loads(e.paths.status_file.read_text())["state"], "stopped")


class OverallProgress(unittest.TestCase):
    def test_engine_counts_items_and_runner_clears_it_afterwards(self):
        e = Env(); self.addCleanup(e.cleanup)
        for i in range(5): e.drive.put(f"d/f{i}.txt", b"x%d" % i)
        e.w("up.txt", "u")
        calls = []
        from cleardrive.engine import Engine
        Engine(e.cfg, e.paths, e.drive, overall=lambda d, t: calls.append((d, t))).sync_once()
        self.assertTrue(calls and calls[0][0] == 0)
        total = calls[0][1]; self.assertGreaterEqual(total, 7)                 # folder, 5 downloads, 1 upload
        self.assertEqual([c[0] for c in calls], list(range(total + 1)))           # counts up one item at a time
        self.assertTrue(all(t == total for _, t in calls)); self.assertEqual(calls[-1], (total, total))
        calls.clear()
        Engine(e.cfg, e.paths, e.drive, overall=lambda d, t: calls.append((d, t))).sync_once()
        self.assertEqual(calls, [])                                           # nothing to do: no bar flashes up
        calls.clear()
        Engine(e.cfg, e.paths, e.drive, overall=lambda d, t: calls.append((d, t))).sync_once(dry_run=True)
        self.assertEqual(calls, [])

    def test_runner_publishes_overall_progress_and_drops_it_when_finished(self):
        e = Env(); self.addCleanup(e.cleanup)
        for i in range(4): e.drive.put(f"f{i}.txt", b"x")
        r = Runner(e.cfg, e.paths, lambda: e.drive)
        seen = []
        orig = r._set
        def spy(**kw):
            orig(**kw); seen.append((r.status.get("state"), r.status.get("overall")))
        r._set = spy
        r._one_pass()
        self.assertTrue(any(s == "syncing" and o and o["total"] >= 4 for s, o in seen), seen[-6:])
        self.assertIsNone(r.status["overall"]); self.assertEqual(r.status["state"], "idle")
        self.assertIsNone(json.loads(e.paths.status_file.read_text())["overall"])


class CliTest(unittest.TestCase):
    def run_cli(self, home, *args):
        env = dict(os.environ, HOME=home, XDG_CONFIG_HOME="", XDG_DATA_HOME="", XDG_STATE_HOME="")
        for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"): env.pop(k)
        return subprocess.run([sys.executable, "-m", "cleardrive.cli", *args], env=dict(env, PYTHONPATH=str(Path(__file__).resolve().parent.parent)),
                              capture_output=True, text=True)

    def test_setup_status_reset(self):
        with tempfile.TemporaryDirectory() as home:
            bad = Path(home, "bad.json"); bad.write_text('{"web": {}}')
            r = self.run_cli(home, "setup", "--client-secret", str(bad)); self.assertNotEqual(r.returncode, 0)
            good = Path(home, "good.json"); good.write_text('{"installed": {"client_id": "x", "client_secret": "y"}}')
            r = self.run_cli(home, "setup", "--client-secret", str(good), "--folder", f"{home}/GD", "--mode", "backup", "--interval", "30")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(oct(Path(home, ".config/cleardrive/client_secret.json").stat().st_mode & 0o777), "0o600")
            r = self.run_cli(home, "status"); self.assertIn("backup", r.stdout); self.assertIn("not running", r.stdout)
            r = self.run_cli(home, "setup", "--mode", "nonsense"); self.assertNotEqual(r.returncode, 0)
            r = self.run_cli(home, "sync"); self.assertEqual(r.returncode, 2); self.assertIn("Not signed in", r.stderr + r.stdout)
            r = self.run_cli(home, "reset"); self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
