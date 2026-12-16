# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Google refusals with a known fix are said in plain words: Drive API off, Drive permission not granted."""
import io, json, sys, unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_engine import Env
from cleardrive import drive as drv
from cleardrive.runner import Runner
from cleardrive import tray

try:
    import httplib2
    from googleapiclient.errors import HttpError
except ImportError:                                          # pragma: no cover - the Google libraries are a dependency
    HttpError = None

API_OFF = {"error": {"code": 403, "status": "PERMISSION_DENIED",
                     "message": "Google Drive API has not been used in project 839086895862 before or it is disabled.",
                     "errors": [{"reason": "accessNotConfigured", "domain": "usageLimits"}],
                     "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "SERVICE_DISABLED"}]}}
NO_SCOPE = {"error": {"code": 403, "status": "PERMISSION_DENIED",
                      "message": "Request had insufficient authentication scopes.",
                      "errors": [{"reason": "insufficientPermissions"}],
                      "details": [{"reason": "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}]}}
RATE = {"error": {"code": 403, "message": "Rate limit", "errors": [{"reason": "userRateLimitExceeded"}]}}


def http_error(body, status=403):
    resp = httplib2.Response({"status": status})
    return HttpError(resp, json.dumps(body).encode(), uri="https://www.googleapis.com/drive/v3/files/root")


@unittest.skipIf(HttpError is None, "google-api-python-client not installed")
class Explain(unittest.TestCase):
    def test_drive_api_off_names_the_project_and_what_to_do(self):
        f = drv.explain(http_error(API_OFF))
        self.assertIsInstance(f, drv.DriveSetupError)
        self.assertIn("839086895862", str(f)); self.assertIn("turned off", str(f))
        self.assertIn("tuxsync@outlook.com", str(f)); self.assertIn("Your files are safe", str(f))

    def test_missing_drive_permission_says_which_box_to_tick(self):
        f = drv.explain(http_error(NO_SCOPE))
        self.assertIsInstance(f, drv.DriveAccessNotGranted)
        self.assertIsInstance(f, drv.AuthRequired)                  # signing in again fixes it
        self.assertIn("tick the box", str(f))

    def test_oauthlib_scope_warning_becomes_the_same_message(self):
        f = drv.explain(Warning('Scope has changed from "https://www.googleapis.com/auth/drive" to "".'))
        self.assertIsInstance(f, drv.DriveAccessNotGranted)

    def test_other_errors_are_left_alone(self):
        self.assertIsNone(drv.explain(http_error(RATE)))
        self.assertIsNone(drv.explain(http_error({"error": {"code": 500}}, status=500)))
        self.assertIsNone(drv.explain(OSError("offline")))
        self.assertIsNone(drv.explain(Warning("something else")))

    def test_identity_raises_the_plain_error_instead_of_returning_none(self):
        gd = drv.GoogleDrive(paths=None)
        api = mock.MagicMock()
        api.about.return_value.get.return_value.execute.side_effect = http_error(API_OFF)
        gd._api = api
        with self.assertRaises(drv.DriveSetupError):
            gd.identity()
        api.about.return_value.get.return_value.execute.side_effect = http_error(RATE)
        self.assertIsNone(gd.identity())                            # unknown refusals still never block syncing

    def test_sign_in_flow_with_the_box_unticked_raises_access_not_granted(self):
        e = Env(); self.addCleanup(e.cleanup)
        client = e.paths.config_dir / "client_secret.json"
        client.parent.mkdir(parents=True, exist_ok=True)
        client.write_text(json.dumps({"installed": {"client_id": "x.apps.googleusercontent.com", "client_secret": "s",
                                                    "auth_uri": "https://a", "token_uri": "https://t"}}))
        flow = mock.MagicMock()
        flow.run_local_server.side_effect = Warning('Scope has changed from "https://www.googleapis.com/auth/drive" to "".')
        with mock.patch("google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file", return_value=flow):
            with self.assertRaises(drv.DriveAccessNotGranted):
                drv.GoogleDrive(e.paths, interactive=True, open_browser=False).credentials()
        self.assertFalse(e.paths.token.exists())


@unittest.skipIf(HttpError is None, "google-api-python-client not installed")
class RunnerAndCard(unittest.TestCase):
    def runner_with_error(self, exc):
        e = Env(); self.addCleanup(e.cleanup)
        e.drive.root_id = mock.Mock(side_effect=exc)
        r = Runner(e.cfg, e.paths, lambda: e.drive)
        self.assertFalse(r._pass())
        return r

    def test_api_off_shows_a_clear_card_not_offline(self):
        r = self.runner_with_error(http_error(API_OFF))
        self.assertEqual(r.status["state"], "error"); self.assertTrue(r.status.get("setup_error"))
        self.assertFalse(r.auth_failed)
        card = tray.summarize(r.status)
        self.assertEqual(card["head"], "Google Drive access is turned off")
        self.assertIn("839086895862", card["sub"]); self.assertNotIn("HttpError", card["line"])
        self.assertTrue(card["sub"].startswith("Google refuses every request"))      # the heading is not repeated

    def test_missing_permission_asks_for_a_sign_in_with_the_box_ticked(self):
        r = self.runner_with_error(http_error(NO_SCOPE))
        self.assertTrue(r.auth_failed); self.assertTrue(r.status.get("access_missing"))
        card = tray.summarize(r.status)
        self.assertEqual(card["head"], "Drive access not given"); self.assertIn("tick the box", card["sub"])

    def test_a_good_pass_clears_the_flags(self):
        e = Env(); self.addCleanup(e.cleanup)
        r = Runner(e.cfg, e.paths, lambda: e.drive)
        r._set(setup_error=True, access_missing=True, error="x", state="error")
        self.assertTrue(r._pass())
        self.assertFalse(r.status["setup_error"]); self.assertFalse(r.status["access_missing"])

    def test_cli_prints_the_plain_message_without_a_traceback(self):
        from cleardrive import cli
        with mock.patch.object(cli, "cmd_about", side_effect=http_error(API_OFF)), \
             mock.patch.object(cli, "setup_logging"):
            err = io.StringIO()
            with redirect_stderr(err):
                code = cli.main(["about"])
        self.assertEqual(code, 2)
        self.assertIn("Google Drive access is turned off", err.getvalue()); self.assertNotIn("Traceback", err.getvalue())


if __name__ == "__main__":
    unittest.main()
