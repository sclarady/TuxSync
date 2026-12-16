# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""In-memory stand-in for the Google Drive layer (same interface as GoogleDrive)."""
import hashlib
import itertools
import os
import time
from collections import Counter

from cleardrive.drive import FOLDER, RemoteItem, TokenExpired, iso_from_ns, ns_from_iso


class FakeDrive:
    def __init__(self):
        self.items = {}
        self.log = []
        self.ids = itertools.count(1)
        self.calls = Counter()
        self.token_valid_from = 0
        self.fail_download = None

    # ---- internals
    def _bump(self, ident):
        it = self.items[ident]
        it["version"] += 1
        self.log.append(ident)

    def _new(self, name, parent, mime, content=b"", mtime_ns=None):
        ident = f"id{next(self.ids):04d}"
        self.items[ident] = dict(id=ident, name=name, parent=parent, mime=mime, content=content,
                                 mtime=mtime_ns or time.time_ns(), version=0, trashed=False)
        self._bump(ident)
        return ident

    def _ritem(self, d):
        isf = d["mime"] == FOLDER
        native = d["mime"].startswith("application/vnd.google-apps.") and not isf
        md5 = None if (isf or native) else hashlib.md5(d["content"]).hexdigest()
        return RemoteItem(d["id"], d["name"], d["parent"], d["mime"], md5, len(d["content"]),
                          str(d["version"]), iso_from_ns(d["mtime"]))

    def _child(self, parent, name):
        for d in self.items.values():
            if d["parent"] == parent and d["name"] == name and not d["trashed"]:
                return d
        return None

    # ---- test helpers (act as "someone editing in the Drive web UI")
    def mkdirs(self, path):
        parent = "ROOT"
        for part in [x for x in path.split("/") if x]:
            d = self._child(parent, part)
            parent = d["id"] if d else self._new(part, parent, FOLDER)
        return parent

    def put(self, path, data, mime="application/octet-stream"):
        parent = self.mkdirs(os.path.dirname(path)) if "/" in path else "ROOT"
        name = os.path.basename(path)
        d = self._child(parent, name)
        if d:
            d["content"] = data; d["mtime"] = time.time_ns(); self._bump(d["id"])
            return d["id"]
        return self._new(name, parent, mime, data)

    def find(self, path):
        parent = "ROOT"; d = None
        for part in path.split("/"):
            d = self._child(parent, part)
            if not d:
                return None
            parent = d["id"]
        return d

    def remove(self, path):
        d = self.find(path); d["trashed"] = True; self._bump(d["id"])
        for c in self.items.values():
            if c["parent"] == d["id"] and not c["trashed"]:
                c["trashed"] = True; self._bump(c["id"])

    def rename(self, path, newpath):
        d = self.find(path)
        d["parent"] = self.mkdirs(os.path.dirname(newpath)) if "/" in newpath else "ROOT"
        d["name"] = os.path.basename(newpath); self._bump(d["id"])

    def read(self, path):
        d = self.find(path)
        return d["content"] if d else None

    def tree(self):
        out = {}
        def walk(pid, prefix):
            for d in self.items.values():
                if d["parent"] == pid and not d["trashed"]:
                    if d["mime"] == FOLDER:
                        out[prefix + d["name"] + "/"] = None
                        walk(d["id"], prefix + d["name"] + "/")
                    else:
                        out[prefix + d["name"]] = d["content"]
        walk("ROOT", "")
        return out

    # ---- interface used by the engine
    def get_item(self, ident):
        d = self.items.get(ident)
        return self._ritem(d) if d and not d["trashed"] else None

    def root_id(self, ref="root"):
        return "ROOT" if ref == "root" else ref

    def start_token(self):
        return str(len(self.log))

    def list_all(self):
        self.calls["list_all"] += 1
        for d in list(self.items.values()):
            if not d["trashed"]:
                yield self._ritem(d)

    def changes(self, token):
        self.calls["changes"] += 1
        if int(token) < self.token_valid_from:
            raise TokenExpired("gone")
        seen = []
        for ident in self.log[int(token):]:
            if ident not in seen:
                seen.append(ident)
        out = []
        for ident in seen:
            d = self.items[ident]
            out.append((ident, None if d["trashed"] else self._ritem(d)))
        return out, str(len(self.log))

    def download(self, ident, fileobj, progress=None, should_stop=None):
        self.calls["download"] += 1
        if self.fail_download:
            raise self.fail_download
        data = self.items[ident]["content"]
        fileobj.write(data)
        if progress:
            progress(len(data), len(data))

    def _read(self, path):
        with open(path, "rb") as h:
            return h.read()

    def upload_new(self, parent, name, path, modified_iso, size, progress=None, should_stop=None):
        self.calls["upload_new"] += 1
        ident = self._new(name, parent, "application/octet-stream", self._read(path), ns_from_iso(modified_iso))
        return self._ritem(self.items[ident])

    def upload_update(self, ident, path, modified_iso, size, progress=None, should_stop=None):
        self.calls["upload_update"] += 1
        d = self.items[ident]; d["content"] = self._read(path); d["mtime"] = ns_from_iso(modified_iso)
        self._bump(ident)
        return self._ritem(d)

    def create_folder(self, parent, name):
        self.calls["create_folder"] += 1
        return self._ritem(self.items[self._new(name, parent, FOLDER)])

    def move(self, ident, new_parent, old_parent, new_name):
        self.calls["move"] += 1
        d = self.items[ident]; d["parent"] = new_parent; d["name"] = new_name
        self._bump(ident)
        return self._ritem(d)

    def trash(self, ident):
        self.calls["trash"] += 1
        d = self.items[ident]; d["trashed"] = True; self._bump(ident)
