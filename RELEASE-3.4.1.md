# TuxSync 3.4.1 preview
Fixes found in a log from a real Google Drive run.
Quieter holds: while deletions are held, the full "PENDING DELETE" list is logged only when the held set changes (previously about 20 lines every minute: 1,691 lines in 80 minutes). Previews (`sync --dry-run`) still list everything.
Less strict remote check: before trashing or updating a Drive item, TuxSync now compares only id, name, parent, type and checksum, not Drive's version, modified time or size, which Drive can change for harmless reasons. One file previously failed this check on five passes in a row ("Remote item changed since planning"). A real mismatch now also refreshes the local Drive mirror so the next pass plans from the truth, and an item trashed in the meantime gets a clearer message.
Tests: 61 pass (5 new).
