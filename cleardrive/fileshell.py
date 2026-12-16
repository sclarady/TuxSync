# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""File-manager integration: turn a local file or folder into its Google Drive page, open or copy that link,
open Google Docs link files, mark the sync folder with the TuxSync icon, and install the file-manager menu entries.

Everything here only *reads* TuxSync's sync history (read-only) and never changes a synced file.
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

from .drive import NATIVE_EXT

LINK_EXTS = tuple(sorted(set(NATIVE_EXT.values())))
MY_DRIVE_URL = "https://drive.google.com/drive/my-drive"
MAX_OPEN = 8
SHELL_DIR = Path(__file__).with_name("shell")
ICON_FILE = Path(__file__).with_name("tuxsync.png")


class NotSynced(Exception):
    """A path that has no Drive page (outside the sync folder, or not synced yet)."""


def to_path(arg):
    """Accepts a path or a file:// URL (what file managers pass for %U)."""
    s = str(arg)
    if s.startswith("file:"):
        u = urlparse(s)
        if u.netloc not in ("", "localhost"):
            raise NotSynced(f"Only files on this computer can be used: {s}")
        s = unquote(u.path)
    elif "://" in s:
        raise NotSynced(f"Only files on this computer can be used: {s}")
    return Path(s).expanduser()


def _url(kind, ident):
    if kind == "dir":
        return f"https://drive.google.com/drive/folders/{ident}"
    if kind == "file":
        return f"https://drive.google.com/file/d/{ident}/view"
    return f"https://drive.google.com/open?id={ident}"


def read_link_file(path):
    """The Google Docs/Sheets/... link files hold JSON with a url."""
    try:
        data = json.loads(Path(path).read_text())
        url = data.get("url")
        if isinstance(url, str) and url.startswith("https://"):
            return url
    except (OSError, ValueError, AttributeError):
        pass
    return None


def _relative(path, root):
    for a, b in ((Path(os.path.abspath(path)), Path(os.path.abspath(root))),
                 (Path(os.path.realpath(path)), Path(os.path.realpath(root)))):
        try:
            return a.relative_to(b)
        except ValueError:
            continue
    return None


def resolve(paths, cfg, arg):
    """Returns (display name, https URL) for a local path, or raises NotSynced with a plain-English reason."""
    p = to_path(arg)
    if p.suffix.lower() in LINK_EXTS and p.is_file():
        url = read_link_file(p)
        if url:
            return p.name, url
    rel = _relative(p, cfg.root)
    if rel is None:
        raise NotSynced(f"“{p.name or p}” is not inside your TuxSync folder ({cfg.root}).")
    if not paths.db.exists():
        raise NotSynced("TuxSync has not synced yet. Open TuxSync and wait for the first sync to finish.")
    try:
        db = sqlite3.connect(paths.db.as_uri() + "?mode=ro", uri=True)
    except sqlite3.Error as e:
        raise NotSynced(f"Could not read the sync history: {e}")
    try:
        if str(rel) == ".":
            row = db.execute("select v from meta where k='remote_root_id'").fetchone()
            if cfg.remote_root == "root" or not row:
                return "My Drive", MY_DRIVE_URL
            return "My Drive", _url("dir", row[0])
        r = db.execute("select id,kind from base where path=?", (rel.as_posix(),)).fetchone()
    except sqlite3.Error as e:
        raise NotSynced(f"Could not read the sync history: {e}")
    finally:
        db.close()
    if not r:
        raise NotSynced(f"“{p.name}” has not been synced to Google Drive yet. Click Sync now in TuxSync, then try again.")
    return p.name, _url(r[1], r[0])


# ---------------------------------------------------------------- opening, copying, telling the user
def open_url(url):
    for cmd in (["xdg-open", url], ["gio", "open", url], ["sensible-browser", url]):
        if shutil.which(cmd[0]):
            try:
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                return True
            except OSError:
                continue
    try:
        import webbrowser
        return bool(webbrowser.open(url))
    except Exception:
        return False


def notify(title, body):
    """Best-effort desktop notice, so a menu click that fails does not fail silently."""
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    try:
        if "KDE" in desktop and shutil.which("kdialog"):
            subprocess.run(["kdialog", "--title", title, "--passivepopup", body, "6"], timeout=10,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("notify-send"):
            subprocess.run(["notify-send", "-i", "tuxsync", title, body], timeout=10,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        pass


def _pipe_to(cmd, text):
    try:
        r = subprocess.run(cmd, input=text.encode(), timeout=10, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def serve_clipboard(text, seconds=600):
    """Holds the text on the clipboard from a small background process (desktops with no clipboard manager
    forget it as soon as the program that copied it exits). Stops when something else is copied."""
    from . import qt
    app = qt.QtWidgets.QApplication.instance() or qt.QtWidgets.QApplication(sys.argv[:1])
    cb = app.clipboard()
    cb.setText(text)

    def changed():
        if cb.text() != text:
            app.quit()
    cb.dataChanged.connect(changed)
    qt.QtCore.QTimer.singleShot(int(seconds * 1000), app.quit)
    app.exec()
    return True


def copy_text(text):
    """Puts text on the clipboard using whatever this desktop has. Returns True when it worked."""
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy") and _pipe_to(["wl-copy"], text):
        return True
    if os.environ.get("DISPLAY"):
        if shutil.which("xclip") and _pipe_to(["xclip", "-selection", "clipboard"], text):
            return True
        if shutil.which("xsel") and _pipe_to(["xsel", "--clipboard", "--input"], text):
            return True
    for tool in ("qdbus6", "qdbus", "qdbus-qt5"):
        if shutil.which(tool):
            try:
                r = subprocess.run([tool, "org.kde.klipper", "/klipper", "setClipboardContents", text],
                                   timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if r.returncode == 0:
                    return True
            except (OSError, subprocess.SubprocessError):
                pass
    from . import qt
    if qt.available():
        try:
            env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(Path(__file__).parent.parent), os.environ.get("PYTHONPATH", "")])))
            child = subprocess.Popen([sys.executable, "-c", "import sys; from cleardrive.fileshell import serve_clipboard; "
                                      "serve_clipboard(sys.stdin.read())"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True, env=env)
            child.stdin.write(text.encode()); child.stdin.close()
            return True
        except (OSError, ValueError):
            pass
    return False


# ---------------------------------------------------------------- the sync folder's icon
def _merge_directory_file(text, icon):
    """Sets Icon= inside [Desktop Entry] of a Dolphin .directory file and keeps every other line (Dolphin keeps
    its view settings there)."""
    lines = text.splitlines()
    out, in_entry, seen_entry, done = [], False, False, False
    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if in_entry and not done:
                out.append(f"Icon={icon}"); done = True
            in_entry = s == "[Desktop Entry]"
            seen_entry = seen_entry or in_entry
        elif in_entry and s.startswith("Icon="):
            if not done:
                out.append(f"Icon={icon}"); done = True
            continue
        out.append(line)
    if in_entry and not done:
        out.append(f"Icon={icon}"); done = True
    if not seen_entry:
        out = ["[Desktop Entry]", f"Icon={icon}", ""] + out if out else ["[Desktop Entry]", f"Icon={icon}"]
    return "\n".join(out) + "\n"


_decorated = set()


def decorate_folder(root, icon="tuxsync"):
    """Shows the TuxSync icon on the sync folder in Dolphin (.directory, which TuxSync never syncs) and in
    Nautilus/Nemo (a folder icon setting). Quiet, safe to repeat, and never touches synced files."""
    root = Path(root)
    if str(root) in _decorated or not root.is_dir() or root.is_symlink():
        return False
    _decorated.add(str(root))
    f = root / ".directory"
    try:
        old = f.read_text() if f.exists() else ""
        new = _merge_directory_file(old, icon)
        if new != old:
            tmp = root / ".directory.tuxsync-tmp"
            tmp.write_text(new); os.replace(tmp, f)
    except OSError:
        return False
    if shutil.which("gio") and ICON_FILE.exists():
        try:
            subprocess.run(["gio", "set", "-t", "string", str(root), "metadata::custom-icon", ICON_FILE.as_uri()],
                           timeout=10, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass
    return True


def undecorate_folder(root):
    f = Path(root) / ".directory"
    try:
        lines = [l for l in f.read_text().splitlines() if l.strip() != "Icon=tuxsync"]
        rest = [l for l in lines if l.strip() and l.strip() != "[Desktop Entry]"]
        if rest:
            f.write_text("\n".join(lines) + "\n")
        else:
            f.unlink()
    except OSError:
        pass


# ---------------------------------------------------------------- menu entries
def _items(home, exe):
    """(source file, destination, mode) for the per-user install of each file manager."""
    s = SHELL_DIR
    share = Path(home) / ".local/share"
    return {
        "dolphin": [(s / "tuxsync-servicemenu.desktop", share / "kio/servicemenus/tuxsync.desktop", 0o755)],
        "nemo": [(s / n, share / "nemo/actions" / n, 0o644) for n in
                 ("tuxsync-open.nemo_action", "tuxsync-copy-link.nemo_action", "tuxsync-sync-now.nemo_action")],
        "links": [(s / "tuxsync-links.xml", share / "mime/packages/tuxsync-links.xml", 0o644),
                  (s / "tuxsync-open-link.desktop", share / "applications/tuxsync-open-link.desktop", 0o644)],
    }


NAUTILUS_SCRIPTS = {
    "Open in Google Drive": "open",
    "Copy Google Drive link": "link --copy",
}
SYSTEM_MARKERS = {"dolphin": "/usr/share/kio/servicemenus/tuxsync.desktop",
                  "nemo": "/usr/share/nemo/actions/tuxsync-open.nemo_action",
                  "links": "/usr/share/applications/tuxsync-open-link.desktop"}


def install_user(home=None, exe="tuxsync", only=None, force=False):
    """Installs the menu entries for the current user. Entries the package already installed system-wide are skipped
    (unless force) so they do not appear twice. Returns the list of things done."""
    home = Path(home or Path.home())
    done = []
    for group, items in _items(home, exe).items():
        if only and group not in only:
            continue
        if not force and Path(SYSTEM_MARKERS[group]).exists():
            continue
        for src, dst, mode in items:
            if not src.exists():
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            text = src.read_text().replace("@TUXSYNC@", exe)
            dst.write_text(text); os.chmod(dst, mode)
            done.append(str(dst))
        if group == "links":
            for tool, arg in (("update-mime-database", str(home / ".local/share/mime")),
                              ("update-desktop-database", str(home / ".local/share/applications"))):
                if shutil.which(tool):
                    subprocess.run([tool, arg], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    if not only or "nautilus" in only:
        d = home / ".local/share/nautilus/scripts"
        if d.parent.parent.exists() or shutil.which("nautilus"):
            d.mkdir(parents=True, exist_ok=True)
            for name, args in NAUTILUS_SCRIPTS.items():
                f = d / name
                f.write_text(f"#!/bin/sh\n# Installed by TuxSync\nprintf '%s\\n' \"$NAUTILUS_SCRIPT_SELECTED_FILE_PATHS\" | "
                             f"{exe} {args} --stdin --notify\n")
                os.chmod(f, 0o755); done.append(str(f))
    return done


def remove_user(home=None):
    home = Path(home or Path.home())
    gone = []
    for group, items in _items(home, "tuxsync").items():
        for _src, dst, _m in items:
            if dst.exists():
                dst.unlink(); gone.append(str(dst))
    d = home / ".local/share/nautilus/scripts"
    for name in NAUTILUS_SCRIPTS:
        f = d / name
        if f.exists() and "Installed by TuxSync" in f.read_text():
            f.unlink(); gone.append(str(f))
    for tool, arg in (("update-mime-database", str(home / ".local/share/mime")),
                      ("update-desktop-database", str(home / ".local/share/applications"))):
        if shutil.which(tool) and Path(arg).exists():
            subprocess.run([tool, arg], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    return gone


def status(home=None):
    home = Path(home or Path.home())
    rows = []
    for group, items in _items(home, "tuxsync").items():
        system = Path(SYSTEM_MARKERS[group]).exists()
        user = all(dst.exists() for _s, dst, _m in items)
        rows.append((group, "installed with the package" if system else ("installed for you" if user else "not installed")))
    d = home / ".local/share/nautilus/scripts"
    rows.append(("nautilus", "installed for you" if all((d / n).exists() for n in NAUTILUS_SCRIPTS) else "not installed"))
    return rows
