# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""System tray front-end (Qt). The background sync runs in its own process (see control.py)."""
import sys
from datetime import datetime
from pathlib import Path
import threading
import time
import webbrowser

from . import __version__, about, account, approvals, autostart, theme, updates
from .config import Config, MIN_MINUTES, MAX_MINUTES, minutes_to_seconds, seconds_to_minutes
from .locations import add_location
from .drive import GoogleDrive
from . import control
from .cli import single_instance

LABELS = {"daemon_down": "Background sync stopped — restarting…", "starting": "Starting…", "syncing": "Syncing…", "idle": "Up to date", "paused": "Paused",
          "offline": "Offline — will retry", "error": "Needs attention", "attention": "Synced — needs review",
          "stopped": "Stopped", "signed_out": "Signed out"}


class SignInCancelled(Exception):
    """The user backed out of a sign-in step; nothing was changed."""


def icon_theme(appearance, window_lightness):
    # Asset names refer to panel background, not icon foreground.
    if appearance == "light":
        return "dark"
    if appearance == "dark":
        return "light"
    return "dark" if window_lightness < 128 else "light"


def undecided_held(paths):
    """Held deletions the user has not decided on yet."""
    decided = approvals.load_decisions(paths)
    return [it for it in approvals.read_held(paths) if approvals.key(it) not in decided]


def next_check_text(iso, now=None):
    """'next check in 4 min' from the status file's next_check time ('' if unknown)."""
    if not iso:
        return ""
    try:
        when = datetime.fromisoformat(iso)
    except ValueError:
        return ""
    secs = (when - (now or datetime.now())).total_seconds()
    if secs < 5:
        return "checking again now"
    if secs < 60:
        return "next check in under a minute"
    minutes = round(secs / 60)
    return f"next check in {minutes} min"


def summarize(status, alive=True, now=None):
    """What the status card should say: {'kind', 'icon', 'head', 'sub', 'line'} (pure; no Qt)."""
    s = dict(status or {})
    state = s.get("state") or "starting"
    if not alive:
        state, s["error"], s["progress"] = "daemon_down", None, None
    kind, icon = theme.style_for(state)
    head = LABELS.get(state, state)
    result = s.get("last_result") or {}
    last = f"last checked {s['last_sync'][11:16]}" if s.get("last_sync") else ""
    nxt = next_check_text(s.get("next_check"), now) if state in ("idle", "attention", "offline") else ""
    sub = " · ".join(x for x in (last, nxt) if x)
    fraction, indeterminate = None, False
    if state == "syncing":
        pr, ov = s.get("progress"), s.get("overall")
        file_part = 0.0
        if pr:
            file_part = max(0.0, min(1.0, pr["done"] / pr["total"])) if pr.get("total") else 0.0
            head = f"{pr['direction'].title()}ing {pr['path'].rsplit('/', 1)[-1]}"
            sub = f"{int(100 * file_part)}%"
        if ov and ov.get("total"):
            fraction = max(0.0, min(1.0, (ov["done"] + file_part) / ov["total"]))
            sub = f"{ov['done']} of {ov['total']} done · {int(100 * fraction)}%"
        elif pr:
            fraction = file_part
        else:
            indeterminate = True
            sub = "Checking Drive and your folder for changes…"
    elif state == "attention":
        sub = " · ".join(x for x in (f"{result.get('held', 0)} pending deletions", f"{result.get('errors', 0)} errors",
                                      f"{result.get('conflicts', 0)} conflicts", sub) if x)
    elif state == "paused":
        sub = "Syncing is paused. Resume when you are ready."
    elif state == "signed_out":
        sub = "Sign in to resume syncing. Your files stay exactly where they are."
    elif state == "daemon_down":
        sub = "The tray is starting it again."
    if s.get("account_mismatch"):
        kind, icon, head, sub = "bad", "user", "Different Google account", (s.get("error") or "")
    elif s.get("auth_failed") and s.get("access_missing"):
        kind, icon, head, sub = "warn", "user", "Drive access not given", (s.get("error") or "")
    elif s.get("auth_failed"):
        kind, icon, head, sub = "warn", "user", "Please sign in again", "Google needs you to sign in again to keep syncing."
    elif s.get("setup_error"):
        head = "Google Drive access is turned off"
        kind, sub = "bad", (s.get("error") or "").replace(head + ": ", "", 1)
        sub = sub[:1].upper() + sub[1:]
    elif s.get("error"):
        sub = s["error"][:200]
    line = head + (" — " + sub if sub else "")
    return {"kind": kind, "icon": icon, "head": head, "sub": sub, "line": line,
            "fraction": fraction if state == "syncing" else None, "indeterminate": indeterminate and state == "syncing"}


def _neutral(widget):
    from .qt import QtGui
    return widget.palette().color(QtGui.QPalette.ColorRole.WindowText)


def make_button(W, text, icon_name=None, role=None, color=None):
    b = W.QPushButton(text)
    if icon_name:
        b.setIcon(theme.icon(icon_name, color or ("white" if role == "primary" else _neutral(b))))
    if role:
        b.setProperty("role", role)
    return b


def make_card(W, title, icon_name):
    frame = W.QFrame(); frame.setObjectName("card")
    outer = W.QVBoxLayout(frame); outer.setContentsMargins(14, 12, 14, 14); outer.setSpacing(8)
    head = W.QHBoxLayout(); head.setSpacing(8)
    ic = W.QLabel(); ic.setPixmap(theme.icon(icon_name, theme.ACCENT).pixmap(18, 18))
    t = W.QLabel(title); t.setObjectName("cardTitle")
    head.addWidget(ic); head.addWidget(t); head.addStretch(1)
    outer.addLayout(head)
    body = W.QVBoxLayout(); body.setSpacing(8)
    outer.addLayout(body)
    return frame, body


def hint(W, text=""):
    label = W.QLabel(text); label.setObjectName("hint"); label.setWordWrap(True)
    return label


def links_label(W):
    """'Privacy policy · tuxsync.com' as clickable links (opens in the user's browser)."""
    label = W.QLabel(f'<a href="{about.PRIVACY_URL}">Privacy policy</a> &nbsp;&middot;&nbsp; '
                     f'<a href="{about.WEBSITE_URL}">tuxsync.com</a> &nbsp;&middot;&nbsp; '
                     f'<a href="mailto:{about.CONTACT_EMAIL}">{about.CONTACT_EMAIL}</a>')
    label.setObjectName("hint"); label.setOpenExternalLinks(True)
    return label


def ask_folder(W, parent, title, text, default, validate=None):
    """Ask for a folder; returns its path or None if cancelled. ``validate(path)`` raises ValueError to refuse."""
    dlg = W.QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.resize(560, 220)
    lay = W.QVBoxLayout(dlg)
    intro = W.QLabel(text); intro.setWordWrap(True)
    lay.addWidget(intro)
    row = W.QHBoxLayout()
    field = W.QLineEdit(default)
    browse = W.QPushButton("Choose…")
    row.addWidget(field); row.addWidget(browse)
    lay.addLayout(row)
    problem = W.QLabel(""); problem.setWordWrap(True); problem.setStyleSheet(f"color: {theme.KINDS['bad']};")
    lay.addWidget(problem)
    buttons = W.QDialogButtonBox(W.QDialogButtonBox.StandardButton.Ok | W.QDialogButtonBox.StandardButton.Cancel)
    lay.addWidget(buttons)

    def pick():
        d = W.QFileDialog.getExistingDirectory(dlg, title, field.text())
        if d:
            field.setText(d)

    def accept():
        path = field.text().strip()
        if not path:
            problem.setText("Please choose a folder.")
            return
        try:
            if validate:
                validate(path)
        except ValueError as exc:
            problem.setText(str(exc))
            return
        dlg.accept()
    browse.clicked.connect(pick)
    buttons.accepted.connect(accept)
    buttons.rejected.connect(dlg.reject)
    if dlg.exec() == W.QDialog.DialogCode.Accepted:
        return field.text().strip()
    return None


def review_deletions(W, parent, paths, on_change=None):
    """Lists deletions TuxSync is holding; the user chooses per item to delete or keep. Returns the dialog."""
    items = undecided_held(paths)
    dlg = W.QDialog(parent)
    dlg.setWindowTitle("Pending deletions")
    dlg.resize(760, 460)
    lay = W.QVBoxLayout(dlg)
    top = W.QHBoxLayout()
    badge = W.QLabel(); badge.setPixmap(theme.badge("warning", theme.KINDS["warn"], 44))
    intro = W.QLabel("TuxSync noticed these deletions and is waiting for your OK. Nothing has been deleted yet.\n"
                     "Delete: go ahead (files go to Drive's trash or TuxSync's recovery folder, never permanently).\n"
                     "Keep: leave the file alone, or bring it back.")
    intro.setWordWrap(True)
    top.addWidget(badge); top.addWidget(intro, 1)
    lay.addLayout(top)
    table = W.QTableWidget(0, 2)
    table.setHorizontalHeaderLabels(["What would happen", "File"])
    table.setSelectionBehavior(W.QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(W.QAbstractItemView.SelectionMode.ExtendedSelection)
    table.setEditTriggers(W.QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setStretchLastSection(True)
    table.setColumnWidth(0, 300)
    lay.addWidget(table)
    empty = W.QLabel("Nothing is waiting for approval.")
    lay.addWidget(empty)
    row = W.QHBoxLayout()
    buttons = {"Select all": make_button(W, "Select all"),
               "Delete selected": make_button(W, "Delete selected", "trash", "danger", theme.KINDS["bad"]),
               "Keep selected": make_button(W, "Keep selected", "check", "safe", theme.KINDS["ok"]),
               "Close": make_button(W, "Close")}
    for b in buttons.values():
        row.addWidget(b)
    lay.addLayout(row)
    warn_icon = theme.icon("warning", theme.KINDS["warn"])

    def fill():
        table.setRowCount(len(items))
        for i, it in enumerate(items):
            first = W.QTableWidgetItem(it["label"]); first.setIcon(warn_icon)
            table.setItem(i, 0, first)
            table.setItem(i, 1, W.QTableWidgetItem(it["path"]))
        empty.setVisible(not items)
        table.setVisible(bool(items))
        for name in ("Select all", "Delete selected", "Keep selected"):
            buttons[name].setEnabled(bool(items))

    def apply(decision):
        rows = sorted({i.row() for i in table.selectedIndexes()}, reverse=True)
        if not rows:
            return
        if decision == approvals.APPROVE:
            answer = W.QMessageBox.question(dlg, "Delete", f"Go ahead with deleting {len(rows)} item(s)?")
            if answer != W.QMessageBox.StandardButton.Yes:
                return
        approvals.decide(paths, [items[r] for r in rows], decision)
        for r in rows:
            items.pop(r)
        fill()
        if on_change:
            on_change()

    buttons["Select all"].clicked.connect(table.selectAll)
    buttons["Delete selected"].clicked.connect(lambda: apply(approvals.APPROVE))
    buttons["Keep selected"].clicked.connect(lambda: apply(approvals.REJECT))
    buttons["Close"].clicked.connect(dlg.accept)
    fill()
    dlg.show()
    return dlg


def first_run_wizard(W, QtCore, paths, cfg, sign_in_async):
    """Welcome window: pick the sync folder, click 'Sign in with Google'. Returns True once signed in."""
    from .qt import QtGui
    dlg = W.QDialog()
    dlg.setWindowTitle("Welcome to TuxSync")
    dlg.setStyleSheet(theme.stylesheet(dlg.palette()))
    lay = W.QVBoxLayout(dlg)
    lay.setContentsMargins(22, 20, 22, 20); lay.setSpacing(12)
    top = W.QHBoxLayout()
    logo = W.QLabel()
    logo_path = Path(__file__).with_name("tuxsync.png")
    if logo_path.exists():
        logo.setPixmap(QtGui.QPixmap(str(logo_path)).scaled(64, 64, QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                                                            QtCore.Qt.TransformationMode.SmoothTransformation))
    title = W.QLabel("Welcome to TuxSync"); title.setObjectName("appTitle")
    top.addWidget(logo); top.addWidget(title, 1)
    lay.addLayout(top)
    lay.addWidget(W.QLabel("TuxSync keeps a folder on this computer in step with your Google Drive.\n\n"
                           "1. Choose the folder to sync.\n"
                           "2. Click \"Sign in with Google\". Your browser opens Google's own sign-in page;\n"
                           "    TuxSync never sees your password.\n\n"
                           "TuxSync starts in a safe download-only mode. You can change that later."))
    row = W.QHBoxLayout()
    folder = W.QLineEdit(str(Path(cfg.root).expanduser()))
    browse = make_button(W, "Choose…", "folder")
    row.addWidget(folder); row.addWidget(browse)
    lay.addLayout(row)
    status = W.QLabel("")
    status.setWordWrap(True)
    lay.addWidget(status)
    auto = W.QCheckBox("Start TuxSync when I log in")
    auto.setChecked(True)
    lay.addWidget(auto)
    go = make_button(W, "Sign in with Google", "globe", "primary")
    go.setDefault(True)
    go.setMinimumHeight(38)
    lay.addWidget(go)
    lay.addWidget(links_label(W))

    def pick():
        d = W.QFileDialog.getExistingDirectory(dlg, "Folder to sync", folder.text())
        if d:
            folder.setText(d)
    browse.clicked.connect(pick)

    def start():
        path = folder.text().strip()
        if not path:
            status.setText("Please choose a folder.")
            return
        try:
            cfg.root = str(Path(path).expanduser().resolve())
            cfg.save(paths)
        except (OSError, ValueError) as exc:
            status.setText(f"Could not save the folder choice: {exc}")
            return
        go.setEnabled(False); browse.setEnabled(False); folder.setEnabled(False)
        status.setText("Finish signing in in your browser, then come back here…")

        def done(error):
            if error is not None:
                status.setText("Nothing was changed." if isinstance(error, SignInCancelled)
                               else f"Sign-in did not complete: {error}")
                go.setEnabled(True); browse.setEnabled(True); folder.setEnabled(True)
                return
            if auto.isChecked():
                try:
                    autostart.enable()
                except OSError:
                    pass                                  # not essential; it can be switched on later in settings
            dlg.accept()
        sign_in_async(done)
    go.clicked.connect(start)
    return dlg.exec() == W.QDialog.DialogCode.Accepted


def run_tray(paths, minimized=False):
    from .qt import QtCore, QtGui, QtWidgets as W
    from pathlib import Path
    app = W.QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("TuxSync")
    # At login the panel may still be starting: wait for the tray to appear (up to a minute when autostarted).
    deadline = time.monotonic() + (60 if minimized else 3)
    while not W.QSystemTrayIcon.isSystemTrayAvailable() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.5)
    if not W.QSystemTrayIcon.isSystemTrayAvailable():
        print("No system tray available; use 'tuxsync daemon' instead.")
        return 1
    lock = single_instance(paths, "tray.lock")       # the tray is only a front-end; syncing runs in its own process
    if not lock:
        print("TuxSync is already running.")
        return 1
    cfg = Config.load(paths)
    timers = []                       # keeps QTimers alive
    respawn = {"at": 0.0}
    ui = {"window": None}             # the control window, once built (dialogs use it as their parent)
    busy = {"switching": False}       # while an account change runs, do not restart the background sync under it
    notified = {"signin": False, "held": 0}   # must exist before the welcome window: sign-in finishing uses it

    def current():
        try:
            return Config.load(paths)
        except (OSError, ValueError):
            return cfg

    def ctl(cmd):
        return control.send(paths, cmd, timeout=2.0)

    def run_async(fn, done):
        """Run fn() off the GUI thread; done(value, error) is called on the GUI thread."""
        result = {}

        def work():
            try:
                result["value"], result["error"] = fn(), None
            except Exception as exc:                  # noqa: BLE001 - shown to the user
                result["value"], result["error"] = None, exc
        th = threading.Thread(target=work, daemon=True)
        th.start()
        poll = QtCore.QTimer()
        poll.setInterval(300)

        def check():
            if th.is_alive():
                return
            poll.stop()
            timers.remove(poll)
            done(result.get("value"), result.get("error"))
        poll.timeout.connect(check)
        poll.start()
        timers.append(poll)

    def browser_sign_in(done):
        """Google's browser sign-in into a *pending* token, so nothing changes until the result is accepted."""
        def work():
            pending = account.begin_sign_in(paths)
            gd = GoogleDrive(paths, interactive=True, token_path=pending)
            gd.credentials()
            return gd.identity()
        run_async(work, done)

    def finish_sign_in(identity, error, done, announce_same=False):
        """Accept (or refuse) a finished browser sign-in. done(error or None) is called when it is over."""
        if error is not None:
            account.discard_pending(paths)
            done(error)
            return
        if identity is None:
            account.discard_pending(paths)
            done(RuntimeError("Google did not say which account this is. Please try again."))
            return
        info = account.plan(paths, identity)
        folder = None
        if info["action"] == "switch":
            who, was = account.label(identity), account.label(info["from"])
            if info["restore"]:
                again = W.QMessageBox.question(
                    ui["window"], "Welcome back",
                    f"You are signing in as {who}, which TuxSync has synced before.\n\n"
                    f"It will pick up where it left off, in:\n{info['restore']['root']}\n\n"
                    f"The current account ({was}) is parked safely and comes back if you switch back. "
                    "Nothing is deleted. Your backup locations are paused. Continue?")
                if again != W.QMessageBox.StandardButton.Yes:
                    account.discard_pending(paths)
                    done(SignInCancelled())
                    return
            else:
                folder = ask_folder(
                    W, ui["window"], "Folder for the new account",
                    f"You are signing in as {who}, a different account from {was}.\n\n"
                    "Each account gets its own folder so their files never mix. Choose a new or empty folder for "
                    f"{who}. It starts in the safe download-only mode, and your Additional backup locations are "
                    f"paused. {was}'s folder and sync history are kept untouched, and nothing is deleted.",
                    info["default_folder"],
                    validate=lambda path: account.check_folder(paths, current(), path))
                if not folder:
                    account.discard_pending(paths)
                    done(SignInCancelled())
                    return
        busy["switching"] = True

        def work():
            return account.complete_sign_in(paths, identity, folder=folder,
                                            send=lambda c, t=2.0: control.send(paths, c, timeout=t))

        def after(result, err):
            busy["switching"] = False
            if err is not None:
                account.discard_pending(paths)
                done(err)
                return
            notified["signin"] = False
            if result.get("switched"):
                paused = result.get("paused_locations", 0)
                W.QMessageBox.information(
                    ui["window"], "Account switched",
                    f"Now syncing {account.label(identity)}\nFolder: {result['root']}\n"
                    + ("Mode: download only (safe). Change it when you are ready.\n" if not result.get("restored")
                       else f"Mode: {result['mode']} (as you left it).\n")
                    + (f"{paused} backup location(s) were paused so your local folders do not start uploading to "
                       "this account. Resume them when you want that.\n" if paused else "")
                    + "\nThe previous account's folder and history were left untouched.")
            elif announce_same and result.get("action") == "same":
                W.QMessageBox.information(ui["window"], "Same account",
                                          f"That is the same account ({account.label(identity)}), so nothing changed.")
            done(None)
        run_async(work, after)

    def sign_in_async(done, announce_same=False):
        """Full sign-in: browser, identity check, switch handling. done(error or None) runs on the GUI thread."""
        browser_sign_in(lambda identity, error: finish_sign_in(identity, error, done, announce_same))

    if not GoogleDrive(paths).signed_in() and account.read(paths) is None:
        # first run only; someone who signed out deliberately gets the status card and a Sign in button instead
        if GoogleDrive(paths).client_file() is None:
            W.QMessageBox.critical(None, "TuxSync", "This build of TuxSync has no Google client ID, so sign-in is "
                                   "not possible. See the README (\"Building a release\").")
            return 1
        if not first_run_wizard(W, QtCore, paths, cfg, sign_in_async):
            return 0                                  # user closed the welcome window
    if not control.ensure_daemon(paths):
        W.QMessageBox.warning(None, "TuxSync", "The background sync did not start. TuxSync will keep trying; "
                              f"see the log for details:\n{paths.log_file}")

    icon_path = Path(__file__).with_name("tuxsync.png")
    icon = QtGui.QIcon(str(icon_path)) if icon_path.exists() else app.style().standardIcon(W.QStyle.SP_DriveNetIcon)
    app.setWindowIcon(icon)
    tray = W.QSystemTrayIcon(icon)
    tray_icons = {}
    last_icon = None

    def update_tray_icon(state):
        nonlocal last_icon
        kind = {"idle": "idle", "syncing": "syncing", "starting": "syncing",
                "paused": "paused", "stopped": "paused", "signed_out": "paused"}.get(state, "error")
        theme_name = icon_theme(cfg.tray_appearance, app.palette().color(QtGui.QPalette.ColorRole.Window).lightness())
        key = (kind, theme_name)
        if key == last_icon:
            return
        if key not in tray_icons:
            qicon = QtGui.QIcon()
            for size in (16, 22, 24, 32, 48, 64):
                qicon.addFile(str(Path(__file__).with_name(f"tray-{kind}-{theme_name}-{size}.png")), QtCore.QSize(size, size))
            tray_icons[key] = qicon if not qicon.isNull() else icon
        tray.setIcon(tray_icons[key])
        last_icon = key

    update_tray_icon("starting")
    menu = W.QMenu()
    neutral = app.palette().color(QtGui.QPalette.ColorRole.WindowText)

    def menu_action(text, icon_name, callback=None):
        act = menu.addAction(theme.icon(icon_name, neutral), text)
        if callback:
            act.triggered.connect(lambda checked=False: callback())
        return act

    status_action = menu.addAction("Starting…"); status_action.setEnabled(False)
    menu.addSeparator()
    open_url = lambda p: QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(p)))

    def open_guide():
        guide = about.guide_path()
        if guide is None:
            W.QMessageBox.warning(ui.get("window"), "User guide", "The user guide file was not found on this computer.\n"
                                  "Reinstalling TuxSync puts it back.")
            return
        open_url(guide)
    menu_action("Open Drive folder", "folder", lambda: open_url(Path(current().root).expanduser()))
    menu_action("Open Drive in browser", "globe", lambda: webbrowser.open("https://drive.google.com"))
    menu_action("Sync now", "sync", lambda: ctl("sync_now"))
    toggle = menu_action("Pause syncing", "pause")

    def toggle_pause():
        if control.read_status(paths).get("paused"):
            ctl("resume")
        else:
            ctl("pause")
    toggle.triggered.connect(lambda checked=False: toggle_pause())
    window = W.QWidget()
    ui["window"] = window
    review_dialogs = []

    def review():
        review_dialogs[:] = [review_deletions(W, window, paths, lambda: ctl("sync_now"))]

    window.setWindowTitle("TuxSync")
    window.setStyleSheet(theme.stylesheet(window.palette()))
    frame = W.QVBoxLayout(window); frame.setContentsMargins(0, 0, 0, 0)
    scroll = W.QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(W.QFrame.Shape.NoFrame)
    frame.addWidget(scroll)
    page = W.QWidget(); scroll.setWidget(page)
    layout = W.QVBoxLayout(page); layout.setContentsMargins(18, 16, 18, 18); layout.setSpacing(12)

    # ---- header
    header = W.QHBoxLayout(); header.setSpacing(12)
    logo = W.QLabel()
    if icon_path.exists():
        logo.setPixmap(QtGui.QPixmap(str(icon_path)).scaled(44, 44, QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                                                            QtCore.Qt.TransformationMode.SmoothTransformation))
    title_box = W.QVBoxLayout(); title_box.setSpacing(0)
    app_title = W.QLabel("TuxSync"); app_title.setObjectName("appTitle")
    app_version = W.QLabel(f"Sync client for Google Drive on Linux · version {__version__}"); app_version.setObjectName("appVersion")
    title_box.addWidget(app_title); title_box.addWidget(app_version)
    header.addWidget(logo); header.addLayout(title_box, 1)
    layout.addLayout(header)

    # ---- status card
    status_card = W.QFrame(); status_card.setObjectName("statusCard"); status_card.setProperty("kind", "idle")
    srow = W.QHBoxLayout(status_card); srow.setContentsMargins(14, 12, 14, 12); srow.setSpacing(12)
    status_badge = W.QLabel(); status_badge.setFixedSize(48, 48)
    stext = W.QVBoxLayout(); stext.setSpacing(2)
    status_head = W.QLabel("Starting…"); status_head.setObjectName("statusHead")
    status_sub = W.QLabel(""); status_sub.setObjectName("statusSub"); status_sub.setWordWrap(True)
    status_bar = W.QProgressBar(); status_bar.setTextVisible(False); status_bar.setRange(0, 1000); status_bar.setVisible(False)
    stext.addWidget(status_head); stext.addWidget(status_sub); stext.addWidget(status_bar)
    sync_button = make_button(W, "Sync now", "sync", "primary")
    sync_button.clicked.connect(lambda: ctl("sync_now"))
    pause_button = make_button(W, "Pause", "pause")
    pause_button.clicked.connect(toggle_pause)
    sbuttons = W.QVBoxLayout(); sbuttons.setSpacing(6)
    sbuttons.addWidget(sync_button); sbuttons.addWidget(pause_button)
    srow.addWidget(status_badge); srow.addLayout(stext, 1); srow.addLayout(sbuttons)
    layout.addWidget(status_card)

    held_button = make_button(W, "Review pending deletions…", "warning", "warn", theme.KINDS["warn"])
    held_button.clicked.connect(review)
    held_button.setVisible(False)
    layout.addWidget(held_button)

    update_info = {"latest": None}
    update_button = make_button(W, "", "cloud", "primary")
    update_button.setVisible(False)
    update_button.clicked.connect(lambda: updates.open_updater(update_info["latest"]))
    update_hint = hint(W, ""); update_hint.setWordWrap(True); update_hint.setVisible(False)
    layout.addWidget(update_button); layout.addWidget(update_hint)

    # ---- account
    acct_frame, acct_body = make_card(W, "Google account", "user")
    who_label = W.QLabel(); who_label.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
    who_label.setStyleSheet("font-weight: 600; font-size: 14px;")
    acct_body.addWidget(who_label)
    acct_hint = hint(W, "Signing out or switching accounts never deletes anything on this computer or in Drive.")
    acct_body.addWidget(acct_hint)
    arow = W.QHBoxLayout(); arow.setSpacing(8)
    signin_button = make_button(W, "Sign in with Google…", "globe", "primary")
    switch_button = make_button(W, "Switch Google account…", "switch")
    signout_button = make_button(W, "Sign out", "signout")
    for b in (signin_button, switch_button, signout_button):
        arow.addWidget(b)
    arow.addStretch(1)
    acct_body.addLayout(arow)
    layout.addWidget(acct_frame)

    def sign_in_again():
        def done(error):
            if error is None or isinstance(error, SignInCancelled):
                refresh_all()
                return
            W.QMessageBox.warning(window, "Sign in", f"Sign-in did not complete: {error}")
        sign_in_async(done, announce_same=False)

    def switch_account():
        ok = W.QMessageBox.question(
            window, "Switch Google account",
            "Your browser will open Google's sign-in page, where you can choose or add a different account.\n\n"
            "If it is a different account, TuxSync gives it its own folder and keeps your current account's "
            "folder and sync history safe, so you can switch back later. Nothing is deleted.\n\nContinue?")
        if ok != W.QMessageBox.StandardButton.Yes:
            return

        def done(error):
            if error is None or isinstance(error, SignInCancelled):
                refresh_all()
                return
            W.QMessageBox.warning(window, "Switch account", f"The account was not changed: {error}")
        sign_in_async(done, announce_same=True)

    def sign_out():
        box = W.QMessageBox(window)
        box.setIcon(W.QMessageBox.Icon.Question)
        box.setWindowTitle("Sign out")
        box.setText(f"Sign out of {account.label(account.read(paths))}?\n\nSyncing stops until you sign in again. "
                    "Your files, here and in Drive, are not touched.")
        revoke = W.QCheckBox("Also remove TuxSync's access from my Google account\n(this signs TuxSync out on your other computers too)")
        box.setCheckBox(revoke)
        box.setStandardButtons(W.QMessageBox.StandardButton.Yes | W.QMessageBox.StandardButton.Cancel)
        box.button(W.QMessageBox.StandardButton.Yes).setText("Sign out")
        if box.exec() != W.QMessageBox.StandardButton.Yes:
            return
        want_revoke = revoke.isChecked()

        def work():
            if control.is_running(paths):
                reply = control.send(paths, "sign_out_revoke" if want_revoke else "sign_out", timeout=75)
                if not reply or not reply.get("ok"):
                    raise RuntimeError("A sync is still busy. Please try again in a moment.")
            else:
                account.sign_out(paths, revoke=want_revoke)

        def after(_value, err):
            if err is not None:
                W.QMessageBox.warning(window, "Sign out", str(err))
            refresh_all()
        run_async(work, after)
    signin_button.clicked.connect(sign_in_again)
    switch_button.clicked.connect(switch_account)
    signout_button.clicked.connect(sign_out)

    # ---- sync settings
    sync_frame, sync_body = make_card(W, "Sync", "sync")
    info = hint(W)
    sync_body.addWidget(info)
    mode_row = W.QHBoxLayout()
    mode = W.QComboBox()
    mode.addItems(["download", "backup", "two-way"])
    mode.setCurrentText(cfg.mode)
    mode_row.addWidget(W.QLabel("Mode")); mode_row.addWidget(mode, 1)
    save = make_button(W, "Save sync mode", "check")
    mode_row.addWidget(save)
    sync_body.addLayout(mode_row)

    def save_mode():
        if mode.currentText() == Config.load(paths).mode:
            return
        if W.QMessageBox.question(window, "Change sync mode", "Change the sync mode? Two-way and backup can upload local files.") != W.QMessageBox.StandardButton.Yes:
            return
        updated = Config.load(paths)
        updated.mode = mode.currentText()
        updated.save(paths)
        applied()
    save.clicked.connect(save_mode)

    interval_title = W.QLabel("Check Google Drive for changes every")
    interval_title.setStyleSheet("font-weight: 600;")
    sync_body.addWidget(interval_title)
    irow = W.QHBoxLayout(); irow.setSpacing(10)
    interval_slider = W.QSlider(QtCore.Qt.Orientation.Horizontal)
    interval_slider.setRange(MIN_MINUTES, MAX_MINUTES)
    interval_spin = W.QSpinBox(); interval_spin.setRange(MIN_MINUTES, MAX_MINUTES); interval_spin.setSuffix(" min")
    interval_spin.setMinimumWidth(90)
    irow.addWidget(interval_slider, 1); irow.addWidget(interval_spin)
    sync_body.addLayout(irow)
    interval_note = hint(W)
    sync_body.addWidget(interval_note)
    interval_state = {"saved": False, "watching": True, "odd": None}
    debounce = QtCore.QTimer(); debounce.setSingleShot(True); debounce.setInterval(700)

    def describe_interval():
        n = interval_spin.value()
        text = f"TuxSync looks for changes on Google Drive every {n} minute{'s' if n != 1 else ''}. "
        text += ("Changes you make on this computer are noticed within seconds."
                 if interval_state["watching"] else
                 "File watching is off, so changes on this computer wait for the next check "
                 "(install python3-watchdog to notice them within seconds).")
        if interval_state["odd"]:
            text += f" The settings file currently says {interval_state['odd']} seconds; saving here replaces that."
        interval_note.setText(("Saved. " if interval_state["saved"] else "") + text)

    def interval_changed(value):
        for w in (interval_slider, interval_spin):
            if w.value() != value:
                w.blockSignals(True); w.setValue(value); w.blockSignals(False)
        interval_state["saved"] = False
        describe_interval()
        debounce.start()

    def save_interval():
        try:
            updated = Config.load(paths)
            updated.interval = minutes_to_seconds(interval_spin.value())
            updated.save(paths)
        except (OSError, ValueError) as exc:
            W.QMessageBox.warning(window, "Check interval", f"Could not save: {exc}")
            return
        interval_state["saved"], interval_state["odd"] = True, None
        describe_interval()
        ctl("reload")                       # applies right away: the next check is scheduled from now
    interval_slider.valueChanged.connect(interval_changed)
    interval_spin.valueChanged.connect(interval_changed)
    debounce.timeout.connect(save_interval)

    deletes = W.QCheckBox("Propagate main sync deletions")
    deletes.setChecked(cfg.propagate_deletes)
    unlimited = W.QCheckBox("Allow large deletion batches without approval (advanced)")
    unlimited.setChecked(cfg.unlimited_deletes)
    sync_body.addWidget(deletes); sync_body.addWidget(unlimited)

    def save_deletes():
        if W.QMessageBox.question(window, "Deletion settings", "Save deletion settings? Cloud items go to trash; local items go to recovery.") != W.QMessageBox.StandardButton.Yes: return
        updated = Config.load(paths)
        updated.propagate_deletes = deletes.isChecked()
        updated.unlimited_deletes = unlimited.isChecked()
        updated.save(paths)
        applied()
    b = make_button(W, "Save deletion settings", "check"); b.clicked.connect(save_deletes)
    drow = W.QHBoxLayout(); drow.addStretch(1); drow.addWidget(b)
    sync_body.addLayout(drow)
    layout.addWidget(sync_frame)

    def applied(title="Settings saved"):
        ctl("reload")
        refresh_info()
        W.QMessageBox.information(window, title, "Saved. The change applies to the next sync; no restart is needed.")

    def refresh_info():
        try:
            c = Config.load(paths)
        except (OSError, ValueError):
            return
        info.setText(f"Local folder: {c.root}\nRemote folder: {c.remote_root}\nDeletion propagation: {c.propagate_deletes}")

    # ---- backup locations
    loc_frame, loc_body = make_card(W, "Additional backup locations (keep all versions)", "shield")
    locations = W.QListWidget(); locations.setMinimumHeight(70); locations.setMaximumHeight(120)
    loc_body.addWidget(locations)

    def reload_locations():
        locations.clear()
        for entry in Config.load(paths).locations:
            locations.addItem(entry['source'] + (' [paused]' if entry['paused'] else ''))

    def edit_locations(action):
        updated = Config.load(paths)
        try:
            if action in ('file', 'folder'):
                source = W.QFileDialog.getExistingDirectory(window, 'Select backup folder') if action == 'folder' else W.QFileDialog.getOpenFileName(window, 'Select backup file')[0]
                if not source: return
                add_location(updated, source)
            else:
                row = locations.currentRow()
                if row < 0: return
                if action == 'pause': updated.locations[row]['paused'] = not updated.locations[row]['paused']
                elif action == 'edit':
                    entry = updated.locations[row]
                    name, ok = W.QInputDialog.getText(window, 'Destination', 'Google Drive folder name:', text=entry.get('destination_name', Path(entry['source']).name))
                    if not ok: return
                    patterns, ok = W.QInputDialog.getText(window, 'Exclusions', 'Name glob patterns separated by commas:', text=', '.join(entry.get('exclusions', [])))
                    if not ok: return
                    entry['destination_name'] = name.strip()
                    entry['exclusions'] = [x.strip() for x in patterns.split(',') if x.strip()]
                else: updated.locations.pop(row)
            updated.save(paths); reload_locations()
            ctl("reload")
            W.QMessageBox.information(window, 'Saved', 'Saved. Applies to the next backup run (no restart needed). Existing backup files are not deleted.')
        except Exception as exc:
            W.QMessageBox.warning(window, 'Backup settings', str(exc))
    lrow = W.QHBoxLayout(); lrow.setSpacing(6)
    for label, action, glyph in [('Add File', 'file', 'plus'), ('Add Folder', 'folder', 'folder'), ('Edit', 'edit', 'edit'),
                                 ('Pause / Resume', 'pause', 'pause'), ('Remove', 'remove', 'trash')]:
        b = make_button(W, label, glyph); b.clicked.connect(lambda checked=False, a=action: edit_locations(a)); lrow.addWidget(b)
    loc_body.addLayout(lrow)
    backup_status = hint(W)
    loc_body.addWidget(backup_status)
    layout.addWidget(loc_frame)

    # ---- startup and appearance
    app_frame, app_body = make_card(W, "Startup and appearance", "clockwise")
    login = W.QCheckBox("Start TuxSync when I log in")
    login.setChecked(autostart.is_enabled())

    def toggle_login(on):
        try:
            autostart.enable() if on else autostart.disable()
        except OSError as exc:
            W.QMessageBox.warning(window, "Start at login", f"Could not change this setting: {exc}")
            login.blockSignals(True); login.setChecked(autostart.is_enabled()); login.blockSignals(False)
    login.toggled.connect(toggle_login)
    app_body.addWidget(login)
    notify_updates = W.QCheckBox("Tell me when a new version of TuxSync is available")
    notify_updates.setChecked(bool(getattr(cfg, "check_updates", True)))
    notify_updates.setToolTip("Once a day TuxSync reads a small file on tuxsync.com with the newest version number. "
                              "Nothing about you or your files is sent.")

    def toggle_update_notice(on):
        try:
            updated = Config.load(paths)
            updated.check_updates = bool(on)
            updated.save(paths)
        except (OSError, ValueError) as exc:
            notify_updates.blockSignals(True); notify_updates.setChecked(not on); notify_updates.blockSignals(False)
            W.QMessageBox.warning(window, "Could not save this setting", str(exc))
            return
        cfg.check_updates = bool(on)
        if on:
            check_for_update()
        else:
            show_update(None)
    notify_updates.toggled.connect(toggle_update_notice)
    app_body.addWidget(notify_updates)
    arow2 = W.QHBoxLayout()
    arow2.addWidget(W.QLabel("Tray icon appearance"))
    appearance = W.QComboBox()
    for label, value in [("Automatic (application theme)", "auto"),
                         ("Light icons (for dark panels)", "light"),
                         ("Dark icons (for light panels)", "dark")]:
        appearance.addItem(label, value)
    appearance.setCurrentIndex(appearance.findData(cfg.tray_appearance))
    arow2.addWidget(appearance, 1)
    app_body.addLayout(arow2)

    def save_appearance(index):
        value = appearance.itemData(index)
        try:
            updated = Config.load(paths)
            updated.tray_appearance = value
            updated.save(paths)
        except (OSError, ValueError) as exc:
            appearance.blockSignals(True)
            appearance.setCurrentIndex(appearance.findData(cfg.tray_appearance))
            appearance.blockSignals(False)
            W.QMessageBox.warning(window, "Could not save appearance", str(exc))
            return
        cfg.tray_appearance = value
        update_tray_icon(control.read_status(paths).get("state", "starting"))
    appearance.currentIndexChanged.connect(save_appearance)
    layout.addWidget(app_frame)

    # ---- about
    about_frame, about_body = make_card(W, "About TuxSync", "book")
    about_name = W.QLabel(f"{about.APP_NAME} {__version__}"); about_name.setObjectName("aboutName")
    about_dev = W.QLabel(f"Developer: {about.DEVELOPER}"); about_dev.setObjectName("aboutDeveloper")
    about_body.addWidget(about_name); about_body.addWidget(about_dev)
    about_body.addWidget(hint(W, about.COPYRIGHT))
    about_body.addWidget(hint(W, f"Licence: {about.LICENSE_NAME}. Free software, no warranty."))
    about_notice = hint(W, about.NOTICE); about_notice.setWordWrap(True)
    about_body.addWidget(about_notice)
    about_body.addWidget(links_label(W))
    guide_button = make_button(W, "Open user guide", "book", "primary")
    guide_button.clicked.connect(open_guide)
    grow = W.QHBoxLayout(); grow.addWidget(guide_button); grow.addStretch(1)
    about_body.addLayout(grow)
    layout.addWidget(about_frame)

    # ---- shortcuts
    links = W.QHBoxLayout(); links.setSpacing(6)
    for label, glyph, callback in [("My Drive folder", "folder", lambda: open_url(Path(current().root).expanduser())),
                                   ("Drive in browser", "globe", lambda: webbrowser.open("https://drive.google.com")),
                                   ("Recovery folder", "box", lambda: open_url(paths.trash)),
                                   ("Log", "log", lambda: open_url(paths.log_file))]:
        button = make_button(W, label, glyph)
        button.clicked.connect(callback)
        links.addWidget(button)
    layout.addLayout(links)
    layout.addStretch(1)

    def load_widgets_from_config():
        """Show the saved settings (after a switch of accounts, or on start)."""
        try:
            c = Config.load(paths)
        except (OSError, ValueError):
            return
        for w in (mode, interval_slider, interval_spin, deletes, unlimited):
            w.blockSignals(True)
        mode.setCurrentText(c.mode)
        minutes = seconds_to_minutes(c.interval)
        interval_slider.setValue(minutes); interval_spin.setValue(minutes)
        deletes.setChecked(c.propagate_deletes); unlimited.setChecked(c.unlimited_deletes)
        for w in (mode, interval_slider, interval_spin, deletes, unlimited):
            w.blockSignals(False)
        interval_state["odd"] = c.interval if c.interval != minutes_to_seconds(minutes) else None
        interval_state["saved"] = False
        describe_interval()
        refresh_info()
        reload_locations()

    def refresh_account():
        who = account.read(paths)
        signed_in = paths.token.exists()
        status = control.read_status(paths)
        if signed_in:
            who_label.setText(account.label(who) if who else "Signed in")
        else:
            who_label.setText("Signed out" + (f" (last account: {account.label(who)})" if who else ""))
        signin_button.setVisible(not signed_in or bool(status.get("auth_failed")))
        signin_button.setText("Sign in with Google…" if not signed_in else "Sign in again…")
        switch_button.setVisible(signed_in)
        signout_button.setVisible(signed_in)

    def refresh_all():
        refresh_account()
        load_widgets_from_config()

    load_widgets_from_config()
    refresh_account()

    review_action = menu_action("Review pending deletions…", "warning", review)
    review_action.setVisible(False)
    menu_action("Sign in with Google again…", "globe", sign_in_again)
    menu_action("Switch Google account…", "switch", switch_account)
    menu_action("Sign out", "signout", sign_out)

    def show_window():
        refresh_all()
        window.show(); window.raise_(); window.activateWindow()
    menu_action("Control window", "cloud", show_window)
    tray.activated.connect(lambda reason: show_window() if reason == W.QSystemTrayIcon.ActivationReason.Trigger else None)
    window.resize(680, 820)
    if not minimized:
        window.show()
    menu_action("Open log", "log", lambda: open_url(paths.log_file))
    menu_action("Open recovery trash", "box", lambda: open_url(paths.trash))
    menu_action("User guide", "book", open_guide)
    menu.addSeparator()

    def quit_tray():
        tray.hide(); app.quit()                       # syncing carries on in the background

    def quit_and_stop():
        ctl("shutdown"); tray.hide(); app.quit()
    menu_action("Quit tray (sync keeps running)", "cross", quit_tray)
    menu_action("Quit and stop syncing", "cross", quit_and_stop)
    tray.setContextMenu(menu)
    tray.show()

    def show_update(latest):
        update_info["latest"] = latest
        if not latest:
            update_button.setVisible(False); update_hint.setVisible(False)
            return
        update_button.setText(f"TuxSync {latest['version']} is available — Update…")
        update_hint.setText(updates.how_to_update())
        update_button.setVisible(True); update_hint.setVisible(True)
        if updates.should_notify(paths, latest["version"]):
            updates.mark_notified(paths, latest["version"])
            tray.showMessage("TuxSync", f"TuxSync {latest['version']} is available. {updates.how_to_update()}")

    def check_for_update():
        if not getattr(current(), "check_updates", True):
            return
        run_async(lambda: updates.check(paths), lambda latest, error: show_update(latest if error is None else None))

    update_timer = QtCore.QTimer(); update_timer.timeout.connect(check_for_update); update_timer.start(30 * 60 * 1000)
    timers.append(update_timer)
    QtCore.QTimer.singleShot(60 * 1000, check_for_update)          # first look a minute after start, not during it

    shown = {"kind": None, "icon": None, "who": None, "signed_in": None, "pause": None, "watching": None}

    def refresh():
        s = control.read_status(paths)
        alive = control.is_running(paths)
        if not alive and not busy["switching"]:
            if time.monotonic() >= respawn["at"]:      # bring the background sync back, at most every 30 s
                respawn["at"] = time.monotonic() + 30
                control.start_daemon(paths)
        view = summarize(s, alive)
        state = "daemon_down" if not alive else (s.get("state") or "starting")
        paused = bool(s.get("paused"))
        toggle.setText("Resume syncing" if paused else "Pause syncing")
        if shown["pause"] != paused:
            shown["pause"] = paused
            pause_button.setText("Resume" if paused else "Pause")
            pause_button.setIcon(theme.icon("play" if paused else "pause", _neutral(pause_button)))
        update_tray_icon(state)
        status_head.setText(view["head"]); status_sub.setText(view["sub"]); status_sub.setVisible(bool(view["sub"]))
        if (view["kind"], view["icon"]) != (shown["kind"], shown["icon"]):
            shown["kind"], shown["icon"] = view["kind"], view["icon"]
            status_badge.setPixmap(theme.badge(view["icon"], theme.KINDS[view["kind"]], 48))
            status_card.setProperty("kind", view["kind"])
            status_card.style().unpolish(status_card); status_card.style().polish(status_card)
        frac = view.get("fraction")
        if view.get("indeterminate"):
            status_bar.setRange(0, 0)                      # busy animation while it checks what changed
            status_bar.setStyleSheet(theme.progress_bar_qss(0)); status_card.setStyleSheet("")
            status_bar.setVisible(True)
        elif frac is not None:
            if shown.get("badge_step") != int(frac * 20):          # recolor the round icon in 5% steps
                shown["badge_step"] = int(frac * 20)
                status_badge.setPixmap(theme.badge("sync", theme.progress_color(frac), 48))
            status_bar.setRange(0, 1000); status_bar.setValue(int(frac * 1000))
            status_bar.setStyleSheet(theme.progress_bar_qss(frac))
            status_card.setStyleSheet(theme.progress_card_qss(frac))     # blue at the start, green when nearly done
            status_bar.setVisible(True)
        elif status_bar.isVisible():
            status_bar.setVisible(False); status_card.setStyleSheet("")
            shown["kind"] = shown["icon"] = shown["badge_step"] = None      # redraw the normal badge below
        sync_button.setEnabled(alive and state not in ("signed_out", "syncing"))
        pause_button.setVisible(state != "signed_out")
        backup_status.setText("\n".join(f"{p}: {v}" for p, v in (s.get("locations") or {}).items()))
        watching = bool(s.get("watching", True))
        if shown["watching"] != watching:
            shown["watching"] = watching
            interval_state["watching"] = watching
            describe_interval()
        key = (account.read(paths) or {}).get("id"), paths.token.exists(), bool(s.get("auth_failed"))
        if shown["who"] != key:
            shown["who"] = key
            refresh_account()
        waiting = len(undecided_held(paths))
        review_action.setVisible(waiting > 0)
        held_button.setVisible(waiting > 0)
        if waiting:
            review_action.setText(f"Review pending deletions ({waiting})…")
            held_button.setText(f"Review pending deletions ({waiting})…")
            if waiting > notified["held"]:
                tray.showMessage("TuxSync", f"{waiting} deletion(s) are waiting for your approval.")
        notified["held"] = waiting
        if alive and s.get("auth_failed") and not notified["signin"]:
            notified["signin"] = True
            tray.showMessage("TuxSync", "Please sign in to Google again to keep syncing.")
        status_action.setText(view["line"]); tray.setToolTip("TuxSync — " + view["line"])
    timer = QtCore.QTimer(); timer.timeout.connect(refresh); timer.start(1000)
    refresh()
    return app.exec()
