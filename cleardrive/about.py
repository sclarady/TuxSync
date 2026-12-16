# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""About TuxSync: who made it, the legal notice, and where the user guide lives."""
from pathlib import Path

from . import __version__

APP_NAME = "TuxSync"
TAGLINE = "Sync client for Google Drive on Linux"
DEVELOPER = "Shawn M. Clarady"
COPYRIGHT = "Copyright \u00a9 2026 Shawn M. Clarady"
NOTICE = ("TuxSync is an independent project. It is not affiliated with, endorsed by or sponsored by Google. "
          "Google Drive is a trademark of Google LLC.")
CONTACT_EMAIL = "tuxsync@outlook.com"
WEBSITE_URL = "https://tuxsync.com"
PRIVACY_URL = "https://tuxsync.com/privacy.html"
LICENSE_NAME = "GNU General Public License, version 3"
LICENSE_NOTICE = ("TuxSync is free software: you can use, study, change and share it under the terms of the GNU General "
                  "Public License, version 3. It comes with no warranty. The full licence is in /usr/share/common-licenses/GPL-3 "
                  "and at https://www.gnu.org/licenses/gpl-3.0.html")
GUIDE_NAME = "TuxSync-User-Guide.pdf"


def guide_candidates():
    """Places the user guide can be: inside the package (every install method), then the system documentation folder."""
    return [Path(__file__).resolve().parent / "docs" / GUIDE_NAME, Path("/usr/share/doc/tuxsync") / GUIDE_NAME]


def guide_path():
    """The user guide PDF, or None if this install does not have it."""
    for p in guide_candidates():
        if p.is_file():
            return p
    return None


def about_text():
    guide = guide_path()
    return "\n".join([
        f"{APP_NAME} {__version__} - {TAGLINE}",
        f"Developer: {DEVELOPER}",
        COPYRIGHT,
        f"Licence: {LICENSE_NAME}",
        f"Contact: {CONTACT_EMAIL}",
        f"Website: {WEBSITE_URL}",
        f"Privacy policy: {PRIVACY_URL}",
        "",
        NOTICE,
        "",
        f"User guide: {guide if guide else 'not found (reinstall TuxSync to restore it)'}",
    ])
