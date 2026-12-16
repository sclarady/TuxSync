# TuxSync 3.10.0

File manager integration.

* **Right-click menu** in Dolphin (a *TuxSync* submenu), Nemo and Nautilus (*Scripts*): **Open in Google Drive**, **Copy Google Drive link**, and **Sync now**. Several items can be opened at once (up to eight).
* **Google Docs link files** (`.gdoc`, `.gsheet`, `.gslides`, `.gform`, `.gdraw`, `.gsite`, `.gmap`, `.gjam`, `.gscript`, `.glink`) now open in your browser when double-clicked, through a new file type and opener.
* **Sync folder icon**: the folder shows the TuxSync icon (Dolphin `.directory`, which is never synced and keeps Dolphin's own view settings; Nautilus/Nemo folder icon). Turn off with `folder_icon: false`.
* New commands: `tuxsync open PATH...`, `tuxsync link [--copy] PATH...`, `tuxsync filemanager install|remove|status`.
* The package installs the Dolphin and Nemo entries system-wide. `install.sh` installs them for the user, and `uninstall.sh` removes them. Nautilus needs `tuxsync filemanager install`.
* The user guide has a new section 15, "Your file manager".

Not included: sync-status badges (overlay icons) on files. Those need a separate plug-in per file manager.

Only files and folders inside the sync folder that have already been synced have a Drive link; others show a notification explaining why.
