# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Control channel between a front-end (tray, CLI) and the background sync process.

The background process (`tuxsync daemon`) owns all syncing. It listens on a private Unix socket in the state
directory (mode 0600, and only the same user may connect) and publishes its state in status.json. Front-ends
send one-line JSON commands and read the status file, so a front-end can crash, quit or restart without
interrupting syncing, and several front-ends can coexist.
"""
import hashlib
import json
import logging
import os
import socket
import struct
import subprocess
import sys
import threading
import time

log = logging.getLogger("cleardrive")

COMMANDS = ("ping", "sync_now", "pause", "resume", "reload", "signed_in", "shutdown", "quiesce", "release",
            "sign_out", "sign_out_revoke")


def _addr(paths):
    """Socket path; AF_UNIX paths are limited to ~107 bytes, so fall back to a short, per-user, hashed name."""
    path = os.fspath(paths.state_dir / "control.sock")
    if len(path.encode()) < 100:
        return path
    digest = hashlib.sha1(path.encode()).hexdigest()[:12]
    return f"/tmp/tuxsync-{os.getuid()}-{digest}.sock"


class ControlServer:
    def __init__(self, paths, runner):
        self.paths, self.runner = paths, runner
        self._sock = None
        self._thread = None
        self._stopping = False
        self._addr = _addr(paths)

    def start(self):
        self.paths.ensure()
        try:
            os.unlink(self._addr)             # stale socket of a crashed process (we hold the daemon lock)
        except FileNotFoundError:
            pass
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(self._addr)
        os.chmod(self._addr, 0o600)
        sock.listen(8)
        sock.settimeout(0.5)
        self._sock = sock
        self._thread = threading.Thread(target=self._serve, daemon=True, name="control")
        self._thread.start()

    def stop(self):
        self._stopping = True
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(2)
        try:
            os.unlink(self._addr)
        except OSError:
            pass

    def _serve(self):
        while not self._stopping:
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            # one thread per connection: quiesce/sign_out can take a while, and 'ping' must still be answered
            threading.Thread(target=self._one, args=(conn,), daemon=True, name="control-conn").start()

    def _one(self, conn):
        with conn:
            try:
                self._handle(conn)
            except Exception:                                       # noqa: BLE001 - never kill the control thread
                log.debug("control connection failed", exc_info=True)

    def _handle(self, conn):
        conn.settimeout(2)
        try:
            _pid, uid, _gid = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                                                  struct.calcsize("3i")))
            if uid != os.getuid():
                conn.sendall(b'{"ok": false, "error": "not allowed"}\n')
                return
        except (OSError, AttributeError):
            pass                                                    # not Linux: the 0600 socket still protects us
        data = b""
        while b"\n" not in data and len(data) < 4096:
            chunk = conn.recv(1024)
            if not chunk:
                break
            data += chunk
        try:
            request = json.loads(data.split(b"\n")[0])
            reply = self.dispatch(request.get("cmd"))
        except (ValueError, AttributeError):
            reply = {"ok": False, "error": "bad request"}
        conn.sendall((json.dumps(reply) + "\n").encode())

    def dispatch(self, cmd):
        r = self.runner
        if cmd == "ping":
            return {"ok": True, "pid": os.getpid()}
        if cmd == "sync_now":
            r.sync_now()
        elif cmd == "pause":
            r.pause()
        elif cmd == "resume":
            r.resume()
        elif cmd == "reload":
            r.request_reload()
        elif cmd == "signed_in":
            r.signed_in()
        elif cmd == "shutdown":
            r.shutdown()
        elif cmd == "quiesce":
            if not r.quiesce():
                return {"ok": False, "error": "a sync is still busy"}
        elif cmd == "release":
            r.release()
        elif cmd in ("sign_out", "sign_out_revoke"):
            if not r.sign_out(revoke=(cmd == "sign_out_revoke")):
                return {"ok": False, "error": "a sync is still busy"}
        else:
            return {"ok": False, "error": "unknown command"}
        return {"ok": True}


# ---------------------------------------------------------------- client side
def send(paths, cmd, timeout=1.0):
    """Send a command. Returns the reply dict, or None if the background process is not reachable."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(_addr(paths))
        sock.sendall(json.dumps({"cmd": cmd}).encode() + b"\n")
        data = b""
        while b"\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
        return json.loads(data)
    except (OSError, ValueError):
        return None
    finally:
        sock.close()


def is_running(paths):
    reply = send(paths, "ping", timeout=0.3)
    return bool(reply and reply.get("ok"))


def read_status(paths):
    try:
        data = json.loads(paths.status_file.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def start_daemon(paths, wait_for_signin=True):
    """Launch the background process detached from the caller (it survives the tray quitting)."""
    args = [sys.executable, "-m", "cleardrive.cli", "daemon"]
    if wait_for_signin:
        args.append("--wait-for-signin")
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)


def ensure_daemon(paths, spawn=start_daemon, wait=6.0, interval=0.2):
    """Make sure the background process is running; start it if not. Returns True once it answers."""
    if is_running(paths):
        return True
    spawn(paths)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if is_running(paths):
            return True
        time.sleep(interval)
    return False
