#!/bin/bash
# ClearDrive installer: per-user, no root needed except (optionally) for python3-venv.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
D="$HOME/.local/share/cleardrive"
GUI=1; [ "${1:-}" = "--no-gui" ] && GUI=0

if ! python3 -c 'import venv, ensurepip' 2>/dev/null; then
  echo "python3-venv is required: sudo apt install python3-venv   (Debian/Ubuntu/Mint/KDE neon)"
  echo "                          sudo dnf install python3         (Fedora)"
  exit 1
fi
# Hold the same locks as the daemon and engine during installation.
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/cleardrive"
mkdir -p "$STATE"
exec 8>"$STATE/daemon.lock"
exec 9>"$STATE/sync.lock"
flock -n 8 && flock -n 9 || { echo "TuxSync is syncing in the background. In the tray choose \"Quit and stop syncing\" (or run: systemctl --user stop cleardrive), then try again."; exit 1; }
mkdir -p "$D" "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.config/systemd/user"
python3 -m venv "$D/venv"
"$D/venv/bin/pip" install --quiet --upgrade pip
if [ $GUI = 1 ]; then "$D/venv/bin/pip" install --quiet "$HERE[gui]"; else "$D/venv/bin/pip" install --quiet "$HERE"; fi
ln -sf "$D/venv/bin/cleardrive" "$HOME/.local/bin/cleardrive"
ln -sf "$D/venv/bin/tuxsync" "$HOME/.local/bin/tuxsync"
ICONS="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor"
for n in 48 64 128 256; do
  mkdir -p "$ICONS/${n}x${n}/apps"
  cp "$HERE/packaging/icons/${n}x${n}/tuxsync.png" "$ICONS/${n}x${n}/apps/tuxsync.png"
done
gtk-update-icon-cache -q -t "$ICONS" 2>/dev/null || true
cp "$HERE/packaging/cleardrive.service" "$HOME/.config/systemd/user/cleardrive.service"
rm -f "$HOME/.local/share/applications/cleardrive.desktop"
sed -e "s|^Exec=tuxsync tray\$|Exec=$D/venv/bin/tuxsync tray|" -e "s|^Exec=tuxsync guide\$|Exec=$D/venv/bin/tuxsync guide|" "$HERE/packaging/tuxsync.desktop" > "$HOME/.local/share/applications/tuxsync.desktop"
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
"$D/venv/bin/tuxsync" filemanager install >/dev/null 2>&1 || true   # right-click menus in Dolphin, Nemo and Nautilus
echo
systemctl --user daemon-reload || true
echo "Installed. Existing users: launch tuxsync tray; do not repeat setup. New users: next steps (see README.md for the one-time Google setup):"
echo "  cleardrive setup --client-secret ~/Downloads/client_secret_XXXX.json --folder ~/\"Google Drive\""
echo "  cleardrive auth"
echo "  cleardrive sync --dry-run      # preview"
echo "  cleardrive tray                # or find TuxSync in your application menu; the welcome window offers to start it at login"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "NOTE: add ~/.local/bin to your PATH.";; esac
