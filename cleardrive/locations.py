# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Independent, non-destructive external backup locations."""
import os
import json
import fnmatch
import hashlib
import uuid
import logging
import sqlite3
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from .drive import RemoteItem, iso_from_ns

PREFIX = 'TuxSync-Backup-'
log = logging.getLogger('cleardrive')

def add_location(cfg, source):
    p = Path(source).expanduser().resolve(strict=True)
    if not (p.is_file() or p.is_dir()):
        raise ValueError('Select a regular file or directory')
    for other in [cfg.root] + [x['source'] for x in cfg.locations]:
        q = Path(other).expanduser().resolve()
        if p == q or p in q.parents or q in p.parents:
            raise ValueError('Backup locations must not overlap')
    st = p.stat()
    # Parent identity for individual files permits atomic replacement by editors.
    anchor = p if p.is_dir() else p.parent
    a = anchor.stat()
    entry = dict(source=str(p), folder=p.is_dir(), device=a.st_dev, inode=a.st_ino,
                 name=PREFIX + p.name + '-' + uuid.uuid4().hex[:12], paused=False, destination_name=p.name, exclusions=[])
    cfg.locations.append(entry)
    return entry

def available(entry):
    p = Path(entry['source'])
    anchor = p if entry['folder'] else p.parent
    try:
        st = anchor.stat()
        return (not p.is_symlink() and (p.is_dir() if entry['folder'] else p.is_file())
                and (st.st_dev, st.st_ino) == (entry['device'], entry['inode']))
    except OSError:
        return False

def protected_ids(paths):
    f = paths.state_dir / 'backup-destinations.json'
    return json.loads(f.read_text()) if f.exists() else {}

def remember(paths, key, ident):
    if paths is None: return
    paths.ensure()
    records = protected_ids(paths)
    records[key] = ident
    f = paths.state_dir / 'backup-destinations.json'
    tmp = f.with_suffix('.tmp')
    with tmp.open('w') as out:
        json.dump(records, out); out.flush(); os.fsync(out.fileno())
    os.replace(tmp, f)

def _remote_items(drive, paths):
    """Items of My Drive. Prefer the engine's local mirror (kept current by Drive's change feed, refreshed at the
    start of every pass) so a backup run needs no full-Drive listing; fall back to listing when there is no mirror."""
    if paths is not None and paths.db.exists():
        try:
            with closing(sqlite3.connect(paths.db.as_uri() + "?mode=ro", uri=True, timeout=30)) as db:
                token = db.execute("select v from meta where k='page_token'").fetchone()
                if token and token[0]:
                    return [RemoteItem(*r) for r in db.execute(
                        "select id,name,parent,mime,md5,size,version,modified,target from remote")]
        except sqlite3.Error:
            log.warning("Could not read the Drive mirror; listing Drive instead")
    return list(drive.list_all())


class HashCache:
    """Remembers MD5s of source files (keyed by size, mtime and inode) so unchanged files are not re-read each run.

    It also keeps, for every backup location, a record of what is on Drive for each local path (table u), so that a
    later rename or move of the local item can be recognised and mirrored instead of being uploaded a second time."""

    def __init__(self, paths):
        self.db = None
        self.pending = 0
        if paths is not None:
            paths.ensure()
            self.db = sqlite3.connect(paths.state_dir / 'backup-hashes.db', timeout=30)
            self.db.execute('create table if not exists h(path text primary key, size integer, mtime_ns integer, '
                            'ino integer, md5 text)')
            self.db.execute('create table if not exists u(loc text, rel text, kind text, id text, parent text, '
                            'rname text, md5 text, size integer, mtime_ns integer, dev integer, ino integer, '
                            'primary key(loc, rel))')

    def get(self, path, st):
        if self.db is None:
            return None
        row = self.db.execute('select size,mtime_ns,ino,md5 from h where path=?', (str(path),)).fetchone()
        return row[3] if row and tuple(row[:3]) == (st.st_size, st.st_mtime_ns, st.st_ino) else None

    def put(self, path, st, md5):
        if self.db is None:
            return
        self.db.execute('insert or replace into h values(?,?,?,?,?)', (str(path), st.st_size, st.st_mtime_ns, st.st_ino, md5))
        self.pending += 1
        if self.pending >= 200:
            self.db.commit(); self.pending = 0

    # ---- what is on Drive for each local path of one backup location
    COLS = ('rel', 'kind', 'id', 'parent', 'rname', 'md5', 'size', 'mtime_ns', 'dev', 'ino')

    def records(self, loc):
        if self.db is None:
            return {}
        rows = self.db.execute('select ' + ','.join(self.COLS) + ' from u where loc=?', (loc,)).fetchall()
        return {r[0]: dict(zip(self.COLS, r)) for r in rows}

    def record(self, loc, rel, kind, item, md5=None, st=None):
        if self.db is None:
            return
        self.db.execute('insert or replace into u values(?,?,?,?,?,?,?,?,?,?,?)',
                        (loc, rel, kind, item.id, item.parent, item.name, md5,
                         st.st_size if st else None, st.st_mtime_ns if st else None,
                         st.st_dev if st else None, st.st_ino if st else None))
        self.pending += 1

    def rebase(self, loc, old, new, item=None, stats=None):
        """The item recorded at `old` (and everything below it) now lives at `new`."""
        if self.db is None:
            return
        like = old.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '/%'
        rows = self.db.execute("select rel from u where loc=? and (rel=? or rel like ? escape '\\')",
                               (loc, old, like)).fetchall()
        for (rel,) in rows:
            target = new + rel[len(old):]
            self.db.execute('delete from u where loc=? and rel=?', (loc, target))
            self.db.execute('update u set rel=? where loc=? and rel=?', (target, loc, rel))
            self.pending += 1
        if item is not None:
            self.db.execute('update u set parent=?, rname=? where loc=? and rel=?', (item.parent, item.name, loc, new))
        for rel, st in (stats or {}).items():
            self.db.execute('update u set size=?, mtime_ns=?, dev=?, ino=? where loc=? and rel=?',
                            (st.st_size, st.st_mtime_ns, st.st_dev, st.st_ino, loc, rel))

    def close(self):
        if self.db is not None:
            self.db.commit(); self.db.close(); self.db = None


def backup(entry, drive, stop, paths=None, progress=None):
    if entry['paused']:
        return 'Paused'
    if not available(entry):
        return 'Source unavailable or identity changed — paused'
    p = Path(entry['source'])
    root = drive.root_id()
    index = defaultdict(list)
    for it in _remote_items(drive, paths):
        index[(it.parent, it.name)].append(it)
    counts = dict(uploaded=0, unchanged=0, moved=0, skipped=0, failed=0)
    held = set()      # local paths whose rename could not be mirrored yet
    def matches(parent, name):
        return list(index.get((parent, name), ()))
    def remember_item(it):
        index[(it.parent, it.name)].append(it)
    def child(parent, name):
        found = matches(parent, name)
        if len(found) > 1:
            raise ValueError('Ambiguous cloud destination: ' + name)
        return found[0] if found else None
    def folder(parent, name):
        i = child(parent, name)
        if i is None:
            i = drive.create_folder(parent, name); remember_item(i)
        if i.kind != 'dir':
            raise ValueError('Cloud folder name occupied: ' + name)
        return i.id
    def check():
        if stop.is_set() or not available(entry):
            raise InterruptedError('Backup stopped or source unavailable')
    def digest_of(path, st):
        digest = cache.get(path, st)
        if digest is None:
            h = hashlib.md5()
            with path.open('rb') as f:
                for block in iter(lambda: f.read(1024*1024), b''):
                    check(); h.update(block)
            digest = h.hexdigest()
            cache.put(path, st, digest)
        return digest
    def rel_of(path):
        return path.relative_to(p).as_posix()
    def note(path, kind, item, digest=None, st=None):
        """Remember which Drive item holds this local path, so a later rename can be mirrored."""
        if entry['folder'] and item is not None:
            cache.record(key, rel_of(path), kind, item, digest, st)
    def upload(path, parent):
        check()
        if path.is_symlink() or not path.is_file(): return
        st = path.stat()
        digest = digest_of(path, st)
        name = path.name
        old = matches(parent, name)
        same = [i for i in old if i.kind == 'file' and i.md5 == digest]
        if same:
            note(path, 'file', same[0], digest, st)
            counts['unchanged'] += 1; return
        if old:
            name = path.name + '.version-' + digest
            old = matches(parent, name)
            same = [i for i in old if i.kind == 'file' and i.md5 == digest]
            if same:
                note(path, 'file', same[0], digest, st)
                counts['unchanged'] += 1; return
            if old: raise ValueError('Version name occupied: ' + name)
        check()
        now = path.stat()
        if (now.st_size, now.st_mtime_ns, now.st_ino) != (st.st_size, st.st_mtime_ns, st.st_ino):
            raise ValueError('Source changed during backup: ' + str(path))
        result = drive.upload_new(parent, name, path, iso_from_ns(st.st_mtime_ns), st.st_size,
                                  should_stop=lambda: stop.is_set() or not available(entry))
        remember_item(result)
        if result.md5 != digest: raise ValueError('Backup checksum mismatch: ' + str(path))
        note(path, 'file', result, digest, st)
        counts['uploaded'] += 1
    check()
    cache = HashCache(paths)
    key = entry['name']  # stable legacy identifier, never reused
    ident = protected_ids(paths).get(key) if paths else None
    if ident:
        current = drive.get_item(ident)
        if not current or current.kind != 'dir' or current.parent != root:
            raise ValueError('Registered backup destination missing or moved; refusing to recreate')
        dest = ident
    else:
        dest = folder(root, key)
        remember(paths, key, dest)
        current = drive.get_item(dest)
    # Keep the legacy name until the ID has been durably registered.
    desired = entry.get('destination_name', p.name).strip()
    if not desired or '/' in desired or desired in ('.', '..'):
        raise ValueError('Invalid destination name')
    name_note = ''
    if paths and current.name != desired:
        # The folder's name is cosmetic: the backup is tied to the folder's id. A name that cannot be used must
        # never stop the backup itself, so it is reported and the backup carries on under the current name.
        blocked = None
        if any(i.id != dest for i in matches(root, desired)):
            blocked = 'already used by another item in your Drive'
        else:
            # Never take over an existing local main-sync path.
            from .config import Config
            cfg = Config.load(paths)
            if drive.root_id(cfg.remote_root) == root and os.path.lexists(Path(cfg.root).expanduser() / desired):
                blocked = 'already used in your sync folder'
        if blocked:
            log.warning('Backup location %s: the Drive folder name "%s" is %s; backing up into "%s" instead. '
                        'Use Edit on this location to choose another name.', p, desired, blocked, current.name)
            name_note = f' (note: the Drive folder name "{desired}" is {blocked}, so this backup is in "{current.name}"; use Edit to choose another name)'
        else:
            drive.move(dest, root, root, desired)
    def report():
        if progress: progress(dict(counts))
    def attempt(path, parent):
        check()
        try:
            if entry['folder'] and any(rel_of(path) == h or rel_of(path).startswith(h + '/') for h in held):
                counts['skipped'] += 1      # its rename could not be mirrored yet; try again next run, never upload a second copy
            elif path.is_symlink() or any(fnmatch.fnmatchcase(path.name, pat) for pat in entry.get('exclusions', [])):
                counts['skipped'] += 1
            elif path.is_dir():
                if path.stat().st_dev != entry['device']:
                    counts['skipped'] += 1
                else:
                    fid = folder(parent, path.name)
                    note(path, 'dir', child(parent, path.name), None, path.stat())
                    walk(path, fid)
            elif path.is_file(): upload(path, parent)
            else: counts['skipped'] += 1
        except InterruptedError: raise
        except Exception:
            counts['failed'] += 1
            log.exception('Backup item failed: %s', path)
        finally: report()
    def walk(path, parent):
        check()
        for item in sorted(path.iterdir()): attempt(item, parent)
    def inventory():
        """Everything the walk below would back up, as {relative path: (kind, stat)}.
        None if any folder could not be read, because a partial picture could be misread as a rename."""
        found = {}
        def scan(folder_path):
            check()
            for item in sorted(folder_path.iterdir()):
                if item.is_symlink() or any(fnmatch.fnmatchcase(item.name, pat) for pat in entry.get('exclusions', [])):
                    continue
                if item.is_dir():
                    st = item.stat()
                    if st.st_dev != entry['device']: continue
                    found[rel_of(item)] = ('dir', st); scan(item)
                elif item.is_file():
                    found[rel_of(item)] = ('file', item.stat())
        try: scan(p)
        except OSError:
            log.warning('Backup location %s: a folder could not be read; renames are not checked this run', p)
            return None
        return found
    def follow_renames():
        """A file or folder that was backed up and has since been renamed or moved on this computer is renamed or
        moved on Drive too, instead of being uploaded again next to the old copy. Nothing is ever deleted: anything
        that is not a clear, one-to-one match is left to the normal backup, which only adds."""
        if not (entry['folder'] and cache.db is not None and entry.get('follow_renames', True)):
            return
        recs = cache.records(key)
        if not recs: return
        inv = inventory()
        if inv is None: return
        local = {r: st for r, (k, st) in inv.items() if k == 'file'}
        gone = {r: v for r, v in recs.items() if v['kind'] == 'file' and v['md5'] and r not in local}
        fresh = {r: st for r, st in local.items() if recs.get(r, {}).get('kind') != 'file'}
        if not recs: return
        pairs = {}                                   # old path -> (new path, how it was matched)
        def match(candidates, how):
            for g, found in candidates.items():
                if len(found) != 1: continue
                n = next(iter(found))
                if sum(1 for other in candidates.values() if n in other) != 1: continue
                check()
                if digest_of(p / n, fresh[n]) != gone[g]['md5']: continue    # edited as well as renamed: a new file
                pairs[g] = (n, how)
        match({g: {n for n, st in fresh.items() if v['ino'] is not None and (st.st_dev, st.st_ino) == (v['dev'], v['ino'])}
               for g, v in gone.items()}, 'inode')
        left = {g: v for g, v in gone.items() if g not in pairs}
        taken = {n for n, _ in pairs.values()}
        match({g: {n for n, st in fresh.items() if n not in taken and (st.st_size, st.st_mtime_ns) == (v['size'], v['mtime_ns'])}
               for g, v in left.items()}, 'content')
        handled = set()
        def unchanged_on_drive(rec):
            it = drive.get_item(rec['id'])
            ok = it is not None and (it.name, it.parent) == (rec['rname'], rec['parent']) and it.kind == ('dir' if rec['kind'] == 'dir' else 'file')
            return it if ok else None
        def parent_for(new_rel):
            cur = dest
            for part in new_rel.split('/')[:-1]:
                cur = folder(cur, part)
            return cur
        def move(old, new, moved_files, how):
            """True if the Drive copy was renamed or moved; False if it was left alone (changed on Drive, or the new name is taken)."""
            check()
            rec = recs[old]
            it = unchanged_on_drive(rec)
            if it is None: return False
            new_parent, new_name = parent_for(new), new.rsplit('/', 1)[-1]
            if matches(new_parent, new_name): return False
            result = drive.move(it.id, new_parent, it.parent, new_name)
            for key_ in {(it.parent, it.name), (rec['parent'], rec['rname'])}:
                index[key_] = [i for i in index.get(key_, ()) if i.id != it.id]
            remember_item(result)
            cache.rebase(key, old, new, result, {n: local[n] for n in moved_files})
            counts['moved'] += 1
            log.info('BACKUP MOVE: %s -> %s (matched by %s)', old, new, how)
            return True
        def attempt_move(old, new, moved_files, how, covers):
            try:
                if move(old, new, moved_files, how):
                    handled.update(covers)
            except InterruptedError: raise
            except Exception:
                counts['failed'] += 1; held.add(new); handled.update(covers)
                log.exception('Backup rename could not be mirrored: %s -> %s', old, new)
            finally: report()
        gone_dirs = sorted((r for r, v in recs.items() if v['kind'] == 'dir' and inv.get(r, ('',))[0] != 'dir'),
                           key=lambda r: r.count('/'))
        for d in gone_dirs:
            if d in handled: continue
            under = [r for r, v in recs.items() if v['kind'] == 'file' and r.startswith(d + '/')]
            if not under or any(r not in pairs or r in handled for r in under): continue
            tops = {pairs[r][0][:-len(r[len(d):])] if pairs[r][0].endswith(r[len(d):]) else None for r in under}
            if len(tops) != 1 or None in tops: continue
            n = tops.pop()
            if not n or inv.get(n, ('',))[0] != 'dir' or n in recs or any(r.startswith(n + '/') for r in recs): continue
            moved_to = {pairs[r][0] for r in under}
            if {r for r in local if r.startswith(n + '/')} != moved_to: continue
            how = 'inode' if all(pairs[r][1] == 'inode' for r in under) else 'contents'
            covers = set(under) | {r for r, v in recs.items() if v['kind'] == 'dir' and (r == d or r.startswith(d + '/'))}
            attempt_move(d, n, moved_to, how, covers)
        local_dirs = {r: st for r, (k, st) in inv.items() if k == 'dir'}
        fresh_dirs = {r: st for r, st in local_dirs.items() if r not in recs}
        known = {r: (v['dev'], v['ino'], v['mtime_ns']) for r, v in recs.items() if v['kind'] == 'dir' and v['ino'] is not None}
        for d in gone_dirs:
            # A folder with no files in it has nothing to compare but its own identity on the disk: its inode number
            # and its modification time (a new folder that merely reuses a deleted one's inode number has a new time).
            if d in handled or d not in known: continue
            if any(v['kind'] == 'file' and r.startswith(d + '/') for r, v in recs.items()): continue
            found = [n for n, st in fresh_dirs.items() if (st.st_dev, st.st_ino, st.st_mtime_ns) == known[d]]
            if len(found) != 1 or sum(1 for g in gone_dirs if known.get(g) == known[d]) != 1: continue
            n = found[0]
            if any(r.startswith(n + '/') for r in recs) or any(r.startswith(n + '/') for r in local): continue
            if {r[len(d):] for r, v in recs.items() if v['kind'] == 'dir' and r.startswith(d + '/')} != \
               {r[len(n):] for r in local_dirs if r.startswith(n + '/')}: continue
            covers = {r for r in recs if r == d or r.startswith(d + '/')}
            attempt_move(d, n, [], 'inode', covers)
        for g, (n, how) in pairs.items():
            if g not in handled and not any(n == h or n.startswith(h + '/') for h in held):
                attempt_move(g, n, [n], how, {g})
    try:
        try:
            follow_renames()
        except InterruptedError: raise
        except Exception:
            log.exception('Checking backup renames failed; backing up without it')
        if entry['folder']: walk(p, dest)
        else: attempt(p, dest)
    finally:
        cache.close()
    return ('Partial backup' if counts['failed'] else 'Backup complete') + ': ' + ', '.join(f'{k}={v}' for k,v in counts.items()) + name_note
