# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""The website source (website/), its GitHub Pages files, and the links to it from the app."""
import re, sys, unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SRC))
from cleardrive import about

SITE = SRC / "website"


class Website(unittest.TestCase):
    def test_pages_files_for_github(self):
        self.assertEqual((SITE / "CNAME").read_text().strip(), "tuxsync.com")
        self.assertTrue((SITE / ".nojekyll").exists())
        for name in ("index.html", "privacy.html", "style.css", "TuxSync-User-Guide.pdf"):
            self.assertTrue((SITE / name).is_file(), name)

    def test_app_urls_match_the_site(self):
        self.assertEqual(about.WEBSITE_URL, "https://tuxsync.com")
        self.assertEqual(about.PRIVACY_URL, "https://tuxsync.com/privacy.html")
        text = about.about_text()
        self.assertIn(about.WEBSITE_URL, text); self.assertIn(about.PRIVACY_URL, text)

    def test_homepage_links_privacy_policy_and_names_the_app(self):
        home = (SITE / "index.html").read_text()
        self.assertIn('href="privacy.html"', home); self.assertIn("TuxSync", home)
        self.assertIn('rel="canonical" href="https://tuxsync.com/"', home)

    def test_privacy_policy_has_the_required_statements(self):
        p = (SITE / "privacy.html").read_text()
        for needle in ("Google API Services User Data Policy", "Limited Use", "sign out", "GitHub"):
            self.assertIn(needle.lower(), p.lower())
        self.assertIn('rel="canonical" href="https://tuxsync.com/privacy.html"', p)

    def test_support_email_is_on_every_page_and_shielded_from_cloudflare(self):
        for f in ("index.html", "privacy.html"):
            page = (SITE / f).read_text()
            self.assertIn(f'<!--email_off--><a href="mailto:{about.CONTACT_EMAIL}">', page, f)
            self.assertIn("<!--/email_off-->", page)
        self.assertIn(about.CONTACT_EMAIL, about.about_text())
        self.assertIn(f"<{about.CONTACT_EMAIL}>", (SRC / "packaging" / "build-deb.sh").read_text())

    def test_only_expected_placeholders_remain(self):
        """Nothing may be left as an unfilled placeholder."""
        left = set()
        for f in ("index.html", "privacy.html"):
            left |= set(re.findall(r"\[[A-Z][A-Z -]+\]", (SITE / f).read_text()))
        self.assertEqual(left, set(), left)
        home = (SITE / "index.html").read_text()
        self.assertNotIn("VERSION", home)             # the install command must not carry a version placeholder
        self.assertNotIn("DOWNLOAD-LINK", home)

    def test_download_button_points_at_this_version(self):
        from cleardrive import __version__
        home = (SITE / "index.html").read_text()
        self.assertIn(f'href="tuxsync_{__version__}_all.deb"', home)
        self.assertNotIn("coming soon", home.lower())

    def test_email_copy_hint_is_kept(self):
        for f in ("index.html", "privacy.html"):
            self.assertIn("Copy and paste the email address manually", (SITE / f).read_text(), f)

    def test_terms_page_exists_and_is_linked_from_every_page(self):
        terms = (SITE / "terms.html").read_text()
        self.assertIn('rel="canonical" href="https://tuxsync.com/terms.html"', terms)
        for needle in ("GNU General Public License", "as is", "backups", "not affiliated with"):
            self.assertIn(needle.lower(), terms.lower())
        for f in ("index.html", "privacy.html", "terms.html"):
            page = (SITE / f).read_text()
            self.assertIn('<a href="terms.html">Terms</a>', page, f)
            self.assertIn('<a href="terms.html">Terms of service</a>', page, f)
            self.assertIn(f'<!--email_off--><a href="mailto:{about.CONTACT_EMAIL}">', page, f)


if __name__ == "__main__":
    unittest.main()
