# TuxSync 3.9.2

Goal: a new user installs with one command and signs in with Google, with no extra steps.

* **The window now works with PyQt6 as well as PySide6.** Ubuntu, Linux Mint and Debian all have `python3-pyqt6` in their own repositories, so the package now *depends* on `python3-pyqt6 | python3-pyside6.qtwidgets` and apt installs the window's Qt library itself. The pip step for PySide6 is no longer needed. If PySide6 is already installed (for example from pip), TuxSync still uses it first.
* The window looks the same under both libraries (compared screenshot for screenshot) and the whole test suite passes under each.
* If no Qt library is found, `tuxsync` now says to run `sudo apt install python3-pyqt6` (or the pip command) instead of a traceback.
* User guide and README updated: the separate toolkit step is gone.
* New file `cleardrive/qt.py` chooses the library; `TUXSYNC_QT=PyQt6` or `TUXSYNC_QT=PySide6` forces one.

Still needed before a package works for strangers with no setup: build it with your OAuth client file in `cleardrive/client_secret.json` (README, "Building a release").
