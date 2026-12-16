# TuxSync 3.10.6

* Fixed: renaming or moving a file or folder in two-way or backup mode could create a new item on Drive instead of
  renaming the existing one. A rename was recognised only by the file's inode number, which is not reliable on every
  filesystem, or after a remount or reboot that changes the disk's device number. When the match failed, the renamed
  file was uploaded as new and the old one deleted. A renamed folder was uploaded again, leaving two copies.
* TuxSync now also recognises a rename by size, modification time and checksum, and recognises a renamed folder by
  where its files went. Only a clear one-to-one match is accepted, so look-alike files are never paired by mistake.
* The log line for a move now says how it was matched ("matched by inode", "by content" or "by contents").
* If an earlier version left duplicates on Drive, delete the extra copy in your browser. Nothing is removed automatically.
* New tests cover unstable inodes, folders, nested folders, moves with renames, and look-alike files.
