# TuxSync 3.10 — Google Drive for Linux

Syncs a normal folder (default `~/Google Drive`) with your Google Drive, in the background, with a tray icon.
This is a ground-up rewrite of ClearDrive 2.x. **Live testing against real Google Drive is still required — see "Status".**

## What it does
* **Two-way sync** of My Drive (or one Drive folder): uploads, downloads, renames and moves (renames are *moved*, not re-uploaded), folders, empty files, Unicode names.
* **Fast**: uses Google's change feed, so idle checks are one tiny request; local changes are picked up within seconds (inotify via `watchdog`).
* **Three modes** (`--mode`): `two-way`, `backup` (local → Drive only; never deletes from Drive, ignores Drive-side changes), `download` (Drive → local mirror).
* **Safe by design**: nothing is permanently deleted. Local deletes go to the *Drive trash*; Drive deletes go to `~/.local/share/cleardrive/trash/` (kept until you remove them; set `trash_days` to have old ones cleared automatically). Conflicts keep **both** versions ("name (conflicted copy …)"). Downloads are MD5-verified and atomic. Deletions are never applied blindly: if deletion propagation is off, or more than 5 deletions (or 25 % of tracked items, minimum 1) are planned at once, they are **held** and listed under *Review pending deletions…* in the tray (or `tuxsync pending`). You choose per file: **Delete** (goes to Drive's trash / TuxSync's recovery folder) or **Keep** (the file is left alone or brought back). A marker file stops "unmounted disk = delete everything".
* Google Docs/Sheets/Slides and shortcuts appear as small `.gdoc` / `.gsheet` / `.gslides` / `.glink` files (like the Windows client) containing the link; they are never uploaded or deleted.
* Not supported: Shared drives, "Shared with me" items not added to My Drive, editing native Google docs offline.

## Installing
**As a package (recommended on Debian, Ubuntu, Kubuntu, Mint, KDE neon).** The `.deb` uses your distribution's Python libraries (no pip, no virtual environment) and adds TuxSync to the application menu with its icon:
```bash
sudo apt install ./tuxsync_3.10.11_all.deb        # apt installs everything, including python3-pyqt6 (the window's Qt library)
tuxsync tray                                    # or open TuxSync from the application menu
```
The welcome window offers **Start TuxSync when I log in** (on by default). It can be changed later in the control window or with `tuxsync autostart on|off|status`. At login TuxSync starts minimized in the tray. A systemd user unit (`tuxsync.service`) is also installed but not enabled; you only need it for headless use. Remove with `sudo apt remove tuxsync`; your settings, sign-in and recovery folder are kept.

**Building the package** (developer, once per release; needs `dpkg-deb`, no root): put the OAuth client file in `cleardrive/client_secret.json`, then `bash packaging/build-deb.sh` creates `dist/tuxsync_<version>_all.deb`. Without a client file the build refuses; `--allow-no-client` makes a test package whose users must run `tuxsync setup --client-secret FILE`. The package ships no licence yet (`usr/share/doc/tuxsync/copyright` says so); choose one before distributing it.

**Per-user install (any distribution):** `bash install.sh` (details below) also installs the menu entry and icon, and `uninstall.sh` removes them.

## How it runs
Syncing happens in a **background process** (`tuxsync daemon`); the tray is only a front-end. Launching the tray starts the background process if it is not already running, and restarts it within about 30 seconds if it ever stops. Quitting the tray with **Quit tray (sync keeps running)** leaves syncing on; **Quit and stop syncing** stops both. Settings saved in the tray (or edited in `~/.config/cleardrive/config.json`) apply to the next sync, with no restart; a broken settings file is ignored and the previous settings stay in force. You can also run the background process under systemd (`systemctl --user enable --now cleardrive`) and use the tray alongside it. Headless control: `tuxsync control sync|pause|resume|reload|stop|ping`. Before upgrading with `install.sh`, choose **Quit and stop syncing** (or `tuxsync control stop`).

## Signing in (for users)
Install, launch TuxSync, choose your folder and click **Sign in with Google**. Your browser opens Google's own sign-in page (username, password, 2-step verification as usual) and you click Allow. TuxSync never sees your password; it only receives a revocable token, stored in `~/.config/cleardrive/token.json` (mode 600). If the sign-in ever expires or is revoked, the tray shows a notice and a **Sign in with Google again** button; syncing resumes right after.

```bash
bash install.sh                      # needs python3-venv; add --no-gui to skip the tray
tuxsync tray                         # first run shows the welcome window
# headless alternative:  tuxsync auth --no-browser ; systemctl --user enable --now cleardrive
```
First sync with files on both sides: identical files are matched, differing files keep both versions. Nothing is ever deleted on a first sync.

## How often it checks (sync interval)
In the control window, **Sync → Check Google Drive for changes every** takes any whole number of minutes from **1 to 60** (slider or box). It saves by itself and applies at once, with no restart; the status card shows when the next check is due. This is how often TuxSync asks Google whether anything changed on Drive. **Changes you make on this computer are noticed within seconds** whatever the interval (this needs file watching, `python3-watchdog`; without it they wait for the next check, and the window says so). If a check fails, for example offline, it retries after 2, 4, 8 minutes and then every 15, rather than waiting a whole long interval. From a terminal: `tuxsync setup --interval-minutes 5`. The settings file also accepts `interval` in seconds (10 to 86400) for unusual cases.

## Sync progress
While a sync runs, the status card shows a progress bar, "N of M done" and the file being transferred. The card and bar fade from blue to green as the sync fills, then settle on the plain green "Up to date" card. While TuxSync is still working out what changed, the bar shows a moving "busy" animation. Nothing is counted for housekeeping steps, and a pass with nothing to do shows no bar at all.

## Signing out and switching Google accounts
In the control window (and the tray menu), **Google account** shows who is signed in.
* **Sign out** stops syncing and removes the sign-in from this computer. Your files, here and in Drive, are not touched. An optional tick-box also revokes TuxSync's access in your Google account; that signs TuxSync out on your other computers as well, which is why it is off by default. After signing out, TuxSync starts quietly (no pop-ups) until you click **Sign in with Google**.
* **Switch Google account…** opens Google's account chooser. Nothing changes until the new sign-in has worked, so cancelling is always safe. For a *different* account TuxSync asks for a **separate folder** (it refuses the current folder or one inside or around it), parks the old account's sync history, starts the new account in the safe **download-only** mode, and **pauses your Additional backup locations**, so your local folders never start uploading into another account unless you resume them. Choosing the same account again changes nothing.
* **Switching back** restores the earlier account's folder, mode and history where it left off. The history is kept in `~/.local/state/cleardrive/accounts/<id>/`.
* TuxSync records which account a folder belongs to (`account.json`) and refuses to sync it with a different one ("Different Google account" in the status card) instead of mixing files. Upgrading from 3.6.x records the account you are signed in as at the first sync.
* From a terminal: `tuxsync account` · `tuxsync signout [--revoke]` · `tuxsync switch-account --folder PATH`.

## Building a release (for the developer, once)
TuxSync ships with its own Google OAuth client so users never touch Google Cloud:
1. https://console.cloud.google.com → create a project → enable the **Google Drive API**.
2. **OAuth consent screen**: External; fill in app name, support email, privacy-policy and home-page links. Publish the app (status "In production") or tokens expire after 7 days.
3. **Credentials → OAuth client ID → Desktop app**. Download the JSON and save it as `cleardrive/client_secret.json` (see `client_secret.example.json`) **before** running `install.sh` or building a package. For a desktop app this "secret" is not confidential.
4. Until the app passes Google's verification (the full `drive` scope is a *restricted* scope), users see an "unverified app" warning and the number of accounts is limited. Verification is needed before a public release; personal use and testing are exempt.

Power users can override the bundled client with `tuxsync setup --client-secret FILE`. The Drive API quota is per Cloud project, so it is shared by everyone using the bundled client.

## Updates (for the developer)

Installed copies get new versions through TuxSync's own signed apt source, https://tuxsync.com/apt, which the .deb
adds to the system (postinst; postrm removes it). The public key is `packaging/tuxsync-archive-keyring.gpg`; the
private key exists only on the developer's computer.

- Once ever: `bash tools/updates/setup-signing-key.sh` creates the key and backs up the private half.
- Each release: put `publish-update.sh`, the new `tuxsync_<version>_all.deb` and `TuxSync-website.zip` in one folder
  and run `bash publish-update.sh`. Upload everything in the `TuxSync-website` folder it makes (with `apt/`).
- `website/latest.json` names the newest version; the app reads it once a day for its "new version" notice.

## User guide and About
A full illustrated user guide (searchable PDF) is installed with TuxSync. Open it from the **About TuxSync** card in the window (**Open user guide**), the tray menu (**User guide**), a right-click on TuxSync in the application menu, or `tuxsync guide` (`--print-path` shows where it is). `tuxsync about` prints the version, developer and notice. TuxSync is developed by **Shawn M. Clarady**. It is an independent project, not affiliated with Google.

To rebuild the guide after changing the app: `python3 tools/build_guide.py` (needs `reportlab`; screenshots come from `tools/make_guide_shots.py`).

## File manager integration
Right-click a file or folder in your TuxSync folder to **Open in Google Drive** or **Copy Google Drive link** (Dolphin: *TuxSync* submenu; Nemo: main menu; Nautilus: *Scripts*). Double-clicking a `.gdoc`, `.gsheet` or `.gslides` link file opens the document in your browser. The sync folder shows the TuxSync icon (`folder_icon` setting). The package installs the Dolphin and Nemo entries; run `tuxsync filemanager install` for Nautilus or an `install.sh` install. Not included: sync-status badges on files.

## Commands
`setup` (folder, mode, `--interval-minutes`, optional own OAuth client) · `auth` (headless sign-in) · `account` · `signout` · `switch-account` · `pending` · `approve PATH…|--all` · `keep PATH…|--all` · `sync [--dry-run] [--approve-deletes]` · `daemon` · `tray` · `status` · `open` · `link` · `filemanager` · `guide` · `about` · `reset --yes` (forget history, touches no files).
Config: `~/.config/cleardrive/config.json` (`ignore` = extra filename globs, `interval` seconds, `backup_interval` seconds between runs of additional backup locations (default 900), `remote_root` = Drive folder ID to sync only one folder). Log: `~/.local/state/cleardrive/cleardrive.log`.

## Support

If this app helped you, you can [buy me a coffee on Ko-fi](https://ko-fi.com/sclarady).

## Licence

TuxSync is free software, released under the GNU General Public License, version 3 (see `LICENSE`). Copyright (C) 2026 Shawn M. Clarady. Contact: tuxsync@outlook.com.
You may use, study, change and share it; if you share a changed version, it must stay under the same licence and its source must be available.
It comes with no warranty. Google Drive is a trademark of Google LLC; TuxSync is an independent project and is not affiliated with Google.

## Tests
`python3 -m unittest discover -s tests` runs ~120 scenario tests plus a 150-seed randomised two-sided-edit test against an in-memory fake Drive (no network or Google libraries needed).

## Status
Tested offline: the sync engine, conflict/move/delete logic, background loop and CLI. **Not tested here:** the real Google API layer (`drive.py`), OAuth, and the Qt tray (the build sandbox had no network or GUI). Expect to fix small things on first contact. Start with a test folder (`--remote-root FOLDER_ID`) before pointing it at your whole Drive.

## 3.1 Unified Preview — safety-first test build
Use a disposable Google account and a new empty local folder. Quit older ClearDrive versions and stop any existing cleardrive service before installing. This build uses the rewrite's separate configuration; it does not migrate old databases. Default mode is download, deletion propagation disabled, recovery retention unlimited. Explicitly select two-way only after inspecting the initial download. Batch deletion approval is disabled in CLI and tray pending file-specific approval. Remote metadata is checked before updates, moves and trash, but this is not an atomic conditional write. Preview uses an in-memory database copy; authentication and logs can still change. GUI adds a control window; folder picker, migration, verified activation, document associations, graphical recovery selection and Debian packaging remain pending. Do not use with irreplaceable data.
