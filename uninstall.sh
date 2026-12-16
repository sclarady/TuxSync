#!/bin/bash
# Removes the program. Your synced files and your Google Drive are NOT touched.
systemctl --user disable --now cleardrive 2>/dev/null || true
"$HOME/.local/share/cleardrive/venv/bin/tuxsync" filemanager remove >/dev/null 2>&1 || true   # file-manager menu entries
rm -rf "$HOME/.local/share/cleardrive/venv" "$HOME/.local/bin/cleardrive" \
  "$HOME/.config/systemd/user/cleardrive.service" "$HOME/.local/share/applications/cleardrive.desktop" \
  "$HOME/.local/share/applications/tuxsync.desktop" "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/tuxsync.desktop"
for n in 48 64 128 256; do rm -f "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/${n}x${n}/apps/tuxsync.png"; done
echo "Removed. Settings/sign-in remain in ~/.config/cleardrive; recovery trash in ~/.local/share/cleardrive/trash."
