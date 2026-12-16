# TuxSync 3.8.0 preview
Sync progress on the status card.

* While syncing, the status card shows a progress bar, "N of M done · P%", and the file being uploaded or downloaded.
* The card, bar and round icon fade from blue to green as the sync fills. When it finishes, the card becomes the normal green "Up to date" card.
* While TuxSync is still checking what changed, the bar shows a moving busy animation instead of a percentage.
* Progress counts real work only (downloads, uploads, folders, moves, deletions). Bookkeeping steps are not counted, and a sync with nothing to do shows no bar.
* The background process now publishes `overall` ({done, total}) in status.json; it is cleared when the sync ends.
* New tests: item counting in the engine, runner status handling, and the real window rendered at each stage.

Upgrading: choose "Quit and stop syncing" (or `tuxsync control stop`), then `sudo apt install ./tuxsync_3.8.0_all.deb`. Nothing about your settings, sign-in or sync history changes.
