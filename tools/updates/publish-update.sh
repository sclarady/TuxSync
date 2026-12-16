#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
#
# Prepares a TuxSync release for upload: unpacks the website and adds the signed update source (apt/) to it.
# Run it on YOUR computer (the signing key never leaves it), in the release folder:
#
#   bash publish-update.sh
#
# It uses the tuxsync_*_all.deb and TuxSync-website.zip in the same folder as this script, and asks for the
# signing-key passphrase. Afterwards, upload everything inside the new TuxSync-website folder to the website's
# GitHub repository (the apt folder included). Users' computers then see the new version in their updates.
#
# Needs only what Kubuntu, Ubuntu, Mint and Debian already have: bash, python3, dpkg-deb, gpg, unzip.
set -euo pipefail

NAME="TuxSync Archive Signing Key <tuxsync@outlook.com>"
HERE="$(cd "$(dirname "$0")" && pwd)"
SUITE="stable"; COMPONENT="main"
SITE="${TUXSYNC_SITE_DIR:-$HERE/TuxSync-website}"

fail() { echo; echo "Stopped: $*"; exit 1; }
for tool in python3 dpkg-deb gpg gpgv unzip; do
  command -v "$tool" >/dev/null || fail "$tool is not installed."
done

shopt -s nullglob
debs=("$HERE"/tuxsync_*_all.deb)
[ ${#debs[@]} -eq 1 ] || fail "expected exactly one tuxsync_*_all.deb in $HERE (found ${#debs[@]})."
DEB="${debs[0]}"
ZIP="$HERE/TuxSync-website.zip"
[ -f "$ZIP" ] || fail "TuxSync-website.zip is not in $HERE."
VERSION="$(dpkg-deb -f "$DEB" Version)"
[ "$(dpkg-deb -f "$DEB" Package)" = "tuxsync" ] || fail "$DEB is not a TuxSync package."

FPR="$({ gpg --batch --list-secret-keys --with-colons "=$NAME" 2>/dev/null || true; } | awk -F: '/^fpr:/ {print $10; exit}')"
[ -n "$FPR" ] || fail "the TuxSync signing key is not on this computer. Run setup-signing-key.sh first, or restore the backup with: gpg --import tuxsync-signing-key-PRIVATE.asc"

# The package must carry the public half of THIS key, or installed copies would refuse the update.
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
dpkg-deb -x "$DEB" "$WORK/pkg"
KEYRING="$WORK/pkg/usr/share/keyrings/tuxsync-archive-keyring.gpg"
[ -f "$KEYRING" ] || fail "this .deb has no update-source key inside (it was built without one)."
gpg --batch --no-default-keyring --keyring "$WORK/k.gpg" --import "$KEYRING" 2>/dev/null
gpg --batch --no-default-keyring --keyring "$WORK/k.gpg" --list-keys --with-colons 2>/dev/null | grep -q "^fpr:.*:$FPR:$" \
  || fail "the key inside the .deb is not your signing key ($FPR)."

echo "Preparing TuxSync $VERSION for upload…"
rm -rf "$SITE"; mkdir -p "$SITE"
unzip -q "$ZIP" -d "$SITE"
APT="$SITE/apt"
POOL="pool/$COMPONENT/t/tuxsync"
mkdir -p "$APT/$POOL" "$APT/dists/$SUITE/$COMPONENT/binary-all"
cp "$DEB" "$APT/$POOL/"

python3 - "$APT" "$POOL/$(basename "$DEB")" "$SUITE" "$COMPONENT" <<'PY'
import gzip, hashlib, os, subprocess, sys
from email.utils import formatdate
apt, rel_deb, suite, component = sys.argv[1:5]
deb = os.path.join(apt, rel_deb)
control = subprocess.run(["dpkg-deb", "-f", deb], check=True, capture_output=True, text=True).stdout.rstrip("\n")
data = open(deb, "rb").read()
entry = (control + f"\nFilename: {rel_deb}\nSize: {len(data)}\nMD5sum: {hashlib.md5(data).hexdigest()}\n"
         f"SHA1: {hashlib.sha1(data).hexdigest()}\nSHA256: {hashlib.sha256(data).hexdigest()}\n")
bdir = os.path.join(apt, "dists", suite, component, "binary-all")
open(os.path.join(bdir, "Packages"), "w").write(entry)
with open(os.path.join(bdir, "Packages.gz"), "wb") as raw:
    with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
        gz.write(entry.encode())
dist = os.path.join(apt, "dists", suite)
files = []
for name in ("Packages", "Packages.gz"):
    rel = f"{component}/binary-all/{name}"
    blob = open(os.path.join(dist, rel), "rb").read()
    files.append((rel, len(blob), hashlib.md5(blob).hexdigest(), hashlib.sha256(blob).hexdigest()))
lines = ["Origin: TuxSync", "Label: TuxSync", f"Suite: {suite}", f"Codename: {suite}",
         f"Date: {formatdate(usegmt=True)}", "Architectures: all", f"Components: {component}",
         "Acquire-By-Hash: no", "Description: TuxSync updates (https://tuxsync.com)", "MD5Sum:"]
lines += [f" {m} {n:>10} {r}" for r, n, m, s in files] + ["SHA256:"]
lines += [f" {s} {n:>10} {r}" for r, n, m, s in files]
open(os.path.join(dist, "Release"), "w").write("\n".join(lines) + "\n")
PY

DIST="$APT/dists/$SUITE"
echo "Signing the update list. GPG asks for your signing-key passphrase."
gpg --batch --yes --local-user "$FPR" --digest-algo SHA512 --clearsign -o "$DIST/InRelease" "$DIST/Release" \
  || gpg --yes --local-user "$FPR" --digest-algo SHA512 --clearsign -o "$DIST/InRelease" "$DIST/Release"
gpg --batch --yes --local-user "$FPR" --digest-algo SHA512 -abs -o "$DIST/Release.gpg" "$DIST/Release"

# Check the result exactly as users' computers will: against the key inside the .deb.
gpgv --keyring "$KEYRING" "$DIST/InRelease" >/dev/null 2>&1 || fail "the signature check failed; nothing to upload."
gpgv --keyring "$KEYRING" "$DIST/Release.gpg" "$DIST/Release" >/dev/null 2>&1 || fail "the signature check failed; nothing to upload."

echo
echo "Ready: $SITE"
echo "Upload everything inside that folder, including the apt folder, to the website's GitHub repository."
echo "Computers with TuxSync installed will offer version $VERSION in their next software update check."
