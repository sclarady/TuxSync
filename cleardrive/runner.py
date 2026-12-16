# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Background loop: periodic remote check + fast reaction to local file changes."""
import json
import logging
import os
import threading
import time
from datetime import datetime

from . import account
from .config import Config
from .drive import AuthRequired, DriveAccessNotGranted, DriveSetupError, explain
from .engine import Engine, SyncError
from .locations import backup

log = logging.getLogger("cleardrive")


def retry_delay(interval, failures):
    """Seconds to wait after ``failures`` failed passes in a row (0 = the normal interval).

    Failures retry on their own, gentler schedule (1, 2, 4, 8 minutes, then every 15) so that a long
    "check every 60 minutes" setting does not leave you waiting an hour after a dropped connection.
    """
    if failures <= 0:
        return interval
    return min(min(interval, 60) * 2 ** failures, 900)


class _Either:
    """Event-like: set when either event is set (the engine only asks is_set())."""
    def __init__(self, a, b): self.a, self.b = a, b
    def is_set(self): return self.a.is_set() or self.b.is_set()


def start_watcher(root, on_event):
    """Optional inotify watching via 'watchdog'. Returns an observer or None."""
    try:
        from watchdog.observers import Observer
        from watchdog.events import FileSystemEventHandler
    except ImportError:
        log.info("watchdog not installed; relying on periodic scans only")
        return None

    class Handler(FileSystemEventHandler):
        def on_any_event(self, event):
            if ".cleardrive-" in event.src_path:
                return
            on_event()

    obs = Observer()
    obs.schedule(Handler(), str(root), recursive=True)
    obs.daemon = True
    try:
        obs.start()
    except OSError as exc:      # typically "inotify watch limit reached" on very large folders
        log.warning("File watching unavailable (%s); falling back to periodic scans. "
                    "Raising fs.inotify.max_user_watches fixes this.", exc)
        return None
    return obs


class Runner:
    def __init__(self, cfg, paths, drive_factory):
        self.cfg, self.paths, self.drive_factory = cfg, paths, drive_factory
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.paused = threading.Event()
        self.status = {"state": "starting", "last_sync": None, "last_result": {}, "error": None, "progress": None, "overall": None}
        self._quiet_until = 0.0
        self._last_event = 0.0
        self.approve_next = False
        self._last_backup = float("-inf")   # monotonic time of the last additional-location backup run
        self._force_backup = False
        self.auth_failed = False            # True while the user has to (re)sign in
        self.exit_on_auth_failure = False   # headless daemon exits instead of waiting for a sign-in
        self.observer = None
        self._hold = threading.Event()      # no sync passes while set (switching accounts, signed out)
        self._abort = threading.Event()     # ends the pass in flight
        self._pass_lock = threading.Lock()  # held for the whole of a pass
        self._identity_ok = False           # the signed-in account has been checked against account.json
        self._checked_fp = None             # fingerprint of the sign-in that was checked
        self._pass_stop = _Either(self.stop, self._abort)
        self._reload = threading.Event()    # set when settings should be re-read before the next pass
        self._cfg_mtime = self._config_mtime()
        self._status_lock = threading.Lock()
        self._last_progress_write = 0.0
        self.status.update(paused=False, auth_failed=False, signed_out=False, account_mismatch=False,
                           interval=cfg.interval, next_check=None, watching=False)

    # ---- controls
    def sync_now(self): self._force_backup = True; self.wake.set()
    def pause(self): self.paused.set(); self._set(state="paused", paused=True)
    def resume(self): self.paused.clear(); self._set(paused=False); self.wake.set()
    def shutdown(self): self.stop.set(); self.wake.set()

    def signed_in(self):
        """Call after a successful sign-in: clears the error and starts a sync right away."""
        self.auth_failed = False
        self._identity_ok = False
        self._abort.clear(); self._hold.clear()
        self._set(auth_failed=False, signed_out=False, account_mismatch=False, error=None)
        self.wake.set()

    def quiesce(self, wait=60.0):
        """Stop syncing and wait until no pass is running, so files can be moved safely. True when quiet."""
        self._hold.set(); self._abort.set()
        got = self._pass_lock.acquire(timeout=wait)
        if got:
            self._pass_lock.release()
        return got

    def release(self):
        """Undo quiesce(): syncing carries on."""
        self._abort.clear(); self._hold.clear()
        self.wake.set()

    def sign_out(self, revoke=False):
        """Stop syncing and forget the saved sign-in. Files, history and settings stay where they are."""
        if not self.quiesce():
            return False
        account.sign_out(self.paths, revoke=revoke)
        self.auth_failed = False
        self._set(state="signed_out", signed_out=True, auth_failed=False, account_mismatch=False,
                  error=None, progress=None, next_check=None)
        return True

    def request_reload(self):
        """Re-read the settings file before the next pass (which starts right away)."""
        self._reload.set()
        self.wake.set()

    # ---- settings
    def _config_mtime(self):
        try:
            return self.paths.config_file.stat().st_mtime_ns
        except OSError:
            return None

    def _maybe_reload_config(self, force=False):
        """Apply changed settings between passes. A broken settings file never stops syncing: keep the old ones."""
        mtime = self._config_mtime()
        if mtime is None or (not force and mtime == self._cfg_mtime):
            return
        self._cfg_mtime = mtime
        try:
            new = Config.load(self.paths)
        except (OSError, ValueError) as exc:
            log.warning("Ignoring unreadable settings (%s); keeping the previous ones", exc)
            return
        old_root = os.path.expanduser(self.cfg.root)
        self.cfg = new
        self._set(interval=new.interval)
        log.info("Settings reloaded (mode=%s, check every %ss)", new.mode, new.interval)
        new_root = os.path.expanduser(new.root)
        if new_root != old_root:
            if self.observer:
                self.observer.stop()
            os.makedirs(new_root, exist_ok=True)
            self.observer = start_watcher(new_root, self._local_event)
            self._set(watching=self.observer is not None)

    def _set(self, **kw):
        with self._status_lock:
            self.status.update(kw)
            if "state" in kw and kw["state"] != "syncing":
                self.status["overall"] = None            # no pass running, so no overall progress to show
            try:
                tmp = self.paths.status_file.with_suffix(".tmp")
                tmp.write_text(json.dumps(dict(self.status, pid=os.getpid())))
                os.replace(tmp, self.paths.status_file)
            except OSError:
                pass

    def _local_event(self):
        if time.monotonic() < self._quiet_until:
            return                      # our own writes
        self._last_event = time.monotonic()
        self.wake.set()

    def _progress(self, direction, path, done, total):
        self.status["progress"] = {"direction": direction, "path": path, "done": done, "total": total}
        now = time.monotonic()
        if now - self._last_progress_write >= 1.0 or done >= total:    # let front-ends see progress, cheaply
            self._last_progress_write = now
            self._set()

    def _overall(self, done, total):
        self.status["overall"] = {"done": done, "total": total}
        now = time.monotonic()
        if now - self._last_progress_write >= 1.0 or done >= total:
            self._last_progress_write = now
            self._set()

    def _check_account(self, drive):
        """Refuse to sync a folder with a different Google account than the one its history belongs to."""
        ask = getattr(drive, "identity", None)
        fingerprint = self._token_fingerprint()
        if fingerprint != self._checked_fp:
            self._identity_ok = False                 # a different sign-in was saved (for example by 'tuxsync auth')
        if self._identity_ok or ask is None:
            return
        current = ask()
        if current is None:
            return                                    # Google did not say who this is; do not block syncing
        known = account.read(self.paths)
        if known is None:
            account.write(self.paths, current)        # first run, or an upgrade from a version that did not record it
        elif not account.same(known, current):
            raise account.AccountMismatch(
                f"This sync folder belongs to {account.label(known)}, but you are signed in as "
                f"{account.label(current)}. Use \"Switch Google account\" so each account keeps its own folder.")
        self._identity_ok = True
        self._checked_fp = fingerprint

    def _token_fingerprint(self):
        try:
            token = json.loads(self.paths.token.read_text()).get("refresh_token") or ""
        except (OSError, ValueError, AttributeError):
            return None
        return hash(token)

    def _one_pass(self):
        with self._pass_lock:
            if self._hold.is_set():
                return True
            self._quiet_until = float("inf")
            try:
                return self._pass()
            finally:
                self._quiet_until = time.monotonic() + 3.0

    def _pass(self):
        self._set(state="syncing", error=None, progress=None, overall=None)
        if getattr(self.cfg, "folder_icon", True):
            try:
                from . import fileshell
                fileshell.decorate_folder(self.cfg.root)
            except Exception:                      # cosmetic only: never let it affect syncing
                log.debug("folder icon not set", exc_info=True)
        try:
            drive = self.drive_factory()
            self._check_account(drive)
            eng = Engine(self.cfg, self.paths, drive, progress=self._progress, stop=self._pass_stop, overall=self._overall)
            result = eng.sync_once(approve_deletes=self.approve_next)
            self.approve_next = False
            due = self._force_backup or time.monotonic() - self._last_backup >= self.cfg.backup_interval
            if self.cfg.locations and due:
                self._force_backup = False
                locations = {}
                for entry in self.cfg.locations:
                    if self._pass_stop.is_set(): break
                    try:
                        locations[entry['source']] = backup(entry, self.drive_factory(), self._pass_stop, self.paths,
                            lambda counts: self._set(locations={**locations, entry['source']: str(counts)}))
                        if locations[entry['source']].startswith('Partial backup'):
                            result['errors'] = result.get('errors', 0) + 1
                    except Exception as exc:
                        log.exception('Additional backup failed for %s', entry['source'])
                        locations[entry['source']] = str(exc)
                        result['errors'] = result.get('errors', 0) + 1
                self._set(locations=locations)
                self._last_backup = time.monotonic()
            state = "attention" if (result.get("errors") or result.get("held") or result.get("conflicts")) else "idle"
            self._set(state=state, last_sync=datetime.now().isoformat(timespec="seconds"),
                      last_result=result, progress=None, auth_failed=False, account_mismatch=False,
                      access_missing=False, setup_error=False)
            return True
        except InterruptedError:
            if not self.stop.is_set():
                self._set(state="paused" if self.paused.is_set() else "idle", progress=None)
            return True
        except account.AccountMismatch as e:
            self._set(state="error", error=str(e), progress=None, account_mismatch=True)
            return False
        except AuthRequired as e:
            return self._auth_failed(e)
        except DriveSetupError as e:
            return self._setup_failed(e)
        except SyncError as e:
            self._set(state="error", error=str(e), progress=None)
            return False
        except Exception as e:          # network errors etc.: retry with backoff
            friendly = explain(e)
            if isinstance(friendly, AuthRequired):
                return self._auth_failed(friendly)
            if isinstance(friendly, DriveSetupError):
                return self._setup_failed(friendly)
            log.exception("Sync pass failed")
            self._set(state="offline", error=f"{type(e).__name__}: {e}", progress=None)
            return False

    def _auth_failed(self, e):
        self.auth_failed = True
        log.warning("Sign-in needed: %s", e)
        self._set(state="error", error=str(e), progress=None, auth_failed=True,
                  access_missing=isinstance(e, DriveAccessNotGranted))
        return False

    def _setup_failed(self, e):
        log.error("Google refused Drive access: %s", e)
        self._set(state="error", error=str(e), progress=None, setup_error=True)
        return False

    def run_forever(self):
        try:
            self.cfg.validate()
            os.makedirs(os.path.expanduser(self.cfg.root), exist_ok=True)
            self.observer = start_watcher(os.path.expanduser(self.cfg.root), self._local_event)
            self._set(watching=self.observer is not None, interval=self.cfg.interval)
            if (not self.exit_on_auth_failure and not self.paths.token.exists()
                    and account.read(self.paths) is not None):
                # Signed out on purpose (or the sign-in file is gone): wait quietly for a sign-in, do not nag.
                self._hold.set()
                self._set(state="signed_out", signed_out=True)
            failures = 0
            self.wake.set()
            while not self.stop.is_set():
                delay = retry_delay(self.cfg.interval, failures)
                if not (self.paused.is_set() or self._hold.is_set()):
                    self._set(next_check=datetime.fromtimestamp(time.time() + delay).isoformat(timespec="seconds"))
                self.wake.wait(timeout=delay)
                if self.stop.is_set():
                    break
                self._maybe_reload_config(force=self._reload.is_set())
                self._reload.clear()
                if self.paused.is_set() or self._hold.is_set():
                    self.wake.clear()
                    if not self.status.get("signed_out"):
                        self._set(next_check=None)
                    continue
                # debounce bursts of local changes (max 30 s)
                t0 = time.monotonic()
                while (self.wake.is_set() and time.monotonic() - self._last_event < 3.0
                       and self._last_event and time.monotonic() - t0 < 30 and not self.stop.is_set()):
                    time.sleep(0.5)
                self.wake.clear()
                failures = 0 if self._one_pass() else min(failures + 1, 6)
                if self.auth_failed:
                    if self.exit_on_auth_failure:
                        break
                    # GUI: stay alive and wait until the user signs in again (see signed_in()).
                    while self.auth_failed and not self.stop.is_set():
                        if not self.wake.wait(timeout=300):
                            self.auth_failed = False      # retry now and then, in case a sign-in raced the failure
                        self.wake.clear()
                    failures = 0
                    self.wake.set()
        finally:
            if self.observer:
                self.observer.stop()
            if not self.status["state"] == "error":
                self._set(state="stopped")
