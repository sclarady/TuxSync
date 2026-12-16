# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Renders the app's real windows offscreen and saves PNGs for the user guide.

    TUXSYNC_SRC=. python3 tools/make_guide_shots.py welcome OUTDIR
    TUXSYNC_SRC=. python3 tools/make_guide_shots.py main OUTDIR

Uses made-up example data only (Alex Example, ~/Google Drive); nothing real is read or sent.
"""
import faulthandler; faulthandler.dump_traceback_later(100, exit=True)
import os, sys, tempfile
mode, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
home = tempfile.mkdtemp()
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen", QT_SCALE_FACTOR="2")
for k in [k for k in os.environ if k.startswith("XDG_")]: del os.environ[k]
sys.path.insert(0, os.environ.get("TUXSYNC_SRC", "."))
from datetime import datetime, timedelta
from pathlib import Path
from cleardrive.qt import QtCore, QtWidgets as W
from cleardrive.config import Paths, Config
from cleardrive import control, tray, account, approvals

paths = Paths(Path(home, ".config/cleardrive"), Path(home, ".local/share/cleardrive"), Path(home, ".local/state/cleardrive"))
paths.ensure()
cfg = Config(root="/home/alex/Google Drive", mode="download", interval=300)
W.QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: True)
control.is_running = lambda p: True
control.ensure_daemon = lambda p, **k: True
control.send = lambda p, c, timeout=1.0: {"ok": True}
STATUS = {"state": "idle", "watching": True}
control.read_status = lambda p: dict(STATUS)
save = lambda widget, name: widget.grab().save(os.path.join(out, name + ".png"))

class FakeGD:
    def __init__(self, paths, interactive=False, open_browser=True, token_path=None):
        self.paths, self.token_path = paths, Path(token_path) if token_path else paths.token
    def signed_in(self): return self.token_path.exists()
    def client_file(self): return Path("client.json")
    def credentials(self): pass
    def identity(self): return {"id": "A", "email": "alex@example.com", "name": "Alex Example"}
tray.GoogleDrive = FakeGD
app = W.QApplication([]); W.QApplication = lambda argv: app

def top(title):
    return [w for w in app.topLevelWidgets() if w.windowTitle() == title and w.isVisible()]

if mode == "welcome":
    cfg.save(paths)
    def shot():
        dlg = top("Welcome to TuxSync")[0]; save(dlg, "welcome"); dlg.reject(); app.quit()
    QtCore.QTimer.singleShot(1200, shot)
    tray.run_tray(paths, minimized=False)
else:
    paths.token.write_text('{"refresh_token": "x"}')
    account.write(paths, {"id": "A", "email": "alex@example.com", "name": "Alex Example"})
    cfg.locations = [{"source": "/home/alex/Documents", "folder": True, "paused": False, "destination_name": "Documents",
                      "exclusions": [], "name": "TuxSync-Backup-Documents-1", "device": 1, "inode": 1},
                     {"source": "/home/alex/Pictures", "folder": True, "paused": True, "destination_name": "Pictures",
                      "exclusions": [], "name": "TuxSync-Backup-Pictures-2", "device": 1, "inode": 2}]
    cfg.save(paths)
    approvals.write_held(paths, [
        dict(path="Photos/2019/IMG_0412.jpg", action="trash-remote", ident="id1", label="Move to Drive's trash"),
        dict(path="Taxes/2023/return.pdf", action="trash-local", ident="id2", label="Move to recovery folder"),
        dict(path="Old projects", action="trash-remote-dir", ident="id3", label="Move folder to Drive's trash")])
    now = datetime.now()
    last = now.replace(hour=10, minute=42, second=0, microsecond=0).isoformat(timespec="seconds")
    nxt = (now + timedelta(minutes=3)).isoformat(timespec="seconds")
    cards = [
        ("card_uptodate", {"state": "idle", "last_sync": last, "next_check": nxt}),
        ("card_syncing", {"state": "syncing", "overall": {"done": 140, "total": 340},
                          "progress": {"direction": "download", "path": "Photos/2024/beach.jpg", "done": 1, "total": 3}}),
        ("card_checking", {"state": "syncing"}),
        ("card_review", {"state": "attention", "last_sync": last, "last_result": {"held": 3}}),
        ("card_paused", {"state": "paused", "paused": True, "last_sync": last}),
        ("card_offline", {"state": "offline", "last_sync": last, "next_check": nxt, "error": "ConnectionError"}),
        ("card_signin", {"state": "error", "auth_failed": True, "error": "x"}),
        ("card_mismatch", {"state": "error", "account_mismatch": True,
                           "error": "This sync folder belongs to Alex Example (alex@example.com), but you are signed in as another account."}),
    ]
    def window():
        return [w for w in app.topLevelWidgets() if w.windowTitle() == "TuxSync" and w.findChild(W.QFrame, "statusCard")][0]
    def step(i=0):
        w = window()
        if i < len(cards):
            name, st = cards[i]
            STATUS.clear(); STATUS.update({"watching": True, **st})
            QtCore.QTimer.singleShot(1300, lambda: (save(w.findChild(W.QFrame, "statusCard"), name), step(i + 1)))
            return
        STATUS.clear(); STATUS.update({"watching": True, "state": "idle", "last_sync": last, "next_check": nxt})
        QtCore.QTimer.singleShot(1300, lambda: full(w))
    def full(w):
        sa = w.findChild(W.QScrollArea); w.resize(600, sa.widget().sizeHint().height() + 4); QtCore.QTimer.singleShot(300, lambda: (save(w, "control_window"), menu()))
    def menu():
        m = [x for x in app.allWidgets() if isinstance(x, W.QMenu)][0]
        m.resize(m.sizeHint()); m.show(); QtCore.QTimer.singleShot(300, lambda: (save(m, "tray_menu"), m.hide(), review()))
    def review():
        b = [x for x in window().findChildren(W.QPushButton) if x.text().startswith("Review pending")][0]
        b.click(); QtCore.QTimer.singleShot(800, lambda: (save(top("Pending deletions")[0], "review_window"), app.quit()))
    QtCore.QTimer.singleShot(1500, step)
    tray.run_tray(paths, minimized=False)
