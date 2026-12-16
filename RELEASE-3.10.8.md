# TuxSync 3.10.8

* Fixed: a backup location whose chosen Drive folder name was already used by something else in your Drive stopped
  backing up completely, every run, with "Destination name already exists". Nothing was recorded for that location,
  which is also why renames in it were not followed. The folder's name is only a label, so the backup now carries on
  under the folder's current name, logs a warning that names the location, and the location's line on the card says
  the name is in use and to pick another with Edit.
* The log line for any failed backup now says which location failed.
* Folders with no files in them (or holding only empty folders) are now followed when renamed or moved. They are
  matched by their inode number and their own modification time, so a new folder that merely reuses a deleted
  folder's inode number is never mistaken for a rename.
* New tests cover a taken folder name, the name being taken over once it is free, and empty and nested empty folders.
