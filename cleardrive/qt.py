# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Finds the Qt library for the window: PySide6 if installed, otherwise PyQt6.

Ubuntu, Linux Mint and Debian all ship PyQt6 in their own repositories (python3-pyqt6), so
apt can install the window by itself. PySide6 is used first when present (pip or newer Debian).
Set TUXSYNC_QT=PySide6 or TUXSYNC_QT=PyQt6 to force one (used by the tests).
"""
import importlib
import os

NAMES = ("PySide6", "PyQt6")


def _load():
    forced = os.environ.get("TUXSYNC_QT")
    for name in ((forced,) if forced else NAMES):
        try:
            return (name, *(importlib.import_module(f"{name}.{part}") for part in ("QtCore", "QtGui", "QtWidgets")))
        except ImportError:
            continue
    raise ImportError("no Qt library found (need PyQt6 or PySide6)")


def available():
    """True if a usable Qt library can be imported."""
    try:
        _load()
        return True
    except ImportError:
        return False


NAME, QtCore, QtGui, QtWidgets = _load()
