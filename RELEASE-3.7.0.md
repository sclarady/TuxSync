# TuxSync 3.7.7 preview (3.7.0 plus seven fixes)
Choose how often it checks, a nicer control window, and sign out / switch Google account.

## Sync interval
* Control window: Sync -> "Check Google Drive for changes every" takes 1 to 60 minutes (slider or box, any whole minute). Saves by itself, applies immediately, no restart. The status card shows "next check in N min".
* Local changes are still noticed within seconds (file watching); the window says so, or warns if watchdog is missing.
* Failures retry on their own gentle schedule (2, 4, 8 minutes, then 15), not after a whole long interval. Behaviour at 1 minute is unchanged.
* CLI: `tuxsync setup --interval-minutes N`. The settings file still accepts seconds.

## Sign out and switch account
* Control window and tray menu: Sign out (files untouched; optional revoke tick-box), Switch Google account..., Sign in again.
* The signed-in account (name and email) is shown and recorded (account.json). A folder is never synced with a different account: the status card shows "Different Google account" and nothing is touched.
* Switching to a different account: separate folder required (not the old folder or one inside/around it, not an existing TuxSync folder), the old account's history is parked in accounts/<id>/ and restored if you switch back, the new account starts in download-only mode, Additional backup locations are paused. Cancelling at any step changes nothing (the new sign-in is held in a pending file until accepted).
* The background sync is stopped safely first (new quiesce / release / sign_out control commands; pings stay responsive meanwhile).
* Sign-in now always shows Google's account chooser.
* After a deliberate sign-out the background sync starts quietly instead of nagging; the systemd service still exits with status 78 when signed out.
* CLI: `tuxsync account`, `tuxsync signout [--revoke]`, `tuxsync switch-account --folder PATH`.

## Look
* New control window: header with logo, a coloured status card (green up to date, blue syncing, amber needs review, red problem, grey paused or signed out) with Sync now / Pause, section cards (Google account, Sync, Additional backup locations, Startup and appearance), icons on every button and tray menu entry, coloured Delete / Keep buttons in the pending-deletions window, and a logo on the welcome window.
* Icons are drawn in code (no icon theme or extra package needed); colours are translucent tints that follow light and dark themes. Only the control window is styled; dialogs keep the native look.
* Window title no longer says "Test Preview"; the version is in the header.

## Tests
120 pass (31 new: interval and retry timing, live reload, account guard, quiesce while a pass runs, sign-out, switch and switch-back with the real engine on fake drives, a switch through a live background process, folder refusals, token/identity handling, status wording, icon and stylesheet checks, and the real window driven offscreen: interval slider, sign-out, same-account and different-account switch).
Plain `tuxsync` (no command) now opens the tray instead of printing a usage error.

## Not tested
* Real Google: the account chooser, identity lookup (about.get) and revoke were only exercised against stand-ins.
* The real KDE tray and its themes (looks were checked offscreen in light and dark palettes).
* Existing 3.6.x installs: the first sync records the signed-in account; if you had already signed in as a different account than the one your history belongs to, the older Drive-root check still stops the sync (see 'reset').
A missing PySide6 now prints how to install it instead of a traceback.
The package no longer *recommends* an apt package that Ubuntu and Linux Mint do not have (PySide6 is now only suggested); the message and README say to use pip there.
First run: after Google sign-in finished in the browser, the welcome window stayed open (a variable used by the sign-in code was created too late). Fixed, with a test that drives the real first-run window.
The package now recommends libxcb-cursor0, which Qt needs on Ubuntu and Mint.
The saved sign-in file is now replaced atomically and only when it changed, and a damaged or empty one asks you to sign in again instead of looping "Offline - will retry: JSONDecodeError".
Saving the Google sign-in no longer needs Credentials.to_json (missing in older google-auth: "'Credentials' object has no attribute 'to_json'"); it is written from the credential's fields instead.
Empty (zero-byte) files in Drive now download as empty files instead of failing with "HttpError 416 Request range not satisfiable".
