# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""3.7.0: sync interval, account guard, sign-out, and switching Google accounts."""
import io, json, os, stat, sys, tempfile, threading, time, unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_engine import Env
from test_split import Harness, wait
from fake_drive import FakeDrive
from cleardrive import account, cli, control
from cleardrive.config import Config, Paths, minutes_to_seconds, seconds_to_minutes
from cleardrive.drive import GoogleDrive
from cleardrive.engine import Engine
from cleardrive.runner import Runner, retry_delay


class AcctDrive(FakeDrive):
    """A fake Drive that also says who is signed in."""
    def __init__(self, ident="A", email=None):
        super().__init__()
        self.who = {"id": ident, "email": email or f"{ident.lower()}@example.com", "name": f"User {ident}"}

    def identity(self):
        return self.who


def acct(ident):
    return {"id": ident, "email": f"{ident.lower()}@example.com", "name": f"User {ident}"}


def start(env, drive):
    env.drive = drive
    r = Runner(env.cfg, env.paths, lambda: drive)
    t = threading.Thread(target=r.run_forever, daemon=True); t.start()
    return r, t


def stop(r, t):
    r.shutdown(); t.join(5)


class IntervalSettings(unittest.TestCase):
    def test_minutes_conversion_and_clamping(self):
        self.assertEqual(minutes_to_seconds(1), 60); self.assertEqual(minutes_to_seconds(60), 3600)
        self.assertEqual(seconds_to_minutes(60), 1); self.assertEqual(seconds_to_minutes(3600), 60)
        self.assertEqual(seconds_to_minutes(90), 2)               # rounds
        self.assertEqual(seconds_to_minutes(10), 1)               # clamped up
        self.assertEqual(seconds_to_minutes(86400), 60)           # clamped down
        for m in range(1, 61):                                    # every minute value is valid and round-trips
            c = Config(interval=minutes_to_seconds(m)); c.validate(); self.assertEqual(seconds_to_minutes(c.interval), m)

    def test_retry_delay_is_gentle_even_with_long_intervals(self):
        self.assertEqual(retry_delay(60, 0), 60); self.assertEqual(retry_delay(3600, 0), 3600)
        self.assertEqual([retry_delay(60, n) for n in range(1, 6)], [120, 240, 480, 900, 900])   # unchanged for 1 minute
        self.assertEqual(retry_delay(3600, 1), 120)               # a dropped connection is retried in 2 min, not an hour
        self.assertLessEqual(retry_delay(3600, 6), 900)
        self.assertEqual(retry_delay(10, 1), 20)

    def test_interval_applies_live_and_next_check_is_published(self):
        h = Harness(); self.addCleanup(h.close)
        self.assertEqual(h.runner.status["interval"], 10)
        self.assertTrue(wait(lambda: h.runner.status.get("next_check")))
        c = Config.load(h.e.paths); c.interval = minutes_to_seconds(5); c.save(h.e.paths)
        self.assertTrue(control.send(h.e.paths, "reload")["ok"])
        self.assertTrue(wait(lambda: h.runner.status["interval"] == 300))
        self.assertEqual(h.runner.cfg.interval, 300)
        nxt = time.mktime(time.strptime(h.runner.status["next_check"], "%Y-%m-%dT%H:%M:%S")) - time.time()
        self.assertTrue(wait(lambda: 240 < time.mktime(time.strptime(h.runner.status["next_check"], "%Y-%m-%dT%H:%M:%S")) - time.time() <= 300))

    def test_cli_setup_minutes(self):
        e = Env(); self.addCleanup(e.cleanup)
        orig = cli.Paths.default; cli.Paths.default = staticmethod(lambda: e.paths)
        try:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["setup", "--interval-minutes", "7"]), 0)
            self.assertEqual(Config.load(e.paths).interval, 420)
            with redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["setup", "--interval-minutes", "61"]), 2)
                self.assertEqual(cli.main(["setup", "--interval-minutes", "0"]), 0)    # 0 = not given
            self.assertEqual(Config.load(e.paths).interval, 420)
        finally:
            cli.Paths.default = orig


class AccountGuard(unittest.TestCase):
    def test_first_pass_records_the_account_then_a_different_one_is_refused(self):
        e = Env(interval=10); self.addCleanup(e.cleanup)
        e.paths.config_dir.mkdir(parents=True, exist_ok=True); e.paths.token.write_text('{"refresh_token": "t"}')   # signed in
        d = AcctDrive("A"); d.put("a-file.txt", b"A's data")
        r, t = start(e, d)
        self.assertTrue(wait(lambda: r.status["state"] == "idle")); stop(r, t)
        self.assertEqual(account.read(e.paths)["id"], "A")
        self.assertEqual(e.r("a-file.txt"), b"A's data")
        # the very same folder and history, but now somebody signed in as B
        b = AcctDrive("B"); b.put("b-secret.txt", b"B's data")
        r, t = start(e, b)
        self.assertTrue(wait(lambda: r.status["state"] == "error")); stop(r, t)
        self.assertTrue(r.status["account_mismatch"])
        self.assertIn("a@example.com", r.status["error"]); self.assertIn("b@example.com", r.status["error"])
        self.assertIsNone(e.r("b-secret.txt"))                                   # nothing from B arrived
        self.assertEqual(e.r("a-file.txt"), b"A's data")                         # nothing of A's was removed
        self.assertNotIn("a-file.txt", b.tree())                                 # and nothing of A's went up to B

    def test_unknown_identity_never_blocks_syncing(self):
        e = Env(interval=10); self.addCleanup(e.cleanup)
        d = AcctDrive("A"); d.identity = lambda: None; d.put("x.txt", b"x")
        r, t = start(e, d)
        self.assertTrue(wait(lambda: r.status["state"] == "idle")); stop(r, t)
        self.assertEqual(e.r("x.txt"), b"x"); self.assertIsNone(account.read(e.paths))

    def test_drives_without_identity_are_unaffected(self):
        e = Env(interval=10); self.addCleanup(e.cleanup)
        e.drive.put("x.txt", b"x")
        r, t = start(e, e.drive)
        self.assertTrue(wait(lambda: r.status["state"] == "idle")); stop(r, t)
        self.assertEqual(e.r("x.txt"), b"x")

    def test_a_new_sign_in_is_rechecked_without_restarting(self):
        e = Env(interval=10); self.addCleanup(e.cleanup)
        d = AcctDrive("A"); r, t = start(e, d)
        self.assertTrue(wait(lambda: r.status["state"] == "idle"))
        e.paths.token.parent.mkdir(parents=True, exist_ok=True)
        e.paths.token.write_text(json.dumps({"refresh_token": "one"})); r.sync_now()
        self.assertTrue(wait(lambda: r._checked_fp is not None))
        d.who = acct("B")                                  # someone runs 'tuxsync auth' as another account...
        e.paths.token.write_text(json.dumps({"refresh_token": "two"})); r.sync_now()   # ...which changes the token
        self.assertTrue(wait(lambda: r.status.get("account_mismatch"))); stop(r, t)


class UpgradeFrom36(unittest.TestCase):
    def test_existing_installation_keeps_syncing_and_records_its_account(self):
        e = Env(interval=10); self.addCleanup(e.cleanup)
        a = AcctDrive("A"); a.put("docs/keep.txt", b"keep"); a.put("pic.bin", b"\x00\x01")
        e.w("mine.txt", "local only"); e.drive = a
        e.settle()                                                 # 3.6.0 era: history exists, no account.json
        self.assertIsNone(account.read(e.paths)); self.assertTrue(e.paths.db.exists())
        e.paths.config_dir.mkdir(parents=True, exist_ok=True); e.paths.token.write_text('{"refresh_token": "t"}')
        before = e.local(); a.calls.clear()
        r, t = start(e, a)
        self.assertTrue(wait(lambda: r.status["state"] == "idle" and r.status.get("last_sync")))
        e.w("new-after-upgrade.txt", "n"); r.sync_now()
        self.assertTrue(wait(lambda: "new-after-upgrade.txt" in a.tree())); stop(r, t)
        self.assertEqual(account.read(e.paths)["id"], "A")        # recorded at the first sync
        self.assertEqual({k: v for k, v in e.local().items() if k not in ("new-after-upgrade.txt", ".directory")}, before)   # nothing changed
        self.assertEqual(a.calls["download"], 0); self.assertEqual(a.calls["trash"], 0)                 # nothing re-downloaded or deleted
        self.assertFalse([k for k in e.local() if "conflicted" in k])


class SignedOutStartup(unittest.TestCase):
    def test_background_process_starts_quietly_when_signed_out_on_purpose(self):
        e = Env(interval=10); self.addCleanup(e.cleanup)
        account.write(e.paths, acct("A"))                      # it has synced before, and there is no token now
        e.drive.put("x.txt", b"x")
        r, t = start(e, e.drive)
        self.assertTrue(wait(lambda: r.status["state"] == "signed_out")); time.sleep(0.5)
        self.assertFalse(r.status["auth_failed"]); self.assertIsNone(e.r("x.txt"))      # no pass, no nagging
        r.signed_in()
        self.assertTrue(wait(lambda: e.r("x.txt") == b"x")); stop(r, t)

    def test_systemd_service_still_exits_when_signed_out(self):
        e = Env(interval=10); self.addCleanup(e.cleanup)
        account.write(e.paths, acct("A"))
        from cleardrive.drive import SignInRequired
        def no_token(): raise SignInRequired("Not signed in")
        r = Runner(e.cfg, e.paths, no_token); r.exit_on_auth_failure = True
        t = threading.Thread(target=r.run_forever, daemon=True); t.start(); t.join(8)
        self.assertFalse(t.is_alive()); self.assertTrue(r.auth_failed)                  # unchanged: exit status 78 in cli.py


class Quiesce(unittest.TestCase):
    def test_quiesce_blocks_passes_until_release(self):
        h = Harness(); self.addCleanup(h.close)
        self.assertTrue(h.runner.quiesce())
        before = h.runner.status["last_sync"]; time.sleep(0.05)
        h.e.drive.put("new.txt", b"n"); control.send(h.e.paths, "sync_now"); time.sleep(0.8)
        self.assertEqual(h.runner.status["last_sync"], before); self.assertIsNone(h.e.r("new.txt"))
        h.runner.release()
        self.assertTrue(wait(lambda: h.e.r("new.txt") == b"n"))

    def test_quiesce_aborts_a_running_pass_and_waits_for_it(self):
        h = Harness(); self.addCleanup(h.close)
        gate = threading.Event(); real = h.e.drive.download
        def slow(*a, **k):
            gate.set(); time.sleep(0.4); return real(*a, **k)
        h.e.drive.download = slow
        for i in range(5):
            h.e.drive.put(f"f{i}.txt", b"x" * 10)
        h.runner.sync_now(); self.assertTrue(gate.wait(5))
        t0 = time.time(); self.assertTrue(h.runner.quiesce(wait=10))
        self.assertFalse(h.runner._pass_lock.locked())
        self.assertLess(time.time() - t0, 5)                                      # aborted, not waited out
        self.assertNotEqual(h.runner.status["state"], "syncing")
        h.runner.release()

    def test_control_commands_and_ping_stays_responsive(self):
        h = Harness(); self.addCleanup(h.close)
        self.assertTrue(control.send(h.e.paths, "quiesce", timeout=5)["ok"])
        self.assertTrue(control.is_running(h.e.paths))
        self.assertTrue(control.send(h.e.paths, "release")["ok"])


class SignOut(unittest.TestCase):
    def test_sign_out_removes_token_keeps_everything_else(self):
        h = Harness(); self.addCleanup(h.close)
        h.e.paths.token.parent.mkdir(parents=True, exist_ok=True); h.e.paths.token.write_text("{}")
        h.e.w("keep.txt", "mine"); h.runner.sync_now(); self.assertTrue(wait(lambda: h.e.drive.tree().get("keep.txt")))
        self.assertTrue(control.send(h.e.paths, "sign_out", timeout=10)["ok"])
        self.assertFalse(h.e.paths.token.exists())
        s = h.runner.status
        self.assertEqual((s["state"], s["signed_out"], s["auth_failed"]), ("signed_out", True, False))
        self.assertEqual(h.e.r("keep.txt"), b"mine"); self.assertTrue(h.e.paths.db.exists())
        h.e.w("later.txt", "x"); h.runner.sync_now(); time.sleep(0.6)
        self.assertNotIn("later.txt", h.e.drive.tree())                           # no syncing while signed out
        h.runner.signed_in()
        self.assertTrue(wait(lambda: "later.txt" in h.e.drive.tree()))
        self.assertFalse(h.runner.status["signed_out"])

    def test_revoke_only_when_asked(self):
        e = Env(); self.addCleanup(e.cleanup)
        e.paths.token.parent.mkdir(parents=True, exist_ok=True)
        calls = []
        e.paths.token.write_text("{}"); account.sign_out(e.paths, revoker=lambda f: calls.append(f))
        self.assertEqual(calls, []); self.assertFalse(e.paths.token.exists())
        e.paths.token.write_text("{}"); self.assertTrue(account.sign_out(e.paths, revoke=True, revoker=lambda f: calls.append(f) or True))
        self.assertEqual(len(calls), 1); self.assertFalse(e.paths.token.exists())

    def test_cli_signout_without_background_process(self):
        e = Env(); self.addCleanup(e.cleanup)
        e.paths.token.parent.mkdir(parents=True, exist_ok=True); e.paths.token.write_text("{}")
        orig = cli.Paths.default; cli.Paths.default = staticmethod(lambda: e.paths)
        try:
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(["signout"]), 0)
            self.assertFalse(e.paths.token.exists()); self.assertIn("not touched", out.getvalue())
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(cli.main(["account"]), 0)
            self.assertIn("Signed in: no", out.getvalue())
        finally:
            cli.Paths.default = orig


class Switching(unittest.TestCase):
    def setUp(self):
        self.e = Env(interval=10); self.addCleanup(self.e.cleanup)
        self.old = Path(self.e.cfg.root)
        self.newdir = self.e.tmp / "Drive - b"

    def run_once(self, drive):
        self.e.drive = drive
        return Engine(self.e.cfg, self.e.paths, drive).sync_once()

    def seed_account_a(self):
        a = AcctDrive("A"); a.put("a1.txt", b"A one"); a.put("docs/a2.txt", b"A two")
        self.e.w("local-only.txt", "from A's laptop session")
        self.run_once(a); self.run_once(a); account.write(self.e.paths, a.who)
        return a

    def test_switch_parks_history_gives_new_folder_and_never_mixes_files(self):
        a = self.seed_account_a()
        self.e.cfg.locations = [{"source": "/home/x/Documents", "paused": False}]
        self.e.cfg.save(self.e.paths)
        (self.e.paths.state_dir / "held.json").write_text("[]")
        info = account.switch(self.e.paths, self.e.cfg, acct("B"), str(self.newdir))
        # the old account's history is parked, not deleted
        parked = self.e.paths.accounts_dir / "A"
        self.assertTrue((parked / "state.db").exists()); self.assertTrue((parked / "held.json").exists())
        self.assertFalse(self.e.paths.db.exists()); self.assertFalse((self.e.paths.state_dir / "held.json").exists())
        # settings are safe for the new account
        cfg = Config.load(self.e.paths)
        self.assertEqual((cfg.root, cfg.mode, cfg.remote_root), (str(self.newdir.resolve()), "download", "root"))
        self.assertTrue(cfg.locations[0]["paused"]); self.assertEqual(info["paused_locations"], 1)
        self.assertEqual(account.read(self.e.paths)["id"], "B")
        # account A's folder is untouched
        self.assertEqual((self.old / "a1.txt").read_bytes(), b"A one"); self.assertTrue((self.old / "docs/a2.txt").exists())
        # syncing as B: only B's files arrive, and none of A's go up
        b = AcctDrive("B"); b.put("b1.txt", b"B one")
        self.e.cfg = cfg; self.e.root = self.newdir
        self.run_once(b); self.run_once(b)
        self.assertEqual((self.newdir / "b1.txt").read_bytes(), b"B one")
        self.assertEqual({k for k, v in b.tree().items() if v is not None}, {"b1.txt"})
        self.assertFalse((self.newdir / "a1.txt").exists())

    def test_switching_back_restores_the_old_folder_history_and_mode(self):
        a = self.seed_account_a()
        account.switch(self.e.paths, self.e.cfg, acct("B"), str(self.newdir))
        b = AcctDrive("B"); b.put("b1.txt", b"B one"); self.e.cfg = Config.load(self.e.paths); self.run_once(b)
        self.assertTrue(account.find_archive(self.e.paths, acct("A")))
        info = account.plan(self.e.paths, acct("A"))
        self.assertEqual(info["action"], "switch"); self.assertTrue(info["restore"])
        summary = account.switch(self.e.paths, Config.load(self.e.paths), acct("A"), None)
        self.assertTrue(summary["restored"])
        cfg = Config.load(self.e.paths)
        self.assertEqual((cfg.root, cfg.mode), (str(self.old), "two-way"))
        self.assertEqual(account.read(self.e.paths)["id"], "A")
        self.assertTrue((self.e.paths.accounts_dir / "B" / "state.db").exists())   # B is parked in turn
        self.e.cfg = cfg
        stats = self.run_once(a)                                                   # continues exactly where it left off
        self.assertFalse(stats.get("deleted") or stats.get("conflicts") or stats.get("uploaded"))
        self.assertEqual((self.old / "a1.txt").read_bytes(), b"A one")
        self.assertEqual(a.read("local-only.txt"), b"from A's laptop session")

    def test_unsuitable_folders_are_refused_and_nothing_changes(self):
        self.seed_account_a()
        before = (self.e.paths.db.exists(), Config.load(self.e.paths).root)
        for bad in (self.old, self.old / "docs", self.old.parent):
            with self.assertRaises(ValueError, msg=str(bad)):
                account.switch(self.e.paths, self.e.cfg, acct("B"), str(bad))
        used = self.e.tmp / "other-sync"; used.mkdir(); (used / account.MARKER).write_text("x")
        with self.assertRaises(ValueError):
            account.switch(self.e.paths, self.e.cfg, acct("B"), str(used))
        afile = self.e.tmp / "a-file"; afile.write_text("x")
        with self.assertRaises(ValueError):
            account.switch(self.e.paths, self.e.cfg, acct("B"), str(afile))
        self.assertEqual((self.e.paths.db.exists(), Config.load(self.e.paths).root), before)
        self.assertFalse(self.e.paths.accounts_dir.exists())

    def test_archive_is_not_resumed_if_its_folder_is_gone(self):
        self.seed_account_a()
        account.switch(self.e.paths, self.e.cfg, acct("B"), str(self.newdir))
        import shutil; shutil.rmtree(self.old)
        self.assertIsNone(account.find_archive(self.e.paths, acct("A")))           # would fail the marker check anyway

    def test_complete_sign_in_same_first_and_switch(self):
        send_log = []
        def send(cmd, timeout=2.0):
            send_log.append(cmd); return {"ok": True}
        def pending(token):
            self.e.paths.config_dir.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.e.paths.pending_token, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
            os.write(fd, token.encode()); os.close(fd)
        # first sign-in: records the account
        pending("t1"); r = account.complete_sign_in(self.e.paths, acct("A"), send=send)
        self.assertEqual((r["switched"], r["action"]), (False, "first"))
        self.assertEqual(self.e.paths.token.read_text(), "t1")
        self.assertEqual(stat.S_IMODE(os.stat(self.e.paths.token).st_mode), 0o600)
        self.assertFalse(self.e.paths.pending_token.exists())
        self.assertEqual(send_log, ["ping", "reload", "signed_in"])
        # same account again
        pending("t2"); r = account.complete_sign_in(self.e.paths, acct("A"), send=send)
        self.assertEqual(r["action"], "same"); self.assertEqual(self.e.paths.token.read_text(), "t2")
        # different account without a folder: refused, old sign-in kept, pending kept for the caller to discard
        pending("t3"); send_log.clear()
        with self.assertRaises(ValueError):
            account.complete_sign_in(self.e.paths, acct("B"), send=send)
        self.assertEqual(self.e.paths.token.read_text(), "t2"); self.assertEqual(account.read(self.e.paths)["id"], "A")
        self.assertEqual(send_log, ["ping"]); send_log.clear()                     # the background sync was not disturbed
        # with a folder: quiesce -> switch -> new token -> reload -> signed_in
        self.e.paths.state_dir.mkdir(parents=True, exist_ok=True); self.e.paths.db.write_bytes(b"")
        r = account.complete_sign_in(self.e.paths, acct("B"), folder=str(self.newdir), send=send, cfg=self.e.cfg)
        self.assertTrue(r["switched"]); self.assertEqual(self.e.paths.token.read_text(), "t3")
        self.assertEqual(send_log, ["ping", "quiesce", "reload", "signed_in"])
        self.assertEqual(account.read(self.e.paths)["id"], "B")

    def test_failed_switch_releases_the_background_sync_and_keeps_the_old_sign_in(self):
        self.e.paths.config_dir.mkdir(parents=True, exist_ok=True)
        self.e.paths.token.write_text("old"); self.e.paths.pending_token.write_text("new"); account.write(self.e.paths, acct("A"))
        log = []
        with self.assertRaises(ValueError):
            account.complete_sign_in(self.e.paths, acct("B"), folder=str(self.old),
                                     send=lambda c, t=2.0: log.append(c) or {"ok": True}, cfg=self.e.cfg)
        self.assertEqual(self.e.paths.token.read_text(), "old"); self.assertEqual(account.read(self.e.paths)["id"], "A")
        self.assertNotIn("quiesce", log)                                           # refused before touching the daemon

    def test_switch_through_a_live_background_process(self):
        h = Harness(); self.addCleanup(h.close)
        h.e.drive = a = AcctDrive("A"); h.runner.drive_factory = lambda: a
        a.put("a1.txt", b"A one"); h.runner.sync_now(); self.assertTrue(wait(lambda: h.e.r("a1.txt") == b"A one"))
        self.assertTrue(wait(lambda: account.read(h.e.paths)))
        h.e.paths.config_dir.mkdir(parents=True, exist_ok=True)
        h.e.paths.pending_token.write_text('{"refresh_token": "bee"}')
        b = AcctDrive("B"); b.put("b1.txt", b"B one"); h.runner.drive_factory = lambda: b
        new = h.e.tmp / "Drive-B"
        r = account.complete_sign_in(h.e.paths, acct("B"), folder=str(new),
                                     send=lambda c, t=2.0: control.send(h.e.paths, c, timeout=t))
        self.assertTrue(r["switched"])
        self.assertTrue(wait(lambda: (new / "b1.txt").exists() and h.runner.status["state"] == "idle", 15))
        self.assertEqual(h.runner.cfg.root, str(new.resolve()))
        self.assertEqual((h.e.root / "a1.txt").read_bytes(), b"A one")             # A's folder untouched
        self.assertEqual({k for k, v in b.tree().items() if v is not None}, {"b1.txt"})


class DriveIdentity(unittest.TestCase):
    def test_token_path_override_and_identity_lookup(self):
        e = Env(); self.addCleanup(e.cleanup)
        d = GoogleDrive(e.paths, token_path=e.paths.pending_token)
        self.assertFalse(d.signed_in()); e.paths.config_dir.mkdir(parents=True, exist_ok=True)
        e.paths.pending_token.write_text("{}"); self.assertTrue(d.signed_in()); self.assertFalse(GoogleDrive(e.paths).signed_in())
        class About:
            def get(self, fields): self.f = fields; return self
            def execute(self, num_retries=0): return {"user": {"displayName": "Sam", "emailAddress": "s@x.org", "permissionId": "123"}}
        class Api:
            def about(self): return About()
        d._api = Api()
        self.assertEqual(d.identity(), {"id": "123", "email": "s@x.org", "name": "Sam"})
        self.assertEqual(account.label(d.identity()), "Sam (s@x.org)")

    def test_labels(self):
        self.assertEqual(account.label(None), "Not signed in"); self.assertEqual(account.label({"id": "1", "email": "e@x"}), "e@x")


class EmptyFileDownload(unittest.TestCase):
    """Drive answers 416 to the first ranged request for a zero-byte file."""
    def drive_answering(self, status, headers=None):
        import httplib2
        class Http:
            @staticmethod
            def request(uri, method="GET", body_=None, headers_=None, **kw):
                return httplib2.Response(dict({"status": str(status)}, **(headers or {}))), b"{}"
        class Req:
            uri, headers, http = "https://www.googleapis.com/drive/v3/files/x?alt=media", {}, Http
        class Files:
            def get_media(self, fileId): return Req()
        class Api:
            def files(self): return Files()
        d = GoogleDrive(None); d._api = Api()
        return d

    def old_library_raising(self, content_range):
        """An older google-api-python-client raises HttpError(416) instead of finishing the empty download."""
        import httplib2
        from unittest.mock import patch
        from googleapiclient.errors import HttpError
        hdr = {"status": "416"}
        if content_range is not None:
            hdr["content-range"] = content_range
        err = HttpError(httplib2.Response(hdr), b"{}", uri="u")
        return patch("googleapiclient.http.MediaIoBaseDownload.next_chunk", side_effect=err)

    def test_zero_byte_file_with_a_new_library(self):
        out = io.BytesIO()
        self.drive_answering(416, {"content-range": "bytes */0"}).download("x", out)
        self.assertEqual(out.getvalue(), b"")

    def test_zero_byte_file_with_an_old_library(self):
        for note in ("bytes */0", None):                          # Drive sends */0; be tolerant if a proxy drops the header
            calls, out = [], io.BytesIO()
            with self.old_library_raising(note):
                self.drive_answering(200).download("x", out, progress=lambda a, b: calls.append((a, b)))
            self.assertEqual((out.getvalue(), calls), (b"", [(0, 0)]), note)

    def test_a_416_for_a_file_that_is_not_empty_is_still_an_error(self):
        from googleapiclient.errors import HttpError
        with self.old_library_raising("bytes */1234"):
            with self.assertRaises(HttpError):
                self.drive_answering(200).download("x", io.BytesIO())

    def test_other_errors_still_fail(self):
        from googleapiclient.errors import HttpError
        for code in (404, 403):
            with self.assertRaises(HttpError, msg=str(code)):
                self.drive_answering(code).download("x", io.BytesIO())


class OldGoogleAuth(unittest.TestCase):
    def test_sign_in_is_saved_even_when_credentials_have_no_to_json(self):
        """Older google-auth lacks Credentials.to_json: the saved file must still be written and readable."""
        from datetime import datetime, timedelta
        from google.oauth2.credentials import Credentials
        from cleardrive.drive import SCOPES, credentials_json, AuthRequired
        class Plain:                                           # what an old library hands back: fields, but no to_json
            token, refresh_token, client_id, client_secret = "a", "r", "cid", "sec"
            token_uri = "https://oauth2.googleapis.com/token"; scopes = SCOPES
            expiry = datetime(2030, 1, 2, 3, 4, 5)
        text = credentials_json(Plain())
        f = Path(tempfile.mkdtemp()) / "t.json"; f.write_text(text)
        back = Credentials.from_authorized_user_file(str(f), SCOPES)
        self.assertEqual((back.token, back.refresh_token, back.client_id), ("a", "r", "cid"))
        self.assertEqual(back.expiry, datetime(2030, 1, 2, 3, 4, 5))
        class NoRefresh(Plain): refresh_token = None
        with self.assertRaises(AuthRequired) as cm:
            credentials_json(NoRefresh())
        self.assertIn("NoRefresh", str(cm.exception))


class TokenFile(unittest.TestCase):
    def setUp(self):
        self.e = Env(); self.addCleanup(self.e.cleanup)
        self.e.paths.config_dir.mkdir(parents=True, exist_ok=True)

    def test_damaged_or_empty_token_means_sign_in_again_not_offline_forever(self):
        from cleardrive.drive import SignInRequired
        for junk in ("", "not json", "{}"):
            self.e.paths.token.write_text(junk)
            with self.assertRaises(SignInRequired, msg=repr(junk)):
                GoogleDrive(self.e.paths).credentials()

    def test_valid_token_is_not_rewritten_and_never_left_half_written(self):
        from datetime import datetime, timedelta
        from google.oauth2.credentials import Credentials
        from cleardrive.drive import SCOPES
        creds = Credentials(token="access", refresh_token="refresh", client_id="c", client_secret="s",
                            token_uri="https://oauth2.googleapis.com/token", scopes=SCOPES,
                            expiry=datetime.utcnow() + timedelta(hours=1))
        self.e.paths.token.write_text(creds.to_json()); os.chmod(self.e.paths.token, 0o600)
        GoogleDrive(self.e.paths).credentials()                      # may normalise the text once (expiry loses microseconds)
        before = os.stat(self.e.paths.token)
        got = GoogleDrive(self.e.paths).credentials()
        self.assertTrue(got.valid)
        after = os.stat(self.e.paths.token)
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))   # untouched
        self.assertFalse(list(self.e.paths.config_dir.glob("*.tmp")))
        self.assertEqual(stat.S_IMODE(after.st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
