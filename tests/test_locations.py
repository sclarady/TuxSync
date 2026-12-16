# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
import tempfile, threading, unittest
from pathlib import Path
from cleardrive.config import Config
from cleardrive.locations import add_location, backup
from fake_drive import FakeDrive
class Locations(unittest.TestCase):
    def test_versions_and_missing(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'external'; p.mkdir(); f=p/'a'; f.write_text('first')
            cfg=Config(root=str(Path(d)/'main')); e=add_location(cfg,p); drive=FakeDrive(); stop=threading.Event()
            self.assertTrue(backup(e,drive,stop).startswith('Backup complete'))
            f.write_text('second'); backup(e,drive,stop)
            self.assertEqual(drive.read(e['name']+'/a'),b'first')
            f.unlink(); backup(e,drive,stop)
            self.assertEqual(drive.read(e['name']+'/a'),b'first')
            p.rmdir(); self.assertIn('unavailable',backup(e,drive,stop))
    def test_file_and_overlap(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a'; p.write_text('data'); cfg=Config(root=str(Path(d)/'main'))
            e=add_location(cfg,p); drive=FakeDrive(); backup(e,drive,threading.Event())
            self.assertEqual(drive.read(e['name']+'/a'),b'data')
            with self.assertRaises(ValueError): add_location(cfg,p)
    def test_migration_duplicates_and_isolation(self):
        from cleardrive.config import Paths
        from cleardrive.engine import Engine
        from cleardrive.locations import protected_ids
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'external'; p.mkdir(); (p/'.metadata-v2').write_text('new'); (p/'good').write_text('ok')
            cfg=Config(root=str(Path(d)/'main')); paths=Paths(Path(d)/'cfg',Path(d)/'data',Path(d)/'state'); cfg.save(paths)
            e=add_location(cfg,p); cfg.save(paths); drive=FakeDrive(); stop=threading.Event()
            dest=drive.mkdirs(e['name']); drive._new('.metadata-v2',dest,'application/octet-stream',b'old'); drive._new('.metadata-v2',dest,'application/octet-stream',b'older')
            self.assertTrue(backup(e,drive,stop,paths).startswith('Backup complete'))
            self.assertEqual(protected_ids(paths)[e['name']],dest)
            self.assertEqual(drive.find('external')['id'],dest)
            self.assertEqual(drive.read('external/good'),b'ok')
            self.assertIn('uploaded=0',backup(e,drive,stop,paths))
            Engine(cfg,paths,drive).sync_once()
            self.assertFalse((Path(cfg.root)/'external').exists())
    def test_partial_and_exclusions(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'external'; p.mkdir(); (p/'bad').mkdir(); (p/'good').write_text('ok'); (p/'skip.tmp').write_text('skip')
            cfg=Config(root=str(Path(d)/'main')); e=add_location(cfg,p); e['exclusions']=['*.tmp']; drive=FakeDrive()
            dest=drive.mkdirs(e['name']); drive.mkdirs(e['name']+'/bad'); drive._new('bad',dest,'application/vnd.google-apps.folder')
            result=backup(e,drive,threading.Event())
            self.assertIn('Partial backup',result); self.assertIn('failed=1',result); self.assertIn('skipped=1',result)
            self.assertEqual(drive.read(e['name']+'/good'),b'ok')
