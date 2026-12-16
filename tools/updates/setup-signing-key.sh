#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
#
# Creates the TuxSync update-signing key on THIS computer. Run it once, ever.
#
#   bash setup-signing-key.sh
#
# What it does:
#   1. Creates a GPG key named "TuxSync Archive Signing Key" in your own keyring (~/.gnupg).
#      GPG asks you to choose a passphrase. Pick one you will remember: it is asked for each release.
#   2. Writes the PUBLIC key, tuxsync-archive-keyring.gpg, next to this script. That one is safe to share:
#      it goes inside the .deb so users' computers can check that updates really come from you.
#   3. Writes a backup of the PRIVATE key to ~/TuxSync-Signing-Key-Backup/. Copy that folder to a USB stick
#      and keep it somewhere safe. Never upload it, attach it to a chat or put it in a synced folder.
#      If the private key is lost, users who installed TuxSync stop receiving updates.
#
# If the key already exists, nothing new is created: it only writes the public key file again.
set -euo pipefail

NAME="TuxSync Archive Signing Key <tuxsync@outlook.com>"
HERE="$(cd "$(dirname "$0")" && pwd)"
BACKUP="${TUXSYNC_KEY_BACKUP:-$HOME/TuxSync-Signing-Key-Backup}"

command -v gpg >/dev/null || { echo "gpg is not installed. Install it with: sudo apt install gnupg"; exit 1; }

fingerprint() { { gpg --batch --list-secret-keys --with-colons "=$NAME" 2>/dev/null || true; } | awk -F: '/^fpr:/ {print $10; exit}'; }

FPR="$(fingerprint)"
if [ -n "$FPR" ]; then
  echo "The TuxSync signing key already exists ($FPR). Not creating another one."
else
  echo "Creating the TuxSync signing key. GPG will now ask you to choose a passphrase."
  gpg --quick-generate-key "$NAME" rsa4096 sign never
  FPR="$(fingerprint)"
  [ -n "$FPR" ] || { echo "The key was not created."; exit 1; }
fi

gpg --batch --yes --export "$FPR" > "$HERE/tuxsync-archive-keyring.gpg"
echo "Public key written: $HERE/tuxsync-archive-keyring.gpg"

if [ ! -f "$BACKUP/tuxsync-signing-key-PRIVATE.asc" ]; then
  mkdir -p "$BACKUP"; chmod 700 "$BACKUP"
  echo "Writing the private-key backup. GPG may ask for the passphrase again."
  ( umask 077; gpg --armor --export-secret-keys "$FPR" > "$BACKUP/tuxsync-signing-key-PRIVATE.asc" )
  gpg --batch --yes --armor --export "$FPR" > "$BACKUP/tuxsync-signing-key-public.asc"
  printf 'TuxSync update-signing key\nFingerprint: %s\nCreated: %s\n\nKeep this folder on a USB stick. The PRIVATE file is protected by your passphrase,\nbut it must never be uploaded, shared, or put in a synced folder.\nTo restore it on a new computer: gpg --import tuxsync-signing-key-PRIVATE.asc\n' \
    "$FPR" "$(date -R)" > "$BACKUP/README.txt"
  echo "Private-key backup written: $BACKUP/"
fi

echo
echo "Done. Fingerprint: $FPR"
echo "Next: copy $BACKUP to a USB stick, then tell Claude the public key is ready."
