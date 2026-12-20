# TuxSync 3.10.11

* An empty folder deleted on Google Drive now goes to the recovery folder
  (~/.local/share/cleardrive/trash/), like files do, instead of being removed. A folder that still holds
  files is handled as before: synced files go to the recovery folder; a file that never reached Drive is
  kept, and its folder is put back on Drive with it.
* The log now records it when TuxSync puts a folder back on Drive for a file that needs it
  ("MKDIR-REMOTE: … (folder needed for a file going to Drive)").
* Guide: "Where deleted files go" covers folders.
