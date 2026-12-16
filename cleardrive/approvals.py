# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Per-item approval of held deletions.

The engine writes held.json (deletions it is waiting on) after every pass; the tray or CLI records the
user's decision per item in approvals.json; the next pass applies them. Files are replaced atomically and
read-modify-write cycles are serialised with a lock file, so the tray, CLI and daemon can all touch them.
"""
import fcntl
import json
import os
from contextlib import contextmanager

APPROVE, REJECT = "approve", "reject"

LABELS = {
    "trash-remote": "Move to Drive trash (you deleted it here)",
    "trash-remote-dir": "Move folder to Drive trash (you deleted it here)",
    "trash-local": "Move to recovery folder (deleted on Drive)",
    "trash-local-dir": "Remove empty folder here (deleted on Drive)",
    "rm-link": "Remove link file (deleted on Drive)",
}


def key(item):
    """Identity of a held deletion: path + action + the Drive item id, so a decision never applies to a different file."""
    return (item["path"], item["action"], item.get("ident", ""))


def _held_file(paths):
    return paths.state_dir / "held.json"


def _decisions_file(paths):
    return paths.state_dir / "approvals.json"


@contextmanager
def _locked(paths):
    paths.ensure()
    with open(paths.state_dir / "approvals.lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _read(path):
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, path)


def read_held(paths):
    return _read(_held_file(paths))


def write_held(paths, items):
    with _locked(paths):
        _write(_held_file(paths), items)


def load_decisions(paths):
    return {key(e): e["decision"] for e in _read(_decisions_file(paths)) if e.get("decision") in (APPROVE, REJECT)}


def decide(paths, items, decision):
    """Record `decision` (APPROVE or REJECT) for each held item."""
    if decision not in (APPROVE, REJECT):
        raise ValueError("decision must be 'approve' or 'reject'")
    with _locked(paths):
        current = {key(e): e for e in _read(_decisions_file(paths))}
        for item in items:
            current[key(item)] = dict(path=item["path"], action=item["action"],
                                      ident=item.get("ident", ""), decision=decision)
        _write(_decisions_file(paths), list(current.values()))


def prune(paths, planned_keys):
    """Forget decisions for deletions the engine no longer plans (done, or the file changed since)."""
    with _locked(paths):
        entries = _read(_decisions_file(paths))
        kept = [e for e in entries if key(e) in planned_keys]
        if len(kept) != len(entries):
            _write(_decisions_file(paths), kept)
