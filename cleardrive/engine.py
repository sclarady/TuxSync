# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Three-way sync engine: remote tree (Drive) vs. local tree vs. last-synced baseline.

Safety properties:
  * Nothing is ever hard-deleted. Local deletions go to Drive's trash; remote
    deletions move the local file into a recovery trash directory.
  * Conflicts keep both versions (local copy renamed "conflicted copy").
  * A mass-deletion guard holds large batches of deletions for approval.
  * A marker file in the sync folder prevents "empty folder == delete everything"
    accidents (unmounted disk, wrong path).
  * Downloads are verified by MD5 and written atomically.
"""
import fcntl
import fnmatch
import hashlib
import json
import logging
import os
import shutil
import sqlite3
import stat as stat_mod
import tempfile
import time
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from . import approvals
from .locations import protected_ids
from .drive import FOLDER, RemoteItem, TokenExpired, iso_from_ns, link_ext, ns_from_iso

MARKER = ".cleardrive-root"
TMPDIR = ".cleardrive-tmp"
DEFAULT_IGNORE = [
    ".cleardrive-*", ".~lock.*", "~$*", "*.swp", "*.swx", "*~", ".goutputstream-*",
    ".directory", "*.crdownload", "*.part", "Thumbs.db", ".DS_Store", ".Trash-*", ".fuse_hidden*",
]
DELETE_ACTIONS = {"trash-remote", "trash-local", "trash-remote-dir", "trash-local-dir", "rm-link"}
log = logging.getLogger("cleardrive")
SCHEMA_VERSION = 1
# What a "keep" decision does to each kind of held deletion.
KEEP_ACTION = {"trash-remote": "download-new", "trash-remote-dir": "mkdir-local",
               "trash-local": "drop", "trash-local-dir": "drop", "rm-link": "drop"}


class SyncError(Exception):
    pass


@dataclass
class Local:
    kind: str
    size: int
    mtime_ns: int
    dev: int
    ino: int


@dataclass
class Base:
    id: str
    path: str
    kind: str
    md5: str
    size: int
    mtime_ns: int
    dev: int
    ino: int


def md5_file(path):
    h = hashlib.md5(usedforsecurity=False)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parent_of(p):
    return p.rsplit("/", 1)[0] if "/" in p else ""


def name_of(p):
    return p.rsplit("/", 1)[-1]


class Engine:
    def __init__(self, cfg, paths, drive, progress=None, stop=None, overall=None):
        self.cfg = cfg
        self.paths = paths
        self.drive = drive
        self.progress = progress or (lambda *a: None)
        self.overall = overall or (lambda *a: None)     # overall(done, total): items finished in this pass
        self.stop = stop
        self.root = Path(cfg.root).expanduser()
        self.backup_ids = set(protected_ids(paths).values())
        self.ignore = DEFAULT_IGNORE + list(cfg.ignore) + ["TuxSync-Backup-*"]
        mode = cfg.mode
        self.up = mode in ("two-way", "backup")
        self.down = mode in ("two-way", "download")
        self.del_remote = mode == "two-way"
        self.del_local = mode in ("two-way", "download")
        self.db = None
        self.dry = False
        self.approve = False
        self.stats = Counter()
        self.held_items = []
        self._md5_cache = {}

    # ------------------------------------------------------------------ utils
    def _check_stop(self):
        if self.stop is not None and self.stop.is_set():
            raise InterruptedError("stopped")

    def _stopping(self):
        return self.stop is not None and self.stop.is_set()

    def _ignored(self, name):
        return any(fnmatch.fnmatchcase(name, pat) for pat in self.ignore)

    def _safe(self, rel):
        parts = rel.split("/")
        if rel.startswith("/") or ".." in parts or "" in parts:
            raise SyncError("Unsafe path: " + rel)
        cur = self.root
        for part in parts[:-1]:
            cur = cur / part
            if cur.is_symlink():
                raise SyncError("Refusing to follow symlinked folder: " + rel)
        return self.root / rel

    def _meta(self, key, default=None):
        row = self.db.execute("select v from meta where k=?", (key,)).fetchone()
        return row[0] if row else default

    def _set_meta(self, key, value):
        self.db.execute("insert or replace into meta values(?,?)", (key, value))

    # --------------------------------------------------------------- database
    def _init_schema(self):
        self.db.executescript("""
            create table if not exists meta(k text primary key, v text);
            create table if not exists remote(id text primary key, name text, parent text, mime text,
                md5 text, size integer, version text, modified text, target text);
            create table if not exists base(id text primary key, path text unique, kind text, md5 text,
                size integer, mtime_ns integer, dev integer, ino integer);
        """)
        version = self._meta("schema_version")
        if version is None:
            self._set_meta("schema_version", str(SCHEMA_VERSION))
        elif int(version) > SCHEMA_VERSION:
            raise SyncError(f"The sync database was created by a newer TuxSync (schema {version}, this version "
                            f"understands {SCHEMA_VERSION}). Upgrade TuxSync, or run 'tuxsync reset' to start over.")
        self.db.commit()

    def _base_all(self):
        return {r[1]: Base(*r) for r in self.db.execute(
            "select id,path,kind,md5,size,mtime_ns,dev,ino from base")}

    def _base_by_id(self, ident):
        r = self.db.execute("select id,path,kind,md5,size,mtime_ns,dev,ino from base where id=?", (ident,)).fetchone()
        return Base(*r) if r else None

    def _set_base(self, ident, path, kind, md5, st):
        self.db.execute("delete from base where id=? or path=?", (ident, path))
        self.db.execute("insert into base values(?,?,?,?,?,?,?,?)",
                        (ident, path, kind, md5, st.st_size if kind == "file" else 0,
                         st.st_mtime_ns, st.st_dev, st.st_ino))
        self.db.commit()

    def _del_base(self, ident=None, path=None):
        if ident:
            self.db.execute("delete from base where id=?", (ident,))
        if path:
            self.db.execute("delete from base where path=?", (path,))
        self.db.commit()

    def _rebase(self, old, new):
        rows = self.db.execute("select id,path,kind,md5,size,mtime_ns,dev,ino from base").fetchall()
        moved = [r for r in rows if r[1] == old or r[1].startswith(old + "/")]
        for r in moved:
            self.db.execute("delete from base where id=?", (r[0],))
        for r in moved:
            self.db.execute("insert into base values(?,?,?,?,?,?,?,?)", (r[0], new + r[1][len(old):]) + tuple(r[2:]))
        self.db.commit()

    def _mirror_put(self, it):
        self.db.execute("insert or replace into remote values(?,?,?,?,?,?,?,?,?)",
                        (it.id, it.name, it.parent, it.mime, it.md5, it.size, it.version, it.modified, it.target))
        self.db.commit()

    def _mirror_drop_tree(self, ident):
        todo = [ident]
        while todo:
            i = todo.pop()
            todo.extend(r[0] for r in self.db.execute("select id from remote where parent=?", (i,)))
            self.db.execute("delete from remote where id=?", (i,))
        self.db.commit()

    # ------------------------------------------------------------- remote side
    def _refresh_remote(self):
        token = self._meta("page_token")
        if token:
            try:
                changes, new = self.drive.changes(token)
            except TokenExpired:
                log.warning("Change token expired; doing a full re-scan of Drive")
                token = None
            else:
                for ident, item in changes:
                    if item is None:
                        self.db.execute("delete from remote where id=?", (ident,))
                    else:
                        self.db.execute("insert or replace into remote values(?,?,?,?,?,?,?,?,?)",
                                        (item.id, item.name, item.parent, item.mime, item.md5, item.size,
                                         item.version, item.modified, item.target))
                self._set_meta("page_token", new)
                self.db.commit()
                if changes:
                    log.info("Drive reported %d change(s)", len(changes))
        if not token:
            new = self.drive.start_token()          # taken BEFORE the crawl: nothing can be missed
            items = []
            for it in self.drive.list_all():
                self._check_stop()
                items.append(it)
            self.db.execute("delete from remote")
            self.db.executemany("insert or replace into remote values(?,?,?,?,?,?,?,?,?)",
                                [(i.id, i.name, i.parent, i.mime, i.md5, i.size, i.version, i.modified, i.target)
                                 for i in items])
            self._set_meta("page_token", new)
            self.db.commit()
            log.info("Indexed %d items in Drive", len(items))

    def _local_name(self, it, taken):
        n = it.name.replace("/", "_").replace("\0", "_")
        if n in ("", ".", ".."):
            n = "_"
        if it.kind == "link":
            ext = link_ext(it.mime)
            if not n.endswith(ext):
                n += ext
        if len(n.encode()) > 240:
            log.warning("SKIP name too long for Linux: %r", it.name[:60])
            return None
        if n in taken:
            stem, ext = os.path.splitext(n)
            n = f"{stem} ({it.id[:6]}){ext}"
            i = 1
            while n in taken:
                n = f"{stem} ({it.id[:6]}-{i}){ext}"
                i += 1
            if len(n.encode()) > 255:
                raise SyncError("Collision name too long")
        return n

    def _remote_tree(self):
        """path -> RemoteItem for everything reachable from the sync root."""
        children = defaultdict(list)
        for r in self.db.execute("select id,name,parent,mime,md5,size,version,modified,target from remote"):
            it = RemoteItem(*r)
            if it.parent:
                children[it.parent].append(it)
        out = {}
        stack = [(self.root_id, "")]
        while stack:
            pid, prefix = stack.pop()
            taken = set()
            for it in sorted(children.get(pid, ()), key=lambda x: (x.name, x.id)):
                if it.id in self.backup_ids or self._ignored(it.name):
                    continue
                if it.kind == "file" and not it.md5:
                    log.warning("SKIP %r: Drive provides no checksum", it.name)
                    continue
                n = self._local_name(it, taken)
                if n is None:
                    continue
                taken.add(n)
                out[prefix + n] = it
                if it.kind == "dir":
                    stack.append((it.id, prefix + n + "/"))
        return out

    def _remote_dir_id(self, path):
        """ID of the remote folder for a local dir path, creating it (and parents) if needed."""
        if path == "":
            return self.root_id
        if path in self._dir_ids:
            return self._dir_ids[path]
        if self.dry:
            return "dry-run"
        parent = self._remote_dir_id(parent_of(path))
        item = self.drive.create_folder(parent, name_of(path))
        log.info("MKDIR-REMOTE: %s (folder needed for a file going to Drive)", path)
        self._mirror_put(item)
        self._dir_ids[path] = item.id
        try:
            self._set_base(item.id, path, "dir", None, os.lstat(self._safe(path)))
        except OSError:
            pass
        self.stats["folders_created"] += 1
        return item.id

    # -------------------------------------------------------------- local side
    def _scan_local(self):
        out = {}
        stack = [(self.root, "")]
        while stack:
            self._check_stop()
            d, prefix = stack.pop()
            try:
                entries = list(os.scandir(d))
            except OSError as e:
                raise SyncError(f"Incomplete local scan: {d}: {e}") from e
            for e in entries:
                name = e.name
                if self._ignored(name):
                    continue
                try:
                    name.encode("utf-8")
                except UnicodeEncodeError:
                    log.warning("SKIP file name that is not valid UTF-8: %r", name)
                    continue
                try:
                    if e.is_symlink():
                        log.debug("SKIP symlink %s", e.path)
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError as e:
                    raise SyncError(f"Incomplete local scan: {e}") from e
                if stat_mod.S_ISDIR(st.st_mode):
                    out[prefix + name] = Local("dir", 0, st.st_mtime_ns, st.st_dev, st.st_ino)
                    stack.append((Path(e.path), prefix + name + "/"))
                elif stat_mod.S_ISREG(st.st_mode):
                    out[prefix + name] = Local("file", st.st_size, st.st_mtime_ns, st.st_dev, st.st_ino)
        return out

    def _local_md5(self, p, l, b):
        if b and b.kind == "file" and b.size == l.size and b.mtime_ns == l.mtime_ns:
            return b.md5
        key = (p, l.size, l.mtime_ns)
        if key not in self._md5_cache:
            self._md5_cache[key] = md5_file(self._safe(p))
        return self._md5_cache[key]

    # ------------------------------------------------------------------- moves
    def _remote_moves(self):
        """Apply renames/moves made in Drive to local files (by ID, so no re-download)."""
        if not self.down:
            return
        R = self._remote_tree()
        by_id = {it.id: p for p, it in R.items()}
        for b in sorted(self._base_all().values(), key=lambda x: x.path.count("/")):
            cur = self._base_by_id(b.id)
            newp = by_id.get(b.id)
            if not cur or not newp or newp == cur.path or cur.kind == "link":
                continue
            try:
                old, new = self._safe(cur.path), self._safe(newp)
                if not os.path.lexists(old) or os.path.lexists(new):
                    log.warning("Remote move %s -> %s not applied (source missing or target exists)", cur.path, newp)
                    continue
                log.info("MOVE (from Drive): %s -> %s", cur.path, newp)
                if self.dry:
                    continue
                os.makedirs(new.parent, exist_ok=True)
                os.rename(old, new)
                self._rebase(cur.path, newp)
                self.stats["moved"] += 1
            except (OSError, SyncError) as e:
                log.error("Remote move failed for %s: %s", cur.path, e)
                self.stats["errors"] += 1

    def _match_local_moves(self, L, B, R):
        """Pair every synced item that vanished locally with the one new local item it became.

        1. Same inode: the quick way, and the only one that works for empty folders.
        2. Same size, same modification time and same checksum: a rename keeps all three. This still works
           where inode numbers are not stable (some network, FUSE and removable filesystems, or after the
           disk's device number changed at a reboot), so a rename is never mistaken for delete + upload.
        3. A folder whose files all turned up together in one new folder.
        Only unambiguous one-to-one matches are used. Returns {id: (new_path, how)}.
        """
        new_paths = [p for p in L if p not in B]
        by_ino = defaultdict(list)
        for p in new_paths:
            by_ino[(L[p].dev, L[p].ino)].append(p)
        gone = [b for b in B.values() if b.kind != "link" and b.path not in L]
        match, taken = {}, set()
        for b in gone:
            c = by_ino.get((b.dev, b.ino), [])
            if len(c) == 1 and L[c[0]].kind == b.kind:
                match[b.id] = (c[0], "inode"); taken.add(c[0])
        by_sig, gone_sig = defaultdict(list), defaultdict(int)
        for p in new_paths:
            if p not in taken and L[p].kind == "file":
                by_sig[(L[p].size, L[p].mtime_ns)].append(p)
        for b in gone:
            if b.kind == "file" and b.id not in match:
                gone_sig[(b.size, b.mtime_ns)] += 1
        for b in gone:
            if b.kind != "file" or b.id in match or gone_sig[(b.size, b.mtime_ns)] != 1:
                continue
            c = by_sig.get((b.size, b.mtime_ns), [])
            if len(c) != 1:
                continue
            try:
                same = b.md5 is not None and md5_file(self._safe(c[0])) == b.md5
            except OSError:
                same = False
            if same:
                match[b.id] = (c[0], "content"); taken.add(c[0])
        moved = {b.path: match[b.id][0] for b in gone if b.kind == "file" and b.id in match}
        new_dirs = {p for p in new_paths if L[p].kind == "dir"}
        for b in sorted((b for b in gone if b.kind == "dir" and b.id not in match), key=lambda x: -x.path.count("/")):
            # A folder counts as renamed only when EVERY file it held moved together into one brand-new folder
            # that holds nothing else. One file moving out of a folder says nothing about the folder itself.
            files_under = [x for x in B.values() if x.kind == "file" and x.path.startswith(b.path + "/")]
            if not files_under or any(x.path not in moved for x in files_under):
                continue
            targets = set()
            for x in files_under:
                rel = x.path[len(b.path):]
                targets.add(moved[x.path][:-len(rel)] if moved[x.path].endswith(rel) else None)
            if len(targets) != 1 or None in targets:
                continue
            n = targets.pop()
            if n not in new_dirs or n in taken or n in R:
                continue
            if {p for p in L if p.startswith(n + "/") and L[p].kind == "file"} != {moved[x.path] for x in files_under}:
                continue
            match[b.id] = (n, "contents"); taken.add(n)
        return match

    def _local_moves(self):
        """Detect local renames/moves and replay them on Drive instead of re-uploading."""
        if not self.up:
            return
        R = self._remote_tree()
        rid = {it.id: p for p, it in R.items()}
        L = self._scan_local()
        B = self._base_all()
        match = self._match_local_moves(L, B, R)
        self._dir_ids = {p: it.id for p, it in R.items() if it.kind == "dir"}
        for b in sorted(B.values(), key=lambda x: x.path.count("/")):
            self._check_stop()
            cur = self._base_by_id(b.id)
            if not cur or cur.kind == "link" or cur.path in L or b.id not in match:
                continue
            newp, how = match[b.id]
            if L[newp].kind != cur.kind or rid.get(cur.id) != cur.path or newp in R:
                continue
            if any(q == newp or q.startswith(newp + "/") for q in self._base_all()):
                log.warning("Move %s -> %s not applied: the new path is already tracked", cur.path, newp)
                continue
            log.info("MOVE (to Drive): %s -> %s (matched by %s)", cur.path, newp, how)
            if self.dry:
                continue
            try:
                parent_id = self._remote_dir_id(parent_of(newp))
                self._verify_remote(R[cur.path])
                item = self.drive.move(cur.id, parent_id, R[cur.path].parent, name_of(newp))
                self._mirror_put(item)
                self._rebase(cur.path, newp)
                self._shift_dir_ids(cur.path, newp, item if cur.kind == "dir" else None)
                self.stats["moved"] += 1
            except Exception as e:
                if isinstance(e, InterruptedError):
                    raise
                log.error("Move to Drive failed for %s: %s", cur.path, e)
                self.stats["errors"] += 1

    def _shift_dir_ids(self, old, new, moved_dir):
        shifted = {}
        for path, ident in self._dir_ids.items():
            if path == old or path.startswith(old + "/"):
                path = new + path[len(old):]
            shifted[path] = ident
        if moved_dir is not None:
            shifted[new] = moved_dir.id
        self._dir_ids = shifted

    # ---------------------------------------------------------- classification
    def _classify(self, p, r, l, b, plan):
        def add(action):
            if action:
                plan.append((action, p, r, l, b))

        rk = r.kind if r else None
        lk = l.kind if l else None

        # Drive-native documents / shortcuts are represented by small link files.
        if rk == "link":
            if l is None and b is None and self.down:
                add("write-link")
            return
        if b and b.kind == "link":
            if l and l.kind == "file" and self.del_local:
                add("rm-link")
            elif l is None:
                add("drop")
            return
        if rk and lk and rk != lk:
            log.warning("CONFLICT %s: a file on one side and a folder on the other; left untouched", p)
            self.stats["conflicts"] += 1
            return
        kinds = {k for k in (rk, lk) if k}
        if b and kinds and b.kind not in kinds:
            self._del_base(path=p)
            b = None

        # ---- folders
        if "dir" in kinds or (b and b.kind == "dir"):
            if rk == "dir" and lk == "dir":
                if not b or b.id != r.id or (b.dev, b.ino) != (l.dev, l.ino):
                    add("adopt-dir")
            elif rk == "dir":
                if b and b.id == r.id:
                    add("trash-remote-dir" if self.del_remote else ("mkdir-local" if self.cfg.mode == "download" else None))
                elif self.down:
                    add("mkdir-local")
            elif lk == "dir":
                if b:
                    add("trash-local-dir" if self.del_local else ("mkdir-remote" if self.cfg.mode == "backup" else None))
                elif self.up:
                    add("mkdir-remote")
            else:
                add("drop")
            return

        # ---- files
        if not r and not l:
            if b:
                add("drop")
            return
        lmd5 = self._local_md5(p, l, b) if l else None
        if b is None:
            if l and not r:
                add("upload-new" if self.up else None)
            elif r and not l:
                add("download-new" if self.down else None)
            elif lmd5 == r.md5:
                add("adopt")
            else:
                add(self._conflict_action())
            return
        if l and r:
            lc = lmd5 != b.md5
            rc = r.id != b.id or r.md5 != b.md5
            if not lc and not rc:
                if (b.size, b.mtime_ns, b.dev, b.ino) != (l.size, l.mtime_ns, l.dev, l.ino):
                    add("adopt")      # only metadata drifted; refresh baseline
            elif lc and not rc:
                add("upload" if self.up else None)
            elif rc and not lc:
                add("download" if self.down else None)
            elif lmd5 == r.md5:
                add("adopt")
            else:
                add(self._conflict_action())
        elif r and not l:                       # deleted locally
            if r.id != b.id or r.md5 != b.md5:
                add("download-new" if self.down else None)
            elif self.del_remote:
                add("trash-remote")
            elif self.cfg.mode == "download":
                add("download-new")
        else:                                   # deleted on Drive
            if lmd5 != b.md5:
                add("upload-new" if self.up else None)
            elif self.del_local:
                add("trash-local")
            elif self.cfg.mode == "backup":
                add("upload-new")

    def _conflict_action(self):
        return {"two-way": "conflict", "backup": "upload", "download": "conflict-down"}[self.cfg.mode]

    # --------------------------------------------------------------- executors
    def _stamp_name(self, p):
        stem, ext = os.path.splitext(name_of(p))
        stamp = time.strftime("%Y-%m-%d %H%M%S")
        n = 0
        while True:
            cand = f"{stem} (conflicted copy {stamp}{'' if not n else '-' + str(n)}){ext}"
            full = parent_of(p) + "/" + cand if "/" in p else cand
            if not os.path.lexists(self._safe(full)):
                return full
            n += 1

    def _tmp(self):
        d = self.root / TMPDIR
        d.mkdir(exist_ok=True)
        fd, name = tempfile.mkstemp(dir=d)
        os.close(fd)
        return name

    def _cb(self, direction, p):
        return lambda done, total: self.progress(direction, p, done, total)

    def _do_download(self, p, r, l, b, aside=False):
        dest = self._safe(p)
        if r.size and shutil.disk_usage(self.root).free < r.size + 64 * 1024 * 1024:
            raise OSError("Not enough free disk space for " + p)
        tmp = self._tmp()
        try:
            with open(tmp, "wb") as f:
                self.drive.download(r.id, f, self._cb("download", p), self._stopping)
            if md5_file(tmp) != r.md5:
                raise OSError("Downloaded data failed checksum; will retry next cycle: " + p)
            mt = ns_from_iso(r.modified)
            if mt:
                os.utime(tmp, ns=(mt, mt))
            if os.path.lexists(dest):
                st = os.lstat(dest)
                if not stat_mod.S_ISREG(st.st_mode):
                    raise OSError("Local path is not a regular file: " + p)
                unchanged = (not aside and b is not None and b.kind == "file" and
                             (md5_file(dest) == b.md5))
                if not unchanged:
                    side = self._stamp_name(p)
                    os.rename(dest, self._safe(side))
                    log.warning("CONFLICT %s: local version kept as %s", p, name_of(side))
                    self.stats["conflicts"] += 1
            os.makedirs(dest.parent, exist_ok=True)
            os.replace(tmp, dest)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        self._set_base(r.id, p, "file", r.md5, os.lstat(dest))
        self.stats["downloaded"] += 1
        self.stats["bytes_down"] += r.size

    def _do_upload(self, p, r, l, b, new):
        path = self._safe(p)
        st = os.lstat(path)
        if not stat_mod.S_ISREG(st.st_mode):
            return
        md5 = md5_file(path)
        mod = iso_from_ns(st.st_mtime_ns)
        cb = self._cb("upload", p)
        if new:
            item = self.drive.upload_new(self._remote_dir_id(parent_of(p)), name_of(p), str(path), mod, st.st_size, cb, self._stopping)
        else:
            self._verify_remote(r)
            item = self.drive.upload_update(r.id, str(path), mod, st.st_size, cb, self._stopping)
        self._mirror_put(item)
        if item.md5 != md5:
            raise SyncError(f"Upload checksum mismatch for {p}; sync baseline not advanced")
        self._set_base(item.id, p, "file", item.md5, st)   # stat from BEFORE upload => rehash if it changed
        self.stats["uploaded"] += 1
        self.stats["bytes_up"] += st.st_size

    def _do_write_link(self, p, r):
        dest = self._safe(p)
        os.makedirs(dest.parent, exist_ok=True)
        tmp = self._tmp()
        with open(tmp, "w") as f:
            json.dump({"url": r.url, "doc_id": r.id, "title": r.name}, f)
        os.replace(tmp, dest)
        self._set_base(r.id, p, "link", None, os.lstat(dest))
        self.stats["links"] += 1

    def _to_local_trash(self, p):
        src = self._safe(p)
        dest = self.paths.trash / (time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex) / p
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))

    VERIFY_FIELDS = ("id", "name", "parent", "mime", "md5")   # not version/modified/size: Drive bumps those for
                                                              # harmless reasons (sharing, stars, indexing)

    def _verify_remote(self, expected):
        current = self.drive.get_item(expected.id)
        if current is None:
            raise SyncError("Remote item was removed or trashed since planning; retry next pass: " + expected.name)
        if any(getattr(current, f) != getattr(expected, f) for f in self.VERIFY_FIELDS):
            self._mirror_put(current)                    # plan from the truth next pass
            raise SyncError("Remote item changed since planning; retry next pass: " + expected.name)

    def _execute(self, action, p, r, l, b):
        if action == "adopt-dir":
            self._set_base(r.id, p, "dir", None, os.lstat(self._safe(p)))
        elif action == "adopt":
            self._set_base(r.id, p, "file", r.md5, os.lstat(self._safe(p)))
        elif action == "drop":
            self._del_base(path=p)
        elif action == "mkdir-local":
            d = self._safe(p)
            os.makedirs(d, exist_ok=True)
            self._set_base(r.id, p, "dir", None, os.lstat(d))
        elif action == "mkdir-remote":
            self._remote_dir_id(p)
        elif action == "write-link":
            self._do_write_link(p, r)
        elif action in ("download", "download-new"):
            self._do_download(p, r, l, b)
        elif action in ("conflict", "conflict-down"):
            self._do_download(p, r, l, b, aside=True)
        elif action == "upload":
            self._do_upload(p, r, l, b, new=False)
        elif action == "upload-new":
            self._do_upload(p, r, l, b, new=True)
        elif action == "trash-remote":
            self._verify_remote(r)
            self.drive.trash(r.id)
            self._mirror_drop_tree(r.id)
            self._del_base(ident=r.id, path=p)
            self.stats["deleted"] += 1
        elif action in ("trash-local", "rm-link"):
            self._to_local_trash(p)
            self._del_base(path=p)
            self.stats["deleted"] += 1
        elif action == "trash-remote-dir":
            live = self.db.execute("select count(*) from remote where parent=?", (r.id,)).fetchone()[0]
            if live:
                log.info("Keeping folder %s on Drive (it still has contents there)", p)
                return
            self._verify_remote(r)
            self.drive.trash(r.id)
            self._mirror_drop_tree(r.id)
            self._del_base(ident=r.id, path=p)
            self.stats["deleted"] += 1
        elif action == "trash-local-dir":
            d = self._safe(p)
            try:
                empty = not any(os.scandir(d))
            except OSError:
                empty = False
            if not empty:
                log.info("Keeping local folder %s (it still has contents)", p)
                return
            self._to_local_trash(p)                  # like files: recoverable from the recovery folder
            self._del_base(path=p)
            self.stats["deleted"] += 1

    # ----------------------------------------------------------------- reconcile
    def _reconcile(self):
        R = self._remote_tree()
        L = self._scan_local()
        B = self._base_all()
        self._dir_ids = {p: it.id for p, it in R.items() if it.kind == "dir"}
        plan = []
        for p in sorted(set(R) | set(L) | set(B)):
            self._check_stop()
            self._classify(p, R.get(p), L.get(p), B.get(p), plan)

        order = {"adopt-dir": 0, "drop": 0, "mkdir-local": 1, "mkdir-remote": 1}
        dirdel = [x for x in plan if x[0] in ("trash-remote-dir", "trash-local-dir")]
        filedel = [x for x in plan if x[0] in ("trash-remote", "trash-local", "rm-link")]
        main = [x for x in plan if x not in dirdel and x not in filedel]
        main.sort(key=lambda x: order.get(x[0], 2))   # stable: keeps path order inside each group
        dels = filedel + sorted(dirdel, key=lambda x: x[1], reverse=True)

        decisions = approvals.load_decisions(self.paths)

        def dkey(x):
            action, p, r, l, b = x
            return (p, action, r.id if r else (b.id if b else ""))
        planned_keys = {dkey(x) for x in dels}

        # "Keep" decisions always win: restore / keep the file instead of deleting it.
        kept = [x for x in dels if decisions.get(dkey(x)) == approvals.REJECT]
        dels = [x for x in dels if decisions.get(dkey(x)) != approvals.REJECT]
        keyed = {}                      # id(plan entry) -> held-deletion key, to retire decisions once applied
        for x in kept:
            entry = (KEEP_ACTION[x[0]], *x[1:])
            keyed[id(entry)] = dkey(x)
            main.append(entry)
        main.sort(key=lambda x: order.get(x[0], 2))

        limit = min(5, self.cfg.guard_min, max(1, int(self.cfg.guard_fraction * len(B))))
        pending = []
        if dels and (not self.cfg.propagate_deletes or (len(dels) > limit and not self.approve and not self.cfg.unlimited_deletes)):
            # Held: only deletions the user approved individually go ahead.
            pending = [x for x in dels if decisions.get(dkey(x)) != approvals.APPROVE]
            dels = [x for x in dels if decisions.get(dkey(x)) == approvals.APPROVE]
            for x in dels:
                keyed[id(x)] = dkey(x)
            if pending:
                previous = {approvals.key(i) for i in approvals.read_held(self.paths)}
                changed = self.dry or previous != {dkey(x) for x in pending}
                level = logging.WARNING if changed else logging.DEBUG     # don't repeat the same list every pass
                log.log(level, "HOLD: %d deletion(s) waiting for approval (limit %d). Nothing deleted without approval.",
                        len(pending), limit)
                for action, path, *_ in pending:
                    log.log(level, "PENDING DELETE: %s %s", action, path)
                self.stats["held"] = len(pending)
        self.held_items = [dict(path=x[1], action=x[0], ident=dkey(x)[2], label=approvals.LABELS.get(x[0], x[0]))
                           for x in pending]

        finished = set()
        silent = ("adopt", "adopt-dir", "drop")           # bookkeeping only; not worth counting for the user
        total = 0 if self.dry else sum(1 for x in main + dels if x[0] not in silent)
        done = 0
        if total:
            self.overall(0, total)
        for entry in main + dels:
            action, p, r, l, b = entry
            if self._stopping():
                break
            if action not in ("adopt", "adopt-dir", "drop"):
                log.info("%s: %s", action.upper(), p)
            if self.dry:
                continue
            try:
                self._execute(action, p, r, l, b)
                if id(entry) in keyed:
                    finished.add(keyed[id(entry)])
            except InterruptedError:
                break
            except Exception as e:
                log.error("%s failed for %s: %s", action, p, e)
                self.stats["errors"] += 1
            if action not in silent:
                done += 1
                self.overall(done, total)
        if not self.dry:
            approvals.write_held(self.paths, self.held_items)
            if not self._stopping():
                approvals.prune(self.paths, planned_keys - finished)

    # -------------------------------------------------------------------- driver
    def _prune_trash(self):
        if self.cfg.trash_days <= 0:
            return
        cutoff = time.time() - self.cfg.trash_days * 86400
        if self.paths.trash.exists():
            for d in self.paths.trash.iterdir():
                try:
                    if d.stat().st_mtime < cutoff:
                        shutil.rmtree(d)
                except OSError:
                    pass

    def sync_once(self, dry_run=False, approve_deletes=False):
        self.dry, self.approve = dry_run, approve_deletes
        self.stats = Counter()
        self._md5_cache = {}
        self.paths.ensure()
        with open(self.paths.state_dir / "sync.lock", "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SyncError("Another sync is already running")
            self.db = sqlite3.connect(":memory:" if dry_run else self.paths.db)
            try:
                if dry_run and self.paths.db.exists():
                    with sqlite3.connect(self.paths.db.as_uri() + "?mode=ro", uri=True) as src:
                        src.backup(self.db)
                elif not dry_run:
                    backup_dir = self.paths.state_dir / "database-backups"
                    backup_dir.mkdir(exist_ok=True)
                    with sqlite3.connect(backup_dir / (str(time.time_ns()) + ".db")) as dest:
                        self.db.backup(dest)
                    for old in sorted(backup_dir.glob("*.db"))[:-7]:
                        old.unlink()

                self._init_schema()
                self._prepare()
                self._refresh_remote()
                # Refuse to reconcile if a protected backup overlaps existing main state.
                rows = list(self.db.execute("select id,parent,name from remote"))
                protected = set(self.backup_ids)
                while True:
                    expanded = protected | {i for i,p,n in rows if p in protected}
                    if expanded == protected: break
                    protected = expanded
                if any(b.id in protected for b in self._base_all().values()):
                    raise SyncError("Backup destination overlaps main sync history; refusing to sync")
                drive_root = self.drive.root_id() if self.backup_ids else None
                for i,p,n in rows:
                    if i in self.backup_ids:
                        if p != drive_root:
                            raise SyncError("Backup destination moved; refusing main sync")
                        if p == self.root_id and os.path.lexists(self.root / n):
                            raise SyncError("Backup destination conflicts with local main sync: " + n)
                self._scan_local()
                self._remote_moves()
                self._local_moves()
                self._reconcile()
                self.db.commit()
            finally:
                self.db.close()
                self.db = None
        if not dry_run:
            self._prune_trash()
        return dict(self.stats)

    def _prepare(self):
        if not self.root.exists():
            if self.dry:
                raise SyncError("Create the local sync folder before preview")
            self.root.mkdir(parents=True, exist_ok=True)
        if self.root.is_symlink():
            raise SyncError("Sync folder is a broken symlink: " + str(self.root))
        self.root_id = self.drive.root_id(self.cfg.remote_root)
        has_base = self.db.execute("select count(*) from base").fetchone()[0] > 0
        known = self._meta("remote_root_id")
        if known and known != self.root_id:
            if has_base:
                raise SyncError("The Drive folder being synced changed. Run 'cleardrive reset' first "
                                "(local files are not touched).")
            self.db.execute("delete from remote")
            self._set_meta("page_token", "")
        self._set_meta("remote_root_id", self.root_id)
        marker = self.root / MARKER
        if not marker.exists():
            if has_base:
                raise SyncError("Sync folder marker missing (%s). Is the disk mounted? Refusing to sync; "
                                "if you moved the folder on purpose run 'cleardrive reset'." % self.root)
            if not self.dry:
                marker.write_text(uuid.uuid4().hex)
        self.db.commit()
