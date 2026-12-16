# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Drives the real tray window offscreen with fake sync progress (run by test_ui.py). Prints one JSON object."""
import faulthandler; faulthandler.dump_traceback_later(60, exit=True)
import json, os, sys, tempfile
home = tempfile.mkdtemp()
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen")
for k in [k for k in os.environ if k.startswith("XDG_")]: del os.environ[k]
sys.path.insert(0, os.environ["TUXSYNC_SRC"])
from pathlib import Path
from cleardrive.qt import QtCore, QtWidgets as W
from cleardrive.config import Paths, Config
from cleardrive import control, tray, account

paths = Paths(Path(home, ".config/cleardrive"), Path(home, ".local/share/cleardrive"), Path(home, ".local/state/cleardrive"))
paths.ensure(); paths.token.write_text('{"refresh_token": "t"}')
account.write(paths, {"id": "A", "email": "a@example.com", "name": "User A"})
Path(home, "Drive").mkdir()
Config(root=str(Path(home, "Drive")), mode="download", interval=60).save(paths)
W.QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: True)
control.is_running = lambda p: True
control.ensure_daemon = lambda p, **k: True
control.send = lambda p, cmd, timeout=1.0: {"ok": True}
STATUS = {"state": "idle", "last_sync": "2026-12-09T10:00:00", "watching": True}
control.read_status = lambda p: dict(STATUS)

app = W.QApplication([])
W.QApplication = lambda argv: app
R, shots = {}, os.environ.get("TUXSYNC_SHOTS")

def window():
    return [w for w in app.topLevelWidgets() if w.windowTitle() == "TuxSync" and w.findChild(W.QFrame, "statusCard")][0]

def look(name, **status):
    STATUS.clear(); STATUS.update({"watching": True, **status})
    return name

def snap(name):
    w = window(); card, bar = w.findChild(W.QFrame, "statusCard"), w.findChild(W.QProgressBar)
    heads = w.findChild(W.QLabel, "statusHead").text(), w.findChild(W.QLabel, "statusSub").text()
    R[name] = {"bar_visible": bar.isVisible(), "bar_range": (bar.minimum(), bar.maximum()), "bar_value": bar.value(),
               "card_qss": card.styleSheet(), "head": heads[0], "sub": heads[1]}
    if shots:
        w.resize(520, 420); w.grab().save(os.path.join(shots, name + ".png"))

steps = [
    ("idle", {"state": "idle", "last_sync": "2026-12-09T10:00:00"}),
    ("checking", {"state": "syncing"}),
    ("start", {"state": "syncing", "overall": {"done": 0, "total": 100}}),
    ("middle", {"state": "syncing", "overall": {"done": 50, "total": 100},
                "progress": {"direction": "download", "path": "Photos/trip.jpg", "done": 1, "total": 2}}),
    ("nearly", {"state": "syncing", "overall": {"done": 95, "total": 100}}),
    ("done", {"state": "idle", "last_sync": "2026-12-09T10:05:00"}),
]
def run(i=0):
    if i == len(steps):
        app.quit(); return
    name, st = steps[i]
    look(name, **st)
    QtCore.QTimer.singleShot(1300, lambda: (snap(name), run(i + 1)))
QtCore.QTimer.singleShot(1500, run)
tray.run_tray(paths, minimized=False)
print("RESULT " + json.dumps(R))
