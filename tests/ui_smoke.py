# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Drives the real tray window offscreen (run by test_ui.py). Prints one JSON object of results."""
import faulthandler; faulthandler.dump_traceback_later(80, exit=True)
import json, os, sys, tempfile, time
home = tempfile.mkdtemp()
os.environ.update(HOME=home, QT_QPA_PLATFORM="offscreen")
for k in [k for k in os.environ if k.startswith("XDG_")]: del os.environ[k]
sys.path.insert(0, os.environ["TUXSYNC_SRC"])
from pathlib import Path
from cleardrive.qt import QtCore, QtWidgets as W
from cleardrive.config import Paths, Config
from cleardrive import control, tray, account

paths = Paths(Path(home, ".config/cleardrive"), Path(home, ".local/share/cleardrive"), Path(home, ".local/state/cleardrive"))
paths.ensure(); paths.token.write_text('{"refresh_token": "old"}')
account.write(paths, {"id": "A", "email": "a@example.com", "name": "User A"})
old_root = str(Path(home, "Drive-A")); Path(old_root).mkdir()
Config(root=old_root, mode="two-way", interval=60, locations=[{"source": "/x/docs", "paused": False}]).save(paths)
(paths.state_dir / "state.db").write_bytes(b"A-history")
W.QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: True)

sent = []
control.is_running = lambda p: True
control.ensure_daemon = lambda p, **k: True
control.read_status = lambda p: {"state": "idle", "last_sync": "2026-12-09T10:00:00", "watching": True}
def fake_send(p, cmd, timeout=1.0):
    sent.append(cmd); return {"ok": True}
control.send = fake_send

class FakeGD:
    ident = {"id": "B", "email": "b@example.com", "name": "User B"}
    def __init__(self, paths, interactive=False, open_browser=True, token_path=None):
        self.paths, self.token_path = paths, Path(token_path) if token_path else paths.token
    def signed_in(self): return self.token_path.exists()
    def client_file(self): return Path("client.json")
    def credentials(self): self.token_path.write_text('{"refresh_token": "new"}')
    def identity(self): return FakeGD.ident
tray.GoogleDrive = FakeGD

R = {}
infos = []
W.QMessageBox.question = staticmethod(lambda *a, **k: W.QMessageBox.StandardButton.Yes)
W.QMessageBox.information = staticmethod(lambda parent, title, text, *a, **k: infos.append((title, text)))
W.QMessageBox.warning = staticmethod(lambda parent, title, text, *a, **k: infos.append(("WARN " + title, text)))
revoke_choice = {"on": True}
def fake_exec(self):
    self.checkBox().setChecked(revoke_choice["on"]); return W.QMessageBox.StandardButton.Yes
W.QMessageBox.exec = fake_exec
new_folder = str(Path(home, "Drive-B"))
def fake_ask(W_, parent, title, text, default, validate=None):
    validate(new_folder); return new_folder          # the real validator runs too
tray.ask_folder = fake_ask

app = W.QApplication([])
W.QApplication = lambda argv: app

def window():
    return [w for w in app.topLevelWidgets() if w.windowTitle() == "TuxSync" and w.findChild(W.QFrame, "statusCard")][0]
def button(text):
    return [b for b in window().findChildren(W.QPushButton) if b.text().startswith(text)][0]
def labels(): return " | ".join(l.text() for l in window().findChildren(W.QLabel))

def t1():
    w = window()
    R["account_label_shown"] = "User A (a@example.com)" in labels()
    R["signin_button_hidden_when_signed_in"] = not button("Sign in").isVisible() if w.isVisible() else True
    spin = w.findChild(W.QSpinBox); slider = w.findChild(W.QSlider)
    R["interval_initial_minutes"] = (spin.value(), slider.value())
    R["interval_range"] = (spin.minimum(), spin.maximum())
    spin.setValue(7)
    R["slider_follows_spin"] = slider.value() == 7
    sent.clear()
    QtCore.QTimer.singleShot(1300, t2)
def t2():
    R["interval_saved_seconds"] = Config.load(paths).interval
    R["interval_reload_sent"] = "reload" in sent
    window().findChild(W.QSlider).setValue(60)
    QtCore.QTimer.singleShot(1300, t3)
def t3():
    R["slider_max_saved_seconds"] = Config.load(paths).interval
    sent.clear()
    button("Sign out").click()
    QtCore.QTimer.singleShot(1000, t4)
def t4():
    R["sign_out_command"] = [c for c in sent if c.startswith("sign_out")]
    sent.clear(); infos.clear()
    FakeGD.ident = {"id": "A", "email": "a@example.com", "name": "User A"}
    button("Switch Google").click()                  # same account chosen again
    QtCore.QTimer.singleShot(2200, t5)
def t5():
    R["same_account_message"] = [t for t, _ in infos]
    R["same_account_state_unchanged"] = account.read(paths)["id"] == "A" and Config.load(paths).root == old_root
    sent.clear(); infos.clear()
    FakeGD.ident = {"id": "B", "email": "b@example.com", "name": "User B"}
    button("Switch Google").click()
    QtCore.QTimer.singleShot(2500, t6)
def t6():
    cfg = Config.load(paths)
    R["switched_account"] = account.read(paths)["id"]
    R["switched_folder"] = cfg.root == str(Path(new_folder).resolve()); R["switched_mode"] = cfg.mode
    R["locations_paused"] = all(e["paused"] for e in cfg.locations)
    R["old_history_parked"] = (paths.accounts_dir / "A" / "state.db").read_bytes() == b"A-history" and not (paths.state_dir / "state.db").exists()
    R["new_token_installed"] = json.loads(paths.token.read_text())["refresh_token"] == "new" and not paths.pending_token.exists()
    R["daemon_sequence"] = [c for c in sent if c != "ping"]
    R["switch_message"] = [t for t, _ in infos]
    R["old_folder_untouched"] = Path(old_root).exists()
    R["label_after_switch"] = "User B (b@example.com)" in labels()
    app.quit()

QtCore.QTimer.singleShot(1800, t1)
tray.run_tray(paths, minimized=False)
print("RESULT " + json.dumps(R))
