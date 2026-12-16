# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Which Google account this installation syncs, signing out, and switching to another account.

Why this exists: the sync history (state database) and the sync folder belong to *one* Google account. Pointing
them at a different account would make TuxSync think everything changed, and in two-way mode it could even upload
the first account's files into the second. So:

* the account is recorded (account.json) and checked before syncing;
* switching accounts parks the old account's history in ``accounts/<id>/`` (it is restored if you switch back)
  and starts the new account in its own, separate folder, in the safe download-only mode;
* the Additional backup locations are paused on a switch, so your local folders never start flowing into a
  different account without you saying so;
* nothing in a sync folder, in Drive, or in the recovery folder is ever deleted by any of this.
"""
import json
import logging
import os
import re
import shutil
import time
import urllib.parse
import urllib.request
from pathlib import Path

log = logging.getLogger("cleardrive")

# Files in the state folder that describe "the sync of the signed-in account" (moved aside on a switch).
STATE_FILES = ("state.db", "state.db-wal", "state.db-shm", "state.db-journal", "held.json", "approvals.json")
MARKER = ".cleardrive-root"


class AccountMismatch(Exception):
    """The saved sign-in belongs to a different account than this sync folder's history."""


# ------------------------------------------------------------------ identity
def read(paths):
    try:
        data = json.loads(paths.account_file.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("id") else None


def write(paths, identity):
    paths.ensure()
    tmp = paths.account_file.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: identity.get(k, "") for k in ("id", "email", "name")}, indent=2))
    os.replace(tmp, paths.account_file)


def label(identity):
    if not identity:
        return "Not signed in"
    name, email = identity.get("name") or "", identity.get("email") or ""
    if name and email:
        return f"{name} ({email})"
    return email or name or "Signed in"


def same(a, b):
    return bool(a and b and a.get("id") == b.get("id"))


def _slug(text):
    return re.sub(r"[^A-Za-z0-9._@-]", "_", text)[:80] or "unknown"


def default_folder(identity):
    """Suggested sync folder for an additional account."""
    who = (identity or {}).get("email") or (identity or {}).get("name") or "account"
    return str(Path.home() / f"Google Drive - {who}")


# ------------------------------------------------------------------ tokens
def begin_sign_in(paths):
    """Forget any half-finished sign-in so the browser flow really starts fresh."""
    paths.pending_token.unlink(missing_ok=True)
    return paths.pending_token


def commit_token(paths):
    """The pending sign-in succeeded and was accepted: make it the saved sign-in."""
    os.chmod(paths.pending_token, 0o600)
    os.replace(paths.pending_token, paths.token)


def discard_pending(paths):
    paths.pending_token.unlink(missing_ok=True)


def revoke_token(token_file):
    """Ask Google to cancel TuxSync's access (best effort). Note: this signs TuxSync out on other computers too."""
    try:
        data = json.loads(Path(token_file).read_text())
        token = data.get("refresh_token") or data.get("token")
        if not token:
            return False
        req = urllib.request.Request("https://oauth2.googleapis.com/revoke",
                                     data=urllib.parse.urlencode({"token": token}).encode(),
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=8):
            return True
    except Exception as exc:                          # noqa: BLE001 - offline, already revoked, ...
        log.info("Could not revoke the sign-in with Google (%s); it was still removed from this computer", exc)
        return False


def sign_out(paths, revoke=False, revoker=revoke_token):
    """Remove the saved sign-in from this computer. Files, history and settings are left alone."""
    revoked = False
    if revoke and paths.token.exists():
        revoked = bool(revoker(paths.token))
    paths.token.unlink(missing_ok=True)
    discard_pending(paths)
    return revoked


# ------------------------------------------------------------------ switching
def archive_dir(paths, identity):
    return paths.accounts_dir / _slug(identity["id"])


def _inside(child, parent):
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def check_folder(paths, cfg, folder, restoring=False):
    """Refuse folders that could mix two accounts' files. Raises ValueError with a message for the user."""
    new = Path(folder).expanduser().resolve()
    old = Path(cfg.root).expanduser().resolve()
    if restoring:
        return new
    if new == old or _inside(new, old) or _inside(old, new):
        raise ValueError("Choose a different folder for the new account. It must not be, contain, or sit inside "
                         f"the current sync folder ({old}), so the two accounts' files stay apart.")
    if new.exists() and not new.is_dir():
        raise ValueError(f"{new} is not a folder.")
    if (new / MARKER).exists():
        raise ValueError(f"{new} is already used by another TuxSync sync. Choose an empty or new folder.")
    return new


def find_archive(paths, identity):
    """Details of a parked sync for this account that can be resumed, else None."""
    d = archive_dir(paths, identity)
    meta = d / "settings.json"
    try:
        saved = json.loads(meta.read_text())
        root = Path(saved["root"]).expanduser()
    except (OSError, ValueError, KeyError):
        return None
    if (d / "state.db").exists() and (root / MARKER).exists():
        return saved
    return None


def _move_state(src_dir, dst_dir):
    dst_dir.mkdir(parents=True, exist_ok=True)
    moved = []
    for name in STATE_FILES:
        f = src_dir / name
        if f.exists():
            shutil.move(str(f), str(dst_dir / name))
            moved.append(name)
    return moved


def switch(paths, cfg, identity, folder):
    """Make ``identity`` the account this installation syncs. The caller has stopped the background sync.

    Returns a summary dict. Raises ValueError (nothing changed) if the folder is not acceptable.
    """
    restore = find_archive(paths, identity)
    new_root = check_folder(paths, cfg, folder if not restore else restore["root"], restoring=bool(restore))
    paths.ensure()

    old = read(paths)
    parked = archive_dir(paths, old) if old else paths.accounts_dir / time.strftime("previous-%Y%m%d-%H%M%S")
    if (paths.state_dir / "state.db").exists() or (paths.state_dir / "held.json").exists():
        _move_state(paths.state_dir, parked)
        (parked / "settings.json").write_text(json.dumps(
            {"root": cfg.root, "mode": cfg.mode, "remote_root": cfg.remote_root,
             "account": old or {}, "parked": time.strftime("%Y-%m-%dT%H:%M:%S")}, indent=2))

    summary = {"restored": False, "parked_in": str(parked), "root": str(new_root)}
    if restore:
        _move_state(archive_dir(paths, identity), paths.state_dir)
        cfg.root, cfg.mode = restore["root"], restore.get("mode", "download")
        cfg.remote_root = restore.get("remote_root", "root")
        summary.update(restored=True, root=cfg.root)
    else:
        cfg.root, cfg.mode, cfg.remote_root = str(new_root), "download", "root"
        new_root.mkdir(parents=True, exist_ok=True)
    paused = 0
    for entry in cfg.locations:                      # your local folders must not start flowing to another account
        if not entry.get("paused"):
            entry["paused"] = True
            paused += 1
    summary["paused_locations"] = paused
    cfg.save(paths)
    write(paths, identity)
    summary["mode"] = cfg.mode
    return summary


# ------------------------------------------------------------------ finishing a sign-in
def plan(paths, identity):
    """What a finished (pending) sign-in means: 'first' (nothing recorded yet), 'same', or 'switch'."""
    known = read(paths)
    if known is None:
        return {"action": "first"}
    if same(known, identity):
        return {"action": "same"}
    return {"action": "switch", "from": known, "restore": find_archive(paths, identity),
            "default_folder": default_folder(identity)}


def complete_sign_in(paths, identity, folder=None, send=None, cfg=None):
    """Make the pending sign-in the saved one.

    For a different account this parks the current account's history, gives the new account its own folder
    (``folder``, or its parked one if you are switching back) and starts it in download-only mode.
    ``send(cmd, timeout)`` talks to the background sync (control.send); None when it is not running.
    Raises ValueError, with nothing changed, if the folder is unsuitable.
    """
    from .config import Config
    info = plan(paths, identity)
    running = bool(send and (send("ping", 1.0) or {}).get("ok"))
    if info["action"] != "switch":
        commit_token(paths)
        if info["action"] == "first":
            write(paths, identity)
        if running:
            send("reload", 3.0); send("signed_in", 3.0)
        return {"switched": False, "action": info["action"]}

    cfg = cfg or Config.load(paths)
    restore = info["restore"]
    if not restore and not folder:
        raise ValueError("Choose a folder for the new account.")
    check_folder(paths, cfg, restore["root"] if restore else folder, restoring=bool(restore))
    if running:
        reply = send("quiesce", 75.0)
        if not reply or not reply.get("ok"):
            raise ValueError("Syncing is still busy. Try again in a moment.")
    try:
        summary = switch(paths, cfg, identity, folder)
        commit_token(paths)
    except Exception:
        if running:
            send("release", 3.0)
        raise
    if running:
        send("reload", 3.0); send("signed_in", 3.0)
    return dict(summary, switched=True, action="switch", previous=info["from"])
