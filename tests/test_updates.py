# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""The 'new version available' notice: once a day, nothing personal sent, the right way to update suggested."""
import json, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cleardrive import __version__, updates
from cleardrive.config import Config, Paths

SRC = Path(__file__).resolve().parent.parent


def tmp_paths(test):
    d = tempfile.TemporaryDirectory(); test.addCleanup(d.cleanup)
    base = Path(d.name)
    return Paths(base / "config", base / "data", base / "state")


def bump(v, by=1):
    t = list(updates.version_tuple(v)); t[-1] += by
    return ".".join(map(str, t))


class Versions(unittest.TestCase):
    def test_numeric_comparison(self):
        self.assertTrue(updates.is_newer("3.10.10", "3.10.9"))
        self.assertTrue(updates.is_newer("3.11", "3.10.99"))
        self.assertFalse(updates.is_newer("3.10.9", "3.10.10"))
        self.assertFalse(updates.is_newer("3.10.10", "3.10.10"))
        self.assertFalse(updates.is_newer("", "3.10.10")); self.assertFalse(updates.is_newer("soon", "1"))

    def test_clean_rejects_junk_and_unsafe_links(self):
        self.assertIsNone(updates.clean(None)); self.assertIsNone(updates.clean({"version": "x"}))
        self.assertEqual(updates.clean({"version": "9.0", "url": "javascript:alert(1)"})["url"], updates.DOWNLOAD_PAGE)
        self.assertEqual(updates.clean({"version": "9.0", "url": "https://tuxsync.com/x"}),
                         {"version": "9.0", "url": "https://tuxsync.com/x"})


class Check(unittest.TestCase):
    def test_once_a_day_and_only_newer_versions(self):
        paths = tmp_paths(self)
        calls = []
        def fetcher():
            calls.append(1); return {"version": bump(__version__), "url": "https://tuxsync.com/#download"}
        self.assertEqual(updates.check(paths, now=1000, fetcher=fetcher)["version"], bump(__version__))
        updates.check(paths, now=1000 + 3600, fetcher=fetcher)
        self.assertEqual(len(calls), 1)                                   # cached for a day
        updates.check(paths, now=1000 + updates.CHECK_EVERY, fetcher=fetcher)
        self.assertEqual(len(calls), 2)
        same = lambda: {"version": __version__, "url": "https://tuxsync.com/"}
        self.assertIsNone(updates.check(paths, now=1, fetcher=same, force=True))

    def test_offline_is_retried_in_an_hour_and_keeps_the_last_answer(self):
        paths = tmp_paths(self)
        updates.check(paths, now=0, fetcher=lambda: {"version": bump(__version__), "url": "https://tuxsync.com/"})
        def offline(): raise OSError("no network")
        t = updates.CHECK_EVERY
        self.assertIsNotNone(updates.check(paths, now=t, fetcher=offline))   # last known answer still shown
        ok = mock.Mock(return_value={"version": bump(__version__, 2), "url": "https://tuxsync.com/"})
        updates.check(paths, now=t + 600, fetcher=ok); ok.assert_not_called()
        self.assertEqual(updates.check(paths, now=t + updates.RETRY_AFTER_FAILURE, fetcher=ok)["version"], bump(__version__, 2))

    def test_notifies_once_per_version(self):
        paths = tmp_paths(self)
        self.assertTrue(updates.should_notify(paths, "9.9")); updates.mark_notified(paths, "9.9")
        self.assertFalse(updates.should_notify(paths, "9.9")); self.assertTrue(updates.should_notify(paths, "9.10"))

    def test_fetch_sends_nothing_personal(self):
        seen = {}
        class Resp:
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s, n): return json.dumps({"version": "9.9", "url": "https://tuxsync.com/"}).encode()
        def urlopen(req, timeout):
            seen["url"], seen["headers"], seen["data"] = req.full_url, dict(req.header_items()), req.data
            return Resp()
        with mock.patch("urllib.request.urlopen", urlopen):
            self.assertEqual(updates.fetch()["version"], "9.9")
        self.assertEqual(seen["url"], "https://tuxsync.com/latest.json"); self.assertIsNone(seen["data"])
        self.assertEqual(set(k.lower() for k in seen["headers"]), {"user-agent", "cache-control"})


class HowToUpdate(unittest.TestCase):
    def test_source_detection(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        f = Path(d.name) / "tuxsync.sources"
        self.assertFalse(updates.apt_source_enabled(f))
        f.write_text("Types: deb\nURIs: https://tuxsync.com/apt\nSuites: stable\nComponents: main\n")
        self.assertTrue(updates.apt_source_enabled(f))
        f.write_text(f.read_text() + "Enabled: no\n")
        self.assertFalse(updates.apt_source_enabled(f))

    def test_opens_the_software_updater_or_the_download_page(self):
        popen, browse = mock.Mock(), mock.Mock()
        latest = {"version": "9.9", "url": "https://tuxsync.com/#download"}
        self.assertEqual(updates.open_updater(latest, True, ["plasma-discover", "--mode", "update"], popen, browse),
                         "plasma-discover"); browse.assert_not_called()
        self.assertEqual(updates.open_updater(latest, False, ["plasma-discover"], popen, browse), latest["url"])
        browse.assert_called_once_with(latest["url"])
        self.assertIn("software updates", updates.how_to_update(True, ["mintupdate"]))
        self.assertIn("tuxsync.com", updates.how_to_update(False, None))

    def test_setting_defaults_on_and_is_saved(self):
        paths = tmp_paths(self)
        c = Config(); self.assertTrue(c.check_updates)
        c.check_updates = False; c.save(paths)
        self.assertFalse(Config.load(paths).check_updates)


class Website(unittest.TestCase):
    def test_latest_json_names_this_version(self):
        data = json.loads((SRC / "website" / "latest.json").read_text())
        self.assertEqual(data["version"], __version__)
        self.assertTrue(data["url"].startswith("https://tuxsync.com/"))

    def test_privacy_policy_mentions_the_update_check(self):
        p = (SRC / "website" / "privacy.html").read_text()
        self.assertIn("latest.json", p); self.assertIn("update", p.lower())


if __name__ == "__main__":
    unittest.main()
