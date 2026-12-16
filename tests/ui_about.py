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
opened, R = [], {}
from cleardrive.qt import QtGui
QtGui.QDesktopServices.openUrl = staticmethod(lambda url: opened.append(url.toLocalFile()) or True)

def window():
    return [w for w in app.topLevelWidgets() if w.windowTitle() == "TuxSync" and w.findChild(W.QFrame, "statusCard")][0]

def check():
    w = window()
    labels = [l.text() for l in w.findChildren(W.QLabel)]
    R["labels"] = labels
    buttons = [b for b in w.findChildren(W.QPushButton) if b.text().strip() == "Open user guide"]
    R["buttons"] = len(buttons)
    buttons[0].click()
    R["opened"] = list(opened)
    app.quit()
QtCore.QTimer.singleShot(1500, check)
tray.run_tray(paths, minimized=False)
print("RESULT " + json.dumps(R))
