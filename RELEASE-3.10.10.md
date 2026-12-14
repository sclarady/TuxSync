# TuxSync 3.10.10

* Updates arrive with the system's own updates. Installing the .deb adds TuxSync's update source
  (https://tuxsync.com/apt, signed with the developer's key), so new versions appear in Discover, Update Manager or
  Software Updater next to everything else. A source switched off in the system's settings stays off; uninstalling
  TuxSync removes it.
* New-version notice: once a day TuxSync reads https://tuxsync.com/latest.json. When a newer version is out, the tray
  shows a message and the window an "Update…" button that opens the software updater (or the download page).
  Nothing about the user is sent. Setting: "Tell me when a new version of TuxSync is available" (Startup and
  appearance), `check_updates` in the settings file, and `tuxsync check-update` in a terminal.
* Clear messages instead of a failed sign-in or a traceback:
  - "Google Drive access is turned off" when the Drive API is disabled in the app's Google Cloud project.
  - "Drive access not given" when the Drive box on Google's consent page was left unticked; signing in again with it
    ticked fixes it.
* Privacy policy: new "Checking for updates" part. Guide: "Getting new versions", the notice setting, new status
  messages and troubleshooting entries, refreshed screenshots.
* Developer tools: tools/updates/setup-signing-key.sh (once) and tools/updates/publish-update.sh (each release).
