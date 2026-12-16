# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""tools/updates/publish-update.sh: builds a signed apt source that apt accepts, and refuses a mismatched key."""
import os, shutil, subprocess, tempfile, unittest, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools" / "updates"
NAME = "TuxSync Archive Signing Key <tuxsync@outlook.com>"


@unittest.skipUnless(all(shutil.which(t) for t in ("gpg", "gpgv", "dpkg-deb", "unzip")), "gpg/dpkg-deb/unzip missing")
class PublishUpdate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "gnupg"; self.home.mkdir(mode=0o700)
        (self.home / "gpg.conf").write_text("pinentry-mode loopback\npassphrase test\n")
        self.env = dict(os.environ, GNUPGHOME=str(self.home))

    def gpg(self, *args, env=None):
        return subprocess.run(["gpg", "--batch", *args], env=env or self.env, capture_output=True, check=True)

    def make_key(self, env=None, name=NAME):
        self.gpg("--quick-generate-key", name, "rsa2048", "sign", "never", env=env)
        return self.gpg("--export", name, env=env).stdout

    def release_folder(self, keyring_bytes, version="9.9.9"):
        rel = self.tmp / "release"; rel.mkdir()
        pkg = self.tmp / "pkg"
        (pkg / "DEBIAN").mkdir(parents=True)
        (pkg / "DEBIAN" / "control").write_text(
            f"Package: tuxsync\nVersion: {version}\nArchitecture: all\nMaintainer: t <t@t>\nDescription: t\n t\n")
        kr = pkg / "usr/share/keyrings/tuxsync-archive-keyring.gpg"; kr.parent.mkdir(parents=True)
        kr.write_bytes(keyring_bytes)
        subprocess.run(["dpkg-deb", "--root-owner-group", "-b", str(pkg), str(rel / f"tuxsync_{version}_all.deb")],
                       check=True, capture_output=True)
        with zipfile.ZipFile(rel / "TuxSync-website.zip", "w") as z:
            z.writestr("index.html", "<html></html>"); z.writestr("CNAME", "tuxsync.com\n")
        shutil.copy(TOOLS / "publish-update.sh", rel)
        return rel

    def test_builds_a_signed_source_that_verifies_against_the_key_in_the_deb(self):
        rel = self.release_folder(self.make_key())
        run = subprocess.run(["bash", str(rel / "publish-update.sh")], env=self.env, capture_output=True, text=True,
                             timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        site = rel / "TuxSync-website"
        self.assertTrue((site / "index.html").exists() and (site / "CNAME").exists())
        dist = site / "apt/dists/stable"
        packages = (dist / "main/binary-all/Packages").read_text()
        self.assertIn("Version: 9.9.9", packages)
        self.assertIn("Filename: pool/main/t/tuxsync/tuxsync_9.9.9_all.deb", packages)
        self.assertTrue((site / "apt/pool/main/t/tuxsync/tuxsync_9.9.9_all.deb").is_file())
        release = (dist / "Release").read_text()
        for line in ("Suite: stable", "Architectures: all", "Components: main", "main/binary-all/Packages.gz"):
            self.assertIn(line, release)
        keyring = self.tmp / "pkg/usr/share/keyrings/tuxsync-archive-keyring.gpg"
        for args in (["InRelease"], ["Release.gpg", "Release"]):
            check = subprocess.run(["gpgv", "--keyring", str(keyring), *[str(dist / a) for a in args]],
                                   capture_output=True)
            self.assertEqual(check.returncode, 0, check.stderr)

    def test_refuses_when_the_deb_carries_a_different_key(self):
        self.make_key()
        other = self.tmp / "other"; other.mkdir(mode=0o700)
        (other / "gpg.conf").write_text("pinentry-mode loopback\npassphrase x\n")
        foreign = self.make_key(env=dict(os.environ, GNUPGHOME=str(other)), name="Someone Else <x@example.com>")
        rel = self.release_folder(foreign)
        run = subprocess.run(["bash", str(rel / "publish-update.sh")], env=self.env, capture_output=True, text=True,
                             timeout=120)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("not your signing key", run.stdout)
        self.assertFalse((rel / "TuxSync-website" / "apt").exists())

    def test_key_setup_script_is_valid_bash(self):
        for name in ("setup-signing-key.sh", "publish-update.sh"):
            self.assertEqual(subprocess.run(["bash", "-n", str(TOOLS / name)]).returncode, 0, name)


if __name__ == "__main__":
    unittest.main()
