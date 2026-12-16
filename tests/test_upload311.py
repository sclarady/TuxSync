# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
import unittest
from types import SimpleNamespace
from cleardrive.drive import configure_transport, GoogleDrive, CHUNK

class UploadTests(unittest.TestCase):
    def test_308_not_redirect(self):
        h = SimpleNamespace(redirect_codes={301,302,303,307,308})
        self.assertIs(configure_transport(h), h)
        self.assertEqual(h.redirect_codes, {301,302,303,307})

    def test_multiple_chunks(self):
        for size in (8*1024**2,14*1024**2,100*1024**2,1024**3):
            with self.subTest(size=size):
                class Request:
                    done=0
                    def next_chunk(self,num_retries):
                        self.done=min(size,self.done+CHUNK)
                        return SimpleNamespace(resumable_progress=self.done), ({'id':'1','name':'file','mimeType':'application/octet-stream','size':str(size)} if self.done==size else None)
                progress=[]
                item=GoogleDrive(None)._run_upload(Request(),size,lambda a,b:progress.append((a,b)),None)
                self.assertEqual(item.size,size)
                self.assertEqual(progress[-1],(size,size))
