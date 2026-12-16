# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""First run, offscreen: the welcome window, 'Sign in with Google', and the app carrying on. Prints RESULT {...}."""
import faulthandler; faulthandler.dump_traceback_later(80, exit=True)
import json, os, sys, tempfile
home = tempfile.mkdtemp()
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen")
for k in [k for k in os.environ if k.startswith("XDG_")]: del os.environ[k]
sys.path.insert(0, os.environ["TUXSYNC_SRC"])
from pathlib import Path
from cleardrive.qt import QtCore, QtWidgets as W
from cleardrive.config import Paths, Config
from cleardrive import control, tray, account, autostart

paths = Paths(Path(home, ".config/cleardrive"), Path(home, ".local/share/cleardrive"), Path(home, ".local/state/cleardrive"))
paths.ensure()                                              # nothing else: no token, no account, a brand new install
W.QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: True)
sent = []
control.is_running = lambda p: True
control.ensure_daemon = lambda p, **k: sent.append("ensure_daemon") or True
control.read_status = lambda p: {"state": "idle", "watching": True}
control.send = lambda p, c, timeout=1.0: sent.append(c) or {"ok": True}

class FakeGD:
    def __init__(self, paths, interactive=False, open_browser=True, token_path=None):
        self.paths, self.token_path = paths, Path(token_path) if token_path else paths.token
    def signed_in(self): return self.token_path.exists()
    def client_file(self): return Path("client.json")
    def credentials(self): self.token_path.write_text('{"refresh_token": "fresh"}')
    def identity(self): return {"id": "A", "email": "a@example.com", "name": "User A"}
tray.GoogleDrive = FakeGD
app = W.QApplication([]); W.QApplication = lambda argv: app
R = {"wizard_seen": False}

def click_sign_in():
    dlgs = [w for w in app.topLevelWidgets() if w.windowTitle() == "Welcome to TuxSync" and w.isVisible()]
    R["wizard_seen"] = bool(dlgs)
    if dlgs:
        [b for b in dlgs[0].findChildren(W.QPushButton) if b.text().startswith("Sign in")][0].click()
    QtCore.QTimer.singleShot(2500, finish)

def finish():
    R["wizard_closed"] = not [w for w in app.topLevelWidgets() if w.windowTitle() == "Welcome to TuxSync" and w.isVisible()]
    R["main_window_built"] = bool([w for w in app.topLevelWidgets() if w.windowTitle() == "TuxSync"])
    R["token_saved"] = json.loads(paths.token.read_text())["refresh_token"] == "fresh" and not paths.pending_token.exists()
    R["account_recorded"] = (account.read(paths) or {}).get("id")
    R["autostart_on"] = autostart.is_enabled()
    R["daemon_started"] = "ensure_daemon" in sent
    app.quit()

QtCore.QTimer.singleShot(1000, click_sign_in)
tray.run_tray(paths, minimized=False)
print("RESULT " + json.dumps(R))
