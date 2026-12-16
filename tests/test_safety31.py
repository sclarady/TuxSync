# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
import unittest
from unittest.mock import patch
from test_engine import Env
from cleardrive.engine import SyncError

class Safety(unittest.TestCase):
    def test_scan_failure(self):
        e=Env(); self.addCleanup(e.cleanup)
        e.w('a','a'); e.sync()
        with patch('cleardrive.engine.os.scandir', side_effect=PermissionError('denied')):
            with self.assertRaises(SyncError): e.sync()
        self.assertEqual(e.drive.read('a'),b'a')
    def test_preview_database(self):
        e=Env(); self.addCleanup(e.cleanup)
        e.w('a','a'); e.sync(); before=e.paths.db.read_bytes()
        e.drive.put('b',b'b'); e.sync(dry_run=True)
        self.assertEqual(before,e.paths.db.read_bytes())
    def test_default_no_delete(self):
        e=Env(propagate_deletes=False); self.addCleanup(e.cleanup)
        e.w('a','a'); e.sync(); (e.root/'a').unlink(); e.sync()
        self.assertEqual(e.drive.read('a'),b'a')
