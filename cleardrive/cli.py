import argparse
import fcntl
import json
import logging
import logging.handlers
import os
import signal
import subprocess
import sys

from . import __version__, account, approvals, autostart, control
from .config import Config, Paths, MODES, MIN_MINUTES, MAX_MINUTES, minutes_to_seconds
from .drive import GoogleDrive, AuthRequired
from .engine import Engine, SyncError
from .runner import Runner

EX_CONFIG = 78


def setup_logging(paths, verbose=False, console=True):
    paths.ensure()
    root = logging.getLogger("cleardrive")
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    fh = logging.handlers.RotatingFileHandler(paths.log_file, maxBytes=2_000_000, backupCount=3)
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root.addHandler(fh)
    if console:
        ch = logging.StreamHandler()
        ch.setFormatter(logging.Formatter("%(message)s"))
        root.addHandler(ch)


def single_instance(paths, name="daemon.lock"):
    paths.ensure()
    h = open(paths.state_dir / name, "w")
    try:
        fcntl.flock(h, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        h.close()
        return None
    return h


def cmd_setup(a, paths):
    paths.ensure()
    if a.client_secret:
        data = json.load(open(a.client_secret))
        if "installed" not in data:
            sys.exit("That file is not a *Desktop app* OAuth client (it should contain an 'installed' section).")
        fd = os.open(paths.client_secret, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as h:
            json.dump(data, h)
        paths.token.unlink(missing_ok=True)
        print("Saved OAuth client. Next: cleardrive auth")
    cfg = Config.load(paths)
    if a.folder: cfg.root = os.path.abspath(os.path.expanduser(a.folder))
    if a.mode: cfg.mode = a.mode
    if a.interval: cfg.interval = a.interval
    if a.interval_minutes:
        if not MIN_MINUTES <= a.interval_minutes <= MAX_MINUTES:
            raise ValueError(f"--interval-minutes must be between {MIN_MINUTES} and {MAX_MINUTES}")
        cfg.interval = minutes_to_seconds(a.interval_minutes)
    if a.remote_root: cfg.remote_root = a.remote_root
    cfg.save(paths)
    print(f"Config: {paths.config_file}\n  folder={cfg.root}\n  mode={cfg.mode}\n  check every={cfg.interval}s ({cfg.interval / 60:g} min)\n  drive folder={cfg.remote_root}")


def cmd_auth(a, paths):
    GoogleDrive(paths, interactive=True, open_browser=not a.no_browser).credentials()
    print("Signed in.")


def cmd_account(a, paths):
    who = account.read(paths)
    print("Signed in:", "yes" if paths.token.exists() else "no (sign in with: tuxsync auth)")
    print("Account:  ", account.label(who) if who else "not recorded yet (it is saved at the first sync)")
    cfg = Config.load(paths)
    print(f"Folder:    {cfg.root}")
    return 0


def cmd_about(a, paths):
    from . import about
    print(about.about_text())
    return 0


def cmd_guide(a, paths):
    from . import about
    guide = about.guide_path()
    if guide is None:
        print("The user guide was not found. Reinstalling TuxSync puts it back.", file=sys.stderr)
        return 2
    if a.print_path:
        print(guide)
        return 0
    try:
        subprocess.Popen(["xdg-open", str(guide)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        print(f"Could not start a PDF viewer. The guide is here: {guide}")
        return 1
    return 0


def cmd_signout(a, paths):
    if control.is_running(paths):
        reply = control.send(paths, "sign_out_revoke" if a.revoke else "sign_out", timeout=75)
        if not reply or not reply.get("ok"):
            print("Could not sign out right now (a sync is busy). Try again in a moment.", file=sys.stderr)
            return 1
    else:
        account.sign_out(paths, revoke=a.revoke)
    print("Signed out. Your files, in Drive and on disk, were not touched. Sign in again with: tuxsync auth")
    return 0


def cmd_switch(a, paths):
    pending = account.begin_sign_in(paths)
    try:
        gd = GoogleDrive(paths, interactive=True, open_browser=not a.no_browser, token_path=pending)
        gd.credentials()
        who = gd.identity()
        if who is None:
            raise AuthRequired("Google did not say which account this is. Try again.")
        info = account.plan(paths, who)
        if info["action"] == "switch" and not info["restore"] and not a.folder:
            raise ValueError(f"This is a different account ({account.label(who)}). Give it its own folder, for "
                             f"example: tuxsync switch-account --folder \"{info['default_folder']}\"")
        result = account.complete_sign_in(paths, who, folder=a.folder, send=lambda c, t=2.0: control.send(paths, c, timeout=t))
    except BaseException:
        account.discard_pending(paths)
        raise
    print("Signed in as", account.label(who))
    if result["switched"]:
        print("Switched accounts. The previous account's sync history was parked and will be restored if you switch back.")
        print(f"Folder: {result['root']}   Mode: {result['mode']} (safe download-only; change it when you are ready)")
        if result.get("paused_locations"):
            print(f"{result['paused_locations']} additional backup location(s) were paused so your local folders do not "
                  "start uploading to this account. Resume them in the tray when you want that.")
    return 0


def cmd_sync(a, paths):
    cfg = Config.load(paths)
    drive = GoogleDrive(paths)
    if a.approve_deletes:
        raise SyncError("Use 'tuxsync pending' to review held deletions, then 'tuxsync approve PATH...' or "
                        "'tuxsync keep PATH...' (add --all for everything)")
    stats = Engine(cfg, paths, drive).sync_once(dry_run=a.dry_run)
    print("Done:", {k: v for k, v in stats.items() if v} or "nothing to do")
    if stats.get("held"):
        print(f"{stats['held']} deletion(s) are waiting for your approval. Run: tuxsync pending")
    return 1 if stats.get("errors") else 0


def cmd_pending(a, paths):
    items = approvals.read_held(paths)
    if not items:
        print("No deletions are waiting for approval.")
        return 0
    decisions = approvals.load_decisions(paths)
    for it in items:
        mark = {approvals.APPROVE: "  [approved]", approvals.REJECT: "  [keep]"}.get(decisions.get(approvals.key(it)), "")
        print(f"{it['label']}: {it['path']}{mark}")
    print("\nApprove with: tuxsync approve PATH... | --all      Keep the file instead: tuxsync keep PATH... | --all")
    return 0


def _decide(a, paths, decision):
    items = approvals.read_held(paths)
    if a.all:
        chosen = items
    else:
        if not a.paths:
            raise ValueError("Give one or more PATHs (see: tuxsync pending) or --all")
        wanted = set(a.paths)
        chosen = [it for it in items if it["path"] in wanted]
        missing = wanted - {it["path"] for it in chosen}
        if missing:
            raise ValueError("Not waiting for approval: " + ", ".join(sorted(missing)))
    if not chosen:
        print("Nothing to do.")
        return 0
    approvals.decide(paths, chosen, decision)
    verb = "deleted" if decision == approvals.APPROVE else "kept"
    print(f"Recorded: {len(chosen)} item(s) will be {verb} at the next sync (run: tuxsync sync, or wait for the background sync).")
    return 0


def cmd_approve(a, paths): return _decide(a, paths, approvals.APPROVE)
def cmd_keep(a, paths): return _decide(a, paths, approvals.REJECT)


def cmd_daemon(a, paths):
    lock = single_instance(paths)
    if not lock:
        print("TuxSync is already syncing in the background.")
        return 0
    cfg = Config.load(paths)
    runner = Runner(cfg, paths, lambda: GoogleDrive(paths))
    # Under systemd a signed-out service exits (status 78, never restarted); started by the tray it waits instead.
    runner.exit_on_auth_failure = not a.wait_for_signin
    server = control.ControlServer(paths, runner)
    server.start()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: runner.shutdown())
    try:
        runner.run_forever()
    finally:
        server.stop()
    if runner.stop.is_set():
        return 0
    if runner.auth_failed and runner.exit_on_auth_failure:
        return EX_CONFIG
    return 1 if runner.status.get("state") == "error" else 0


def cmd_control(a, paths):
    wanted = {"sync": "sync_now", "pause": "pause", "resume": "resume", "reload": "reload",
              "stop": "shutdown", "ping": "ping"}[a.action]
    reply = control.send(paths, wanted, timeout=3)
    if reply is None:
        print("Background sync is not running.")
        return 1
    print("OK" if reply.get("ok") else "Error: " + str(reply.get("error")))
    return 0 if reply.get("ok") else 1


def cmd_status(a, paths):
    cfg = Config.load(paths)
    running = single_instance(paths) is None
    print(f"Folder: {cfg.root}   Mode: {cfg.mode}   Background sync: {'running' if running else 'not running'}")
    if paths.status_file.exists():
        s = json.loads(paths.status_file.read_text())
        print(f"State: {s.get('state')}   Last sync: {s.get('last_sync')}")
        if s.get("last_result"): print("Last result:", {k: v for k, v in s["last_result"].items() if v})
        if s.get("error"): print("Problem:", s["error"])
    print("Log:", paths.log_file)


def cmd_reset(a, paths):
    if not a.yes:
        sys.exit("This forgets the sync history (database). Your files, in Drive and on disk, are NOT touched,\n"
                 "but the next sync treats both sides as new and keeps both versions of any differing file.\n"
                 "Re-run with --yes to proceed.")
    paths.db.unlink(missing_ok=True)
    cfg = Config.load(paths)
    marker = os.path.join(os.path.expanduser(cfg.root), ".cleardrive-root")
    if os.path.exists(marker):
        os.unlink(marker)
    print("Sync history cleared.")


def cmd_tray(a, paths):
    from .tray import run_tray
    try:
        import PySide6  # noqa: F401
    except ImportError:
        print("TuxSync's window needs PySide6, which is not installed.\n"
              "  Ubuntu / Linux Mint:  pip install --user --break-system-packages PySide6-Essentials\n"
              "  Debian 13 and newer:  sudo apt install python3-pyside6.qtwidgets\n"
              "Syncing without a window also works: tuxsync auth, then tuxsync daemon.", file=sys.stderr)
        return 3
    return run_tray(paths, minimized=a.minimized)


def cmd_autostart(a, paths):
    if a.action == "on":
        print("TuxSync will start when you log in:", autostart.enable())
    elif a.action == "off":
        autostart.disable()
        print("TuxSync will no longer start when you log in.")
    else:
        print("Start at login:", "on" if autostart.is_enabled() else "off")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="cleardrive", description="Google Drive sync for Linux")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd")           # no command = open the app (tray)
    s = sub.add_parser("setup", help="save OAuth client file and settings")
    s.add_argument("--client-secret"); s.add_argument("--folder"); s.add_argument("--mode", choices=MODES)
    s.add_argument("--interval", type=int, help="seconds between checks of Google Drive (10 to 86400)")
    s.add_argument("--interval-minutes", type=int, help=f"minutes between checks of Google Drive ({MIN_MINUTES} to {MAX_MINUTES})")
    s.add_argument("--remote-root", help="'root' (My Drive) or a folder ID")
    s.set_defaults(fn=cmd_setup)
    s = sub.add_parser("auth", help="sign in to Google"); s.add_argument("--no-browser", action="store_true"); s.set_defaults(fn=cmd_auth)
    sub.add_parser("account", help="show the signed-in Google account").set_defaults(fn=cmd_account)
    s = sub.add_parser("signout", help="sign out of Google on this computer (files are not touched)")
    s.add_argument("--revoke", action="store_true", help="also remove TuxSync's access in your Google account (signs it out on other computers too)")
    s.set_defaults(fn=cmd_signout)
    s = sub.add_parser("switch-account", help="sign in as a different Google account, with its own folder")
    s.add_argument("--folder", help="sync folder for the new account"); s.add_argument("--no-browser", action="store_true")
    s.set_defaults(fn=cmd_switch)
    s = sub.add_parser("sync", help="run one sync now")
    s.add_argument("--dry-run", action="store_true"); s.add_argument("--approve-deletes", action="store_true"); s.set_defaults(fn=cmd_sync)
    sub.add_parser("pending", help="list deletions waiting for your approval").set_defaults(fn=cmd_pending)
    for name, fn, text in (("approve", cmd_approve, "approve held deletions"), ("keep", cmd_keep, "keep files instead of deleting them")):
        s = sub.add_parser(name, help=text); s.add_argument("paths", nargs="*"); s.add_argument("--all", action="store_true"); s.set_defaults(fn=fn)
    s = sub.add_parser("daemon", help="run continuously (use the systemd service)")
    s.add_argument("--wait-for-signin", action="store_true", help="stay alive while signed out (the tray uses this)")
    s.set_defaults(fn=cmd_daemon)
    s = sub.add_parser("control", help="talk to the running background sync")
    s.add_argument("action", choices=["sync", "pause", "resume", "reload", "stop", "ping"]); s.set_defaults(fn=cmd_control)
    s = sub.add_parser("tray", help="run with a system tray icon")
    s.add_argument("--minimized", action="store_true", help="start in the tray without opening the window")
    s.set_defaults(fn=cmd_tray)
    s = sub.add_parser("autostart", help="start TuxSync when you log in")
    s.add_argument("action", choices=["on", "off", "status"]); s.set_defaults(fn=cmd_autostart)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("about", help="show the version, developer and where the user guide is").set_defaults(fn=cmd_about)
    s = sub.add_parser("guide", help="open the user guide (PDF)"); s.add_argument("--print-path", action="store_true")
    s.set_defaults(fn=cmd_guide)
    s = sub.add_parser("reset", help="forget sync history"); s.add_argument("--yes", action="store_true"); s.set_defaults(fn=cmd_reset)
    a = p.parse_args(argv)
    if a.cmd is None:                                    # plain `tuxsync`: open the app, like its menu entry does
        a = p.parse_args(["tray"] + list(argv if argv is not None else sys.argv[1:]))
    paths = Paths.default()
    setup_logging(paths, a.verbose, console=a.cmd in ("sync", "auth", "setup", "reset"))
    try:
        return a.fn(a, paths) or 0
    except (SyncError, AuthRequired, ValueError) as e:
        print("Error:", e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
