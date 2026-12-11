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
    """Remembers MD5s of source files (keyed by size, mtime and inode) so unchanged files are not re-read each run."""

    def __init__(self, paths):
        self.db = None
        self.pending = 0
        if paths is not None:
            paths.ensure()
            self.db = sqlite3.connect(paths.state_dir / 'backup-hashes.db', timeout=30)
            self.db.execute('create table if not exists h(path text primary key, size integer, mtime_ns integer, '
                            'ino integer, md5 text)')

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
    counts = dict(uploaded=0, unchanged=0, skipped=0, failed=0)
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
    def upload(path, parent):
        check()
        if path.is_symlink() or not path.is_file(): return
        st = path.stat()
        digest = cache.get(path, st)
        if digest is None:
            h = hashlib.md5()
            with path.open('rb') as f:
                for block in iter(lambda: f.read(1024*1024), b''):
                    check(); h.update(block)
            digest = h.hexdigest()
            cache.put(path, st, digest)
        name = path.name
        old = matches(parent, name)
        if any(i.kind == 'file' and i.md5 == digest for i in old):
            counts['unchanged'] += 1; return
        if old:
            name = path.name + '.version-' + digest
            old = matches(parent, name)
            if any(i.kind == 'file' and i.md5 == digest for i in old):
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
    if paths and current.name != desired:
        if any(i.id != dest for i in matches(root, desired)):
            raise ValueError('Destination name already exists; choose a different name')
        # Never take over an existing local main-sync path.
        from .config import Config
        cfg = Config.load(paths)
        if drive.root_id(cfg.remote_root) == root and os.path.lexists(Path(cfg.root).expanduser() / desired):
            raise ValueError('Destination conflicts with local main sync; choose another name')
        drive.move(dest, root, root, desired)
    def report():
        if progress: progress(dict(counts))
    def attempt(path, parent):
        check()
        try:
            if path.is_symlink() or any(fnmatch.fnmatchcase(path.name, pat) for pat in entry.get('exclusions', [])):
                counts['skipped'] += 1
            elif path.is_dir():
                if path.stat().st_dev != entry['device']:
                    counts['skipped'] += 1
                else: walk(path, folder(parent, path.name))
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
    try:
        if entry['folder']: walk(p, dest)
        else: attempt(p, dest)
    finally:
        cache.close()
    return ('Partial backup' if counts['failed'] else 'Backup complete') + ': ' + ', '.join(f'{k}={v}' for k,v in counts.items())
