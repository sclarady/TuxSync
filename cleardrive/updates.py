# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""'A new version is available' notice.

Once a day TuxSync reads https://tuxsync.com/latest.json (a small public file with the newest version
number) and compares it with its own. Nothing about the user is sent: no account, no file names, no ID.
The notice can be turned off (Config.check_updates). Installing the update is left to the system's own
software updater when TuxSync's update source is set up (the .deb installs it), else to the website.
"""
import json
import logging
import re
import shutil
import subprocess
import time
import urllib.request
import webbrowser
from pathlib import Path

from . import __version__

log = logging.getLogger("cleardrive")

LATEST_URL = "https://tuxsync.com/latest.json"
DOWNLOAD_PAGE = "https://tuxsync.com/#download"
CHECK_EVERY = 24 * 3600            # seconds between real checks
RETRY_AFTER_FAILURE = 3600         # an offline check is tried again an hour later, not a day later
MAX_BYTES = 64 * 1024
APT_SOURCE = Path("/etc/apt/sources.list.d/tuxsync.sources")
UPDATERS = (["plasma-discover", "--mode", "update"], ["mintupdate"], ["update-manager"],
            ["gnome-software", "--mode", "updates"])


def version_tuple(text):
    """'3.10.10' -> (3, 10, 10). Anything without numbers -> ()."""
    return tuple(int(n) for n in re.findall(r"\d+", str(text or "")))


def is_newer(candidate, current=__version__):
    a, b = version_tuple(candidate), version_tuple(current)
    return bool(a) and a > b


def _cache_file(paths):
    return paths.state_dir / "update-check.json"


def load_cache(paths):
    try:
        data = json.loads(_cache_file(paths).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_cache(paths, data):
    try:
        paths.ensure()
        tmp = _cache_file(paths).with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        tmp.replace(_cache_file(paths))
    except OSError:
        log.debug("could not save the update-check cache", exc_info=True)


def clean(data):
    """Keep only what the notice uses, and only if it looks right. Returns a dict or None."""
    if not isinstance(data, dict):
        return None
    version = str(data.get("version") or "").strip()
    if not version_tuple(version) or len(version) > 32:
        return None
    url = str(data.get("url") or "").strip()
    if not url.startswith("https://"):
        url = DOWNLOAD_PAGE
    return {"version": version, "url": url}


def fetch(url=LATEST_URL, timeout=10):
    """Read latest.json from the website. Raises OSError or ValueError on any problem."""
    req = urllib.request.Request(url, headers={"User-Agent": f"TuxSync/{__version__}", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("latest.json is unexpectedly large")
    data = clean(json.loads(body.decode("utf-8")))
    if data is None:
        raise ValueError("latest.json does not name a version")
    return data


def check(paths, now=None, fetcher=fetch, force=False):
    """The newer release as {'version', 'url'}, or None. Contacts the website at most once a day."""
    now = time.time() if now is None else now
    cache = load_cache(paths)
    try:
        last = float(cache["checked_at"])
    except (KeyError, TypeError, ValueError):
        last = None
    due = force or last is None or now - last >= CHECK_EVERY or now < last     # now < last: the clock went back
    if due:
        try:
            cache["latest"] = fetcher()
            cache["checked_at"] = now
            log.info("Update check: newest version is %s (this is %s)", cache["latest"]["version"], __version__)
        except Exception as exc:                       # noqa: BLE001 - offline, site down, bad file: try later
            log.info("Update check failed (%s); will try again later", exc)
            cache["checked_at"] = now - CHECK_EVERY + RETRY_AFTER_FAILURE
        save_cache(paths, cache)
    latest = clean(cache.get("latest"))
    return latest if latest and is_newer(latest["version"]) else None


def should_notify(paths, version):
    """True once per new version: the tray pops a message only the first time it sees it."""
    return load_cache(paths).get("notified") != version


def mark_notified(paths, version):
    cache = load_cache(paths)
    cache["notified"] = version
    save_cache(paths, cache)


def apt_source_enabled(path=APT_SOURCE):
    """True if TuxSync's update source is installed and not switched off in the system's software settings."""
    try:
        text = Path(path).read_text()
    except OSError:
        return False
    return not re.search(r"(?im)^\s*Enabled:\s*no\s*$", text) and "tuxsync.com" in text


def updater_command(which=shutil.which):
    for cmd in UPDATERS:
        if which(cmd[0]):
            return cmd
    return None


def how_to_update(source=None, updater=None):
    """One sentence telling the user how to get the new version."""
    source = apt_source_enabled() if source is None else source
    updater = updater_command() if updater is None else updater
    if source and updater:
        return "Install it from your software updates, the same way you update the rest of your system."
    if source:
        return "Install it with your system's updates, or run: sudo apt update && sudo apt upgrade"
    return "Download it from tuxsync.com and open the file to install it."


def open_updater(latest, source=None, updater=None, popen=subprocess.Popen, browse=webbrowser.open):
    """Open the system's software updater, or the download page. Returns what it opened."""
    source = apt_source_enabled() if source is None else source
    updater = updater_command() if updater is None else updater
    if source and updater:
        try:
            popen(updater, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return updater[0]
        except OSError:
            log.info("could not start %s; opening the download page instead", updater[0])
    url = (latest or {}).get("url") or DOWNLOAD_PAGE
    browse(url)
    return url
