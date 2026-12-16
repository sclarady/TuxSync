# TuxSync 3.10.7

* Fixed: renaming or moving a file or folder inside an additional backup location uploaded it again under the new
  name and left the old copy on Drive. Backup locations had no way to follow a rename. They now remember which Drive
  item holds each local path, and when a path disappears and a new one appears with the same file number, or the same
  size, date and checksum, the Drive copy is renamed or moved instead of being uploaded again.
* A renamed folder is followed only when every backed-up file in it moved together into one new folder. One file
  leaving a folder never renames the folder.
* Still non-destructive: nothing is ever deleted. A file that was edited as well as renamed is backed up as a new file
  and the old copy stays. A copy you renamed yourself on the Drive website is left alone, and a rename never lands on
  a name that is already taken on Drive. If a rename cannot be mirrored (for example the network drops), that item
  waits for the next run instead of being uploaded a second time.
* Renames are recognised only for items already backed up with this version. Duplicates older versions left on Drive
  must be deleted by hand in your browser.
* A location's setting "follow_renames": false turns this off for that location.
* The log shows each one as "BACKUP MOVE: old -> new (matched by inode|content|contents)", and the status line shows
  moved=N.
* New tests cover renamed and moved files and folders, unstable inode numbers, look-alike files, taken names, changes
  made on the Drive website, a failed move, records that did not exist yet, and 625 random rename sequences.
