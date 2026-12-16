# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""TuxSync is released under the GNU GPL version 3: the licence file, notices and source headers must all say so."""
import re, sys, unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SRC))
from cleardrive import about


class Licence(unittest.TestCase):
    def test_licence_file_is_the_full_gpl3(self):
        text = (SRC / "LICENSE").read_text()
        self.assertIn("GNU GENERAL PUBLIC LICENSE", text); self.assertIn("Version 3, 29 June 2007", text)
        self.assertIn("END OF TERMS AND CONDITIONS", text)
        self.assertGreater(len(text.splitlines()), 600)
        system = Path("/usr/share/common-licenses/GPL-3")
        if system.is_file():
            self.assertEqual(text.strip(), system.read_text().strip())

    def test_about_text_names_the_licence(self):
        self.assertIn("General Public License, version 3", about.LICENSE_NAME)
        self.assertIn("Licence: " + about.LICENSE_NAME, about.about_text())
        self.assertIn("no warranty", about.LICENSE_NOTICE)

    def test_package_copyright_file_is_gpl3_not_reserved(self):
        sh = (SRC / "packaging" / "build-deb.sh").read_text()
        self.assertIn("License: GPL-3", sh); self.assertNotIn("All-rights-reserved", sh)
        self.assertIn('"$ROOT/LICENSE"', sh)

    def test_project_metadata_and_readme(self):
        self.assertIn("GPL-3.0-only", (SRC / "pyproject.toml").read_text())
        self.assertIn("GNU General Public License, version 3", (SRC / "README.md").read_text())

    def test_every_source_file_has_a_licence_line(self):
        missing = []
        for folder in ("cleardrive", "tools", "tests"):
            for p in sorted((SRC / folder).glob("*.py")):
                head = "\n".join(p.read_text().splitlines()[:4])
                if "SPDX-License-Identifier: GPL-3.0-only" not in head:
                    missing.append(str(p.relative_to(SRC)))
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
