# TuxSync 3.9.0

## New
* **User guide**: a 27-page searchable, bookmarked PDF covering every feature (install, sign-in, modes, interval, progress, safe deletion, conflicts, backup locations, accounts, autostart, commands, settings, troubleshooting, privacy).
* **About TuxSync** card in the window: version, developer (Shawn M. Clarady), copyright, notice, and an **Open user guide** button.
* Tray menu **User guide**, a **User guide** action on the application-menu entry, `tuxsync guide [--print-path]` and `tuxsync about`.
* The `.deb` installs the guide inside the package and links it at `/usr/share/doc/tuxsync/TuxSync-User-Guide.pdf`.

## Notes
* No licence is chosen yet; the package copyright file is still a placeholder. Choose one before sharing.
* The package is still built without a bundled Google client ID unless `cleardrive/client_secret.json` is present when building.
* README title and recovery-folder wording corrected.

## Tests
About module, guide PDF (searchable text, metadata, bookmarks, no empty pages), `about`/`guide` commands, the real About card and button (offscreen), and the `.deb` contents and desktop action.

## Packaging fixes (rebuild of 3.9.0)
* The Qt GUI library `python3-pyside6.qtwidgets` is now **Recommended** instead of only Suggested, so apt installs it where the distribution has it. On releases without it (such as Linux Mint 22 / Ubuntu 24.04), the pip step in the checklist is still needed.
* Menu icons added at 16, 22, 24, 32 and 512 px, alongside 48 to 256 px.
