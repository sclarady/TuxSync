# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Randomised both-sides edits; after settling, both trees must be identical and no sync errors may occur."""
import os, random, shutil, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_engine import Env

NAMES = ["a", "b", "c", "d", "e"]
DIRS = ["", "x/", "y/", "x/z/"]


def rpath(rng):
    return rng.choice(DIRS) + rng.choice(NAMES) + rng.choice([".txt", ".md"])


class Fuzz(unittest.TestCase):
    def run_seed(self, seed):
        rng = random.Random(seed); e = Env(guard_min=10**6); self.addCleanup(e.cleanup)
        n = 0
        for rnd in range(12):
            for _ in range(rng.randint(1, 6)):
                n += 1; op = rng.choice(["lw", "lw", "ldel", "lmv", "ldirdel", "rw", "rw", "rdel", "rmv", "rdirmv"])
                p = rpath(rng)
                try:
                    if op == "lw": e.w(p, f"L{seed}-{n}")
                    elif op == "ldel" and (e.root / p).is_file(): (e.root / p).unlink()
                    elif op == "lmv" and (e.root / p).is_file():
                        q = rpath(rng); (e.root / q).parent.mkdir(parents=True, exist_ok=True)
                        if not (e.root / q).exists(): os.rename(e.root / p, e.root / q)
                    elif op == "ldirdel" and (e.root / "x").is_dir(): shutil.rmtree(e.root / "x")
                    elif op == "rw":
                        parts = p.split("/")
                        if not any(d.get("name") == parts[-1] and d["mime"] != "application/vnd.google-apps.folder" and False for d in e.drive.items.values()):
                            f = e.drive.find(p)
                            if not (f and f["mime"] == "application/vnd.google-apps.folder"): e.drive.put(p, f"R{seed}-{n}".encode())
                    elif op == "rdel" and e.drive.find(p): e.drive.remove(p)
                    elif op == "rmv" and e.drive.find(p) and e.drive.find(p)["mime"] != "application/vnd.google-apps.folder":
                        q = rpath(rng)
                        if not e.drive.find(q): e.drive.rename(p, q)
                    elif op == "rdirmv" and e.drive.find("y") and not e.drive.find("w"): e.drive.rename("y", "w")
                except (OSError, AttributeError, TypeError):
                    pass
            if rng.random() < 0.7:
                e.sync(approve_deletes=True)
        for _ in range(6):
            s = e.sync(approve_deletes=True)
        s = e.sync(approve_deletes=True)
        self.assertFalse(s.get("errors"), f"seed {seed}: errors {s}")
        remote = {k: v for k, v in e.drive.tree().items() if v is not None}
        self.assertEqual(e.local(), remote, f"seed {seed} did not converge")

    def test_many_seeds(self):
        for seed in range(150):
            with self.subTest(seed=seed):
                self.run_seed(seed)


if __name__ == "__main__":
    unittest.main()
