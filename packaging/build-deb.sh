#!/bin/bash
# Builds tuxsync_<version>_all.deb from this source tree. Needs dpkg-deb; no root required.
#   bash packaging/build-deb.sh                    release build: needs cleardrive/client_secret.json
#   bash packaging/build-deb.sh --allow-no-client  test build without a bundled Google client ID
# Output: dist/tuxsync_<version>_all.deb   (override with TUXSYNC_DEB_OUT; maintainer with TUXSYNC_MAINTAINER)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
ALLOW_NO_CLIENT=0; [ "${1:-}" = "--allow-no-client" ] && ALLOW_NO_CLIENT=1
OUT="${TUXSYNC_DEB_OUT:-$ROOT/dist}"
MAINTAINER="${TUXSYNC_MAINTAINER:-Shawn M. Clarady <tuxsync@outlook.com>}"

command -v dpkg-deb >/dev/null || { echo "dpkg-deb not found (sudo apt install dpkg-dev)"; exit 1; }
VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' "$ROOT/cleardrive/__init__.py")"
[ -n "$VERSION" ] || { echo "Cannot read the version from cleardrive/__init__.py"; exit 1; }

CLIENT="$ROOT/cleardrive/client_secret.json"
if [ -f "$CLIENT" ]; then
  python3 - "$CLIENT" <<'PY' || { echo "cleardrive/client_secret.json is not a usable Desktop-app OAuth client file (see client_secret.example.json)"; exit 1; }
import json, sys
d = json.load(open(sys.argv[1])).get("installed") or {}
assert d.get("client_id", "").endswith(".apps.googleusercontent.com") and not d["client_id"].startswith("REPLACE")
assert d.get("client_secret") and not d["client_secret"].startswith("REPLACE")
PY
elif [ $ALLOW_NO_CLIENT = 0 ]; then
  echo "cleardrive/client_secret.json is missing, so users could not sign in."
  echo "Create a Desktop-app OAuth client (README: \"Building a release\") and save it there,"
  echo "or build a test package with: bash packaging/build-deb.sh --allow-no-client"
  exit 1
else
  echo "WARNING: building WITHOUT a bundled Google client ID (users must run: tuxsync setup --client-secret FILE)"
fi

# The update source: the public key that signs https://tuxsync.com/apt (made by tools/updates/setup-signing-key.sh)
KEYRING="$HERE/tuxsync-archive-keyring.gpg"
if [ ! -f "$KEYRING" ] && [ $ALLOW_NO_CLIENT = 0 ]; then
  echo "packaging/tuxsync-archive-keyring.gpg is missing, so installed copies could not receive updates."
  echo "Create it with tools/updates/setup-signing-key.sh, or build a test package with --allow-no-client"
  exit 1
fi

STAGE="$(mktemp -d)"; trap 'rm -rf "$STAGE"' EXIT
PKG="$STAGE/tuxsync"
LIB="$PKG/usr/lib/python3/dist-packages/cleardrive"
install -d "$LIB" "$PKG/DEBIAN" "$PKG/usr/bin" "$PKG/usr/share/applications" \
           "$PKG/usr/lib/systemd/user" "$PKG/usr/share/doc/tuxsync"

for f in "$ROOT"/cleardrive/*.py "$ROOT"/cleardrive/*.png "$ROOT"/cleardrive/*.svg; do install -m 644 "$f" "$LIB/"; done
[ -f "$CLIENT" ] && install -m 644 "$CLIENT" "$LIB/"
GUIDE="$ROOT/cleardrive/docs/TuxSync-User-Guide.pdf"
[ -f "$GUIDE" ] || { echo "Missing $GUIDE. Build it first: python3 tools/build_guide.py"; exit 1; }
install -D -m 644 "$GUIDE" "$LIB/docs/TuxSync-User-Guide.pdf"
ln -s ../../../lib/python3/dist-packages/cleardrive/docs/TuxSync-User-Guide.pdf "$PKG/usr/share/doc/tuxsync/TuxSync-User-Guide.pdf"

printf '#!/usr/bin/python3\nimport sys\nfrom cleardrive.cli import main\nsys.exit(main())\n' > "$PKG/usr/bin/tuxsync"
chmod 755 "$PKG/usr/bin/tuxsync"
ln -s tuxsync "$PKG/usr/bin/cleardrive"

for n in 16 22 24 32 48 64 128 256 512; do
  install -D -m 644 "$HERE/icons/${n}x${n}/tuxsync.png" "$PKG/usr/share/icons/hicolor/${n}x${n}/apps/tuxsync.png"
done
install -m 644 "$HERE/tuxsync.desktop" "$PKG/usr/share/applications/tuxsync.desktop"
# File-manager integration: Dolphin service menu, Nemo actions, Google link file type and its opener
SHELLSRC="$ROOT/cleardrive/shell"
sys_shell() { sed 's|@TUXSYNC@|tuxsync|g' "$SHELLSRC/$1" > "$2"; chmod "${3:-644}" "$2"; }
install -d "$PKG/usr/share/kio/servicemenus" "$PKG/usr/share/nemo/actions" "$PKG/usr/share/mime/packages" "$LIB/shell"
sys_shell tuxsync-servicemenu.desktop "$PKG/usr/share/kio/servicemenus/tuxsync.desktop" 755
for f in tuxsync-open tuxsync-copy-link tuxsync-sync-now; do sys_shell "$f.nemo_action" "$PKG/usr/share/nemo/actions/$f.nemo_action"; done
sys_shell tuxsync-links.xml "$PKG/usr/share/mime/packages/tuxsync-links.xml"
sys_shell tuxsync-open-link.desktop "$PKG/usr/share/applications/tuxsync-open-link.desktop"
for f in "$SHELLSRC"/*; do install -m 644 "$f" "$LIB/shell/"; done   # templates for `tuxsync filemanager install`
install -m 644 "$HERE/tuxsync.service" "$PKG/usr/lib/systemd/user/tuxsync.service"
if [ -f "$KEYRING" ]; then          # updates arrive through the system's own software updater
  install -D -m 644 "$KEYRING" "$PKG/usr/share/keyrings/tuxsync-archive-keyring.gpg"
  install -D -m 644 "$HERE/tuxsync.sources" "$PKG/usr/share/tuxsync/tuxsync.sources"   # postinst puts it in place
fi
install -m 644 "$ROOT/README.md" "$PKG/usr/share/doc/tuxsync/README.md"
cat > "$PKG/usr/share/doc/tuxsync/copyright" <<'EOT'
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: TuxSync

Files: *
Copyright: 2026 Shawn M. Clarady
License: GPL-3
 This program is free software: you can redistribute it and/or modify it
 under the terms of the GNU General Public License as published by the Free
 Software Foundation, version 3.
 .
 This program is distributed in the hope that it will be useful, but WITHOUT
 ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or
 FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for
 more details.
 .
 On Debian and Ubuntu systems the full text of the licence is in
 /usr/share/common-licenses/GPL-3, and a copy is in this folder as LICENSE.
EOT
install -m 644 "$ROOT/LICENSE" "$PKG/usr/share/doc/tuxsync/LICENSE"
chmod 644 "$PKG/usr/share/doc/tuxsync/copyright"
{ printf 'tuxsync (%s) unstable; urgency=medium\n\n  * Release %s (see RELEASE-%s.md in the source tree).\n\n -- %s  %s\n' \
    "$VERSION" "$VERSION" "$VERSION" "$MAINTAINER" "$(date -R)"; } | gzip -9n > "$PKG/usr/share/doc/tuxsync/changelog.Debian.gz"
chmod 644 "$PKG/usr/share/doc/tuxsync/changelog.Debian.gz"

cat > "$PKG/DEBIAN/postinst" <<'EOT'
#!/bin/sh
set -e
if [ "$1" = "configure" ] && command -v py3compile >/dev/null 2>&1; then
    py3compile -p tuxsync || true
fi
# TuxSync's update source. Added once; an existing file is left alone, so a source switched off stays off.
SRC=/etc/apt/sources.list.d/tuxsync.sources
if [ "$1" = "configure" ] && [ -f /usr/share/tuxsync/tuxsync.sources ] && [ ! -e "$SRC" ]; then
    install -m 644 /usr/share/tuxsync/tuxsync.sources "$SRC" || true
fi
exit 0
EOT
cat > "$PKG/DEBIAN/postrm" <<'EOT'
#!/bin/sh
set -e
# Removing TuxSync removes its update source too (its key goes with the package), so apt keeps working.
if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
    rm -f /etc/apt/sources.list.d/tuxsync.sources
fi
exit 0
EOT
cat > "$PKG/DEBIAN/prerm" <<'EOT'
#!/bin/sh
set -e
if command -v py3clean >/dev/null 2>&1; then
    py3clean -p tuxsync || true
fi
exit 0
EOT
chmod 755 "$PKG/DEBIAN/postinst" "$PKG/DEBIAN/prerm" "$PKG/DEBIAN/postrm"


SIZE="$(du -sk --exclude=DEBIAN "$PKG" | cut -f1)"
cat > "$PKG/DEBIAN/control" <<EOT
Package: tuxsync
Version: $VERSION
Architecture: all
Maintainer: $MAINTAINER
Section: net
Priority: optional
Installed-Size: $SIZE
Depends: python3 (>= 3.10), python3-googleapi, python3-google-auth-oauthlib, python3-pyqt6 | python3-pyside6.qtwidgets
Recommends: python3-watchdog, libxcb-cursor0
Description: Sync client for Google Drive on Linux
 TuxSync keeps a folder on your computer in step with your Google Drive:
 two-way sync, a download-only mirror, or one-way backup. Deletions go to the
 Drive trash or a local recovery folder, conflicts keep both copies, and a
 system tray app shows progress and asks before large deletions.
 .
 You sign in with your own Google account in your web browser; TuxSync never
 sees your password.
EOT

find "$PKG" -type d -exec chmod 755 {} +
mkdir -p "$OUT"
dpkg-deb --root-owner-group --build "$PKG" "$OUT/tuxsync_${VERSION}_all.deb" >/dev/null
echo "Built $OUT/tuxsync_${VERSION}_all.deb"
echo "Install with: sudo apt install \"$OUT/tuxsync_${VERSION}_all.deb\"     (apt pulls in the dependencies)"
