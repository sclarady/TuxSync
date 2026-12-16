# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Start TuxSync when the user logs in (freedesktop.org autostart, which KDE Plasma, GNOME, Xfce and others follow)."""
import os
import shutil
import sys
from pathlib import Path

FILE_NAME = "tuxsync.desktop"
_SPECIAL = set(' \t\n"\'\\<>~|&;$*?#()`')


def autostart_file():
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "autostart" / FILE_NAME


def _quote(arg):
    """Quote one argument for a Desktop Entry Exec line (spec: quote, backslash-escape \" ` $ \\, then double backslashes)."""
    arg = arg.replace("%", "%%")
    if arg and not (set(arg) & _SPECIAL):
        return arg
    escaped = "".join("\\" + c if c in '"`$\\' else c for c in arg)
    return '"' + escaped.replace("\\", "\\\\") + '"'


def command():
    """argv that launches the tray minimized, from the same installation that is running now."""
    sibling = Path(sys.executable).parent / "tuxsync"            # venv install or /usr/bin
    if sibling.exists():
        return [str(sibling), "tray", "--minimized"]
    found = shutil.which("tuxsync")
    if found:
        return [found, "tray", "--minimized"]
    return [sys.executable, "-m", "cleardrive.cli", "tray", "--minimized"]


def render(argv=None):
    exec_line = " ".join(_quote(a) for a in (argv or command()))
    return ("[Desktop Entry]\n"
            "Type=Application\n"
            "Name=TuxSync\n"
            "Comment=Sync client for Google Drive on Linux\n"
            f"Exec={exec_line}\n"
            "Icon=tuxsync\n"
            "Terminal=false\n"
            "Categories=Network;FileTransfer;\n"
            "X-GNOME-Autostart-enabled=true\n"
            "X-KDE-autostart-after=panel\n")


def is_enabled():
    return autostart_file().exists()


def enable(argv=None):
    path = autostart_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(render(argv))
    os.replace(tmp, path)
    return path


def disable():
    try:
        autostart_file().unlink()
    except FileNotFoundError:
        pass
