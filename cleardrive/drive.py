# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 Shawn M. Clarady
"""Google Drive access layer.

The sync engine only talks to the small interface implemented by `GoogleDrive`
(and by the in-memory fake used in tests). Google libraries are imported lazily
so the engine can be tested without them.
"""
import json
import mimetypes
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

FOLDER = "application/vnd.google-apps.folder"
SCOPES = ["https://www.googleapis.com/auth/drive"]
CHUNK = 8 * 1024 * 1024
SIMPLE_UPLOAD_MAX = 5 * 1024 * 1024

NATIVE_EXT = {
    "document": ".gdoc", "spreadsheet": ".gsheet", "presentation": ".gslides",
    "drawing": ".gdraw", "form": ".gform", "site": ".gsite", "map": ".gmap",
    "jam": ".gjam", "script": ".gscript", "shortcut": ".glink",
}


def link_ext(mime):
    return NATIVE_EXT.get(mime.rsplit(".", 1)[-1], ".glink")


def iso_from_ns(ns):
    dt = datetime.fromtimestamp(ns / 1e9, timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def ns_from_iso(s):
    if not s:
        return None
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1e9)


@dataclass
class RemoteItem:
    id: str
    name: str
    parent: str
    mime: str
    md5: str = None
    size: int = 0
    version: str = ""
    modified: str = ""
    target: str = None

    @property
    def kind(self):
        if self.mime == FOLDER:
            return "dir"
        if self.mime.startswith("application/vnd.google-apps."):
            return "link"
        return "file"

    @property
    def url(self):
        return "https://drive.google.com/open?id=" + (self.target or self.id)


class AuthRequired(Exception):
    pass


class SignInRequired(AuthRequired):
    """The user has to sign in (first run, or the saved sign-in expired or was revoked)."""


BUNDLED_CLIENT = Path(__file__).with_name("client_secret.json")


class TokenExpired(Exception):
    pass


class DriveSetupError(Exception):
    """Google refuses Drive requests for a reason that signing in again cannot fix (the Drive API is off)."""


class DriveAccessNotGranted(AuthRequired):
    """Signed in, but Google gave no access to the user's Drive (the box on Google's page was left unticked)."""


ACCESS_NOT_GRANTED = ("You signed in, but TuxSync was not given access to your Google Drive. Sign in again and, on "
                      "Google's page, tick the box \"See, edit, create, and delete all of your Google Drive files\" "
                      "before you click Continue.")


def drive_api_off_message(project=None):
    from .about import CONTACT_EMAIL
    where = f" (project {project})" if project else ""
    return ("Google Drive access is turned off: Google refuses every request from the Google Cloud project this copy "
            f"of TuxSync signs in with{where}. Your files are safe and nothing was changed. "
            f"If you installed TuxSync from tuxsync.com, please report this to {CONTACT_EMAIL}. If you use your own "
            "Google client, enable the Google Drive API in its Google Cloud project, wait a few minutes, and try again.")


def _error_text_and_reasons(exc):
    content = getattr(exc, "content", b"") or b""
    if isinstance(content, bytes):
        content = content.decode("utf-8", "replace")
    reasons = set()
    try:
        err = json.loads(content).get("error") or {}
        reasons.add(str(err.get("status", "")))
        for e in err.get("errors") or []:
            reasons.add(str(e.get("reason", "")))
        for d in err.get("details") or []:
            reasons.add(str(d.get("reason", "")))
    except (ValueError, AttributeError, TypeError):
        pass
    return f"{content} {exc}", reasons


def explain(exc):
    """The same problem in plain words, as DriveSetupError or DriveAccessNotGranted, when it has a known fix; else None."""
    if isinstance(exc, (DriveSetupError, DriveAccessNotGranted)):
        return exc
    if isinstance(exc, Warning) and "Scope has changed" in str(exc):
        return DriveAccessNotGranted(ACCESS_NOT_GRANTED)
    try:
        status = int(getattr(getattr(exc, "resp", None), "status", 0) or 0)
    except (TypeError, ValueError):
        status = 0
    if status != 403:
        return None
    text, reasons = _error_text_and_reasons(exc)
    if reasons & {"accessNotConfigured", "SERVICE_DISABLED"} or "has not been used in project" in text:
        m = re.search(r"project (\d+)", text)
        return DriveSetupError(drive_api_off_message(m.group(1) if m else None))
    if (reasons & {"insufficientPermissions", "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}
            or "insufficient authentication scopes" in text.lower()):
        return DriveAccessNotGranted(ACCESS_NOT_GRANTED)
    return None


def configure_transport(http):
    # Drive resumable uploads use 308 as an acknowledgement, not a redirect.
    http.redirect_codes = set(http.redirect_codes) - {308}
    return http


def credentials_json(creds):
    """The saved-sign-in text for ``creds``. Does not rely on Credentials.to_json, which older google-auth lacks."""
    to_json = getattr(creds, "to_json", None)
    if callable(to_json):
        return to_json()
    data = {"type": "authorized_user", "token": getattr(creds, "token", None),
            "refresh_token": getattr(creds, "refresh_token", None), "token_uri": getattr(creds, "token_uri", None),
            "client_id": getattr(creds, "client_id", None), "client_secret": getattr(creds, "client_secret", None),
            "scopes": list(getattr(creds, "scopes", None) or SCOPES)}
    expiry = getattr(creds, "expiry", None)
    if expiry is not None:
        data["expiry"] = expiry.strftime("%Y-%m-%dT%H:%M:%SZ")
    if not data["refresh_token"]:
        raise AuthRequired(f"Google did not return a usable sign-in ({type(creds).__name__} has no refresh token). "
                           "Try again; if it keeps happening, report the Python and google-auth versions.")
    return json.dumps(data, indent=2)


class GoogleDrive:
    FIELDS = "id,name,mimeType,parents,md5Checksum,size,version,modifiedTime,shortcutDetails(targetId)"

    def __init__(self, paths, interactive=False, open_browser=True, token_path=None):
        self.paths = paths
        self.interactive = interactive
        self.open_browser = open_browser
        self._token_path = Path(token_path) if token_path else None   # a pending path lets a new sign-in be tried safely
        self._api = None

    @property
    def token_path(self):
        return self._token_path or self.paths.token

    # -- auth -------------------------------------------------------------
    def client_file(self):
        """OAuth client used for sign-in: the user's own override if present, else the one bundled with the app."""
        if self.paths.client_secret.exists():
            return self.paths.client_secret
        if BUNDLED_CLIENT.exists():
            return BUNDLED_CLIENT
        return None

    def signed_in(self):
        return self.token_path.exists()

    def _no_client(self):
        return AuthRequired("This build has no Google client ID. Put your Desktop-app OAuth client file at "
                            f"{BUNDLED_CLIENT} (before installing) or run: tuxsync setup --client-secret FILE")

    def credentials(self):
        if not self.interactive and not self.token_path.exists():
            raise SignInRequired("Not signed in. Open TuxSync and choose Sign in with Google (or run: tuxsync auth).")
        if self.interactive and not self.token_path.exists() and self.client_file() is None:
            raise self._no_client()
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from google.auth.exceptions import RefreshError
        creds = None
        if self.token_path.exists():
            try:
                creds = Credentials.from_authorized_user_file(str(self.token_path), SCOPES)
            except (ValueError, KeyError):            # empty or damaged file: ask for a fresh sign-in, do not loop "offline"
                creds = None
                if not self.interactive:
                    raise SignInRequired("The saved sign-in file is damaged or empty. "
                                         "Open TuxSync and choose Sign in with Google (or run: tuxsync auth).")
        if creds and not creds.valid and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError:
                creds = None
        if not creds or not creds.valid:
            if not self.interactive:
                raise SignInRequired("Not signed in (the sign-in expired or was revoked). "
                                     "Open TuxSync and choose Sign in with Google (or run: tuxsync auth).")
            client = self.client_file()
            if client is None:
                raise self._no_client()
            from google_auth_oauthlib.flow import InstalledAppFlow
            flow = InstalledAppFlow.from_client_secrets_file(str(client), SCOPES)
            try:
                creds = flow.run_local_server(port=0, open_browser=self.open_browser, prompt="select_account consent")
            except Warning as w:                       # oauthlib: Google granted fewer permissions than asked for
                friendly = explain(w)
                if friendly is None:
                    raise
                raise friendly from None
        self.paths.ensure()
        text = credentials_json(creds)
        try:
            unchanged = self.token_path.read_text() == text
        except OSError:
            unchanged = False
        if not unchanged:                              # replace atomically, so a reader never sees a half-written file
            tmp = self.token_path.with_name(self.token_path.name + ".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as h:
                h.write(text)
            os.replace(tmp, self.token_path)
        return creds

    @property
    def api(self):
        if self._api is None:
            creds = self.credentials()
            import httplib2
            import google_auth_httplib2
            from googleapiclient.discovery import build
            http = google_auth_httplib2.AuthorizedHttp(creds, http=configure_transport(httplib2.Http(timeout=60)))
            self._api = build("drive", "v3", http=http, cache_discovery=False)
        return self._api

    def identity(self):
        """Who is signed in: {'id', 'email', 'name'}, or None if Google does not say (never blocks syncing).

        Raises DriveSetupError or DriveAccessNotGranted when Google refuses for a reason with a known fix."""
        from googleapiclient.errors import HttpError
        try:
            about = self.api.about().get(fields="user(displayName,emailAddress,permissionId)").execute(num_retries=3)
        except HttpError as exc:
            friendly = explain(exc)
            if friendly is not None:                   # signing in again or waiting will not help: say why
                raise friendly from None
            return None
        user = about.get("user") or {}
        ident = user.get("permissionId") or user.get("emailAddress")
        if not ident:
            return None
        return {"id": str(ident), "email": user.get("emailAddress", ""), "name": user.get("displayName", "")}

    # -- helpers ----------------------------------------------------------
    def _item(self, f):
        parents = f.get("parents") or [None]
        return RemoteItem(
            id=f["id"], name=f["name"], parent=parents[0], mime=f["mimeType"],
            md5=f.get("md5Checksum"), size=int(f.get("size") or 0),
            version=str(f.get("version", "")), modified=f.get("modifiedTime", ""),
            target=(f.get("shortcutDetails") or {}).get("targetId"),
        )

    # -- interface used by the engine ------------------------------------
    def get_item(self, ident):
        f = self.api.files().get(fileId=ident, fields=self.FIELDS + ",trashed").execute(num_retries=2)
        if f.get("trashed"):
            return None
        return self._item(f)

    def root_id(self, ref="root"):
        return self.api.files().get(fileId=ref, fields="id").execute(num_retries=5)["id"]

    def start_token(self):
        return self.api.changes().getStartPageToken().execute(num_retries=5)["startPageToken"]

    def list_all(self):
        page = None
        while True:
            r = self.api.files().list(
                q="trashed = false", spaces="drive", corpora="user", pageSize=1000, pageToken=page,
                fields=f"nextPageToken,files({self.FIELDS})").execute(num_retries=5)
            for f in r.get("files", []):
                yield self._item(f)
            page = r.get("nextPageToken")
            if not page:
                return

    def changes(self, token):
        """Return ([(file_id, RemoteItem|None)], new_token). None = removed/trashed."""
        from googleapiclient.errors import HttpError
        out = []
        page = token
        while True:
            try:
                r = self.api.changes().list(
                    pageToken=page, spaces="drive", includeRemoved=True, restrictToMyDrive=True, pageSize=1000,
                    fields=f"nextPageToken,newStartPageToken,changes(fileId,removed,file({self.FIELDS},trashed))"
                ).execute(num_retries=5)
            except HttpError as e:
                if e.resp.status in (400, 404, 410):
                    raise TokenExpired(str(e))
                raise
            for c in r.get("changes", []):
                f = c.get("file")
                if c.get("removed") or not f or f.get("trashed"):
                    out.append((c["fileId"], None))
                else:
                    out.append((c["fileId"], self._item(f)))
            if "nextPageToken" in r:
                page = r["nextPageToken"]
            else:
                return out, r["newStartPageToken"]

    def download(self, file_id, fileobj, progress=None, should_stop=None):
        from googleapiclient.errors import HttpError
        from googleapiclient.http import MediaIoBaseDownload
        req = self.api.files().get_media(fileId=file_id)
        dl = MediaIoBaseDownload(fileobj, req, chunksize=CHUNK)
        done = False
        got = 0
        while not done:
            if should_stop and should_stop():
                raise InterruptedError("stopped")
            try:
                status, done = dl.next_chunk(num_retries=5)
            except HttpError as exc:
                # Drive answers "416 Range not satisfiable" to the very first ranged request for a zero-byte file
                # ("Content-Range: bytes */0"). Newer google libraries handle that themselves; older ones raise.
                # Only a first-chunk 416 that says the size is zero (or says nothing) means "empty file"; the
                # caller still verifies the checksum afterwards.
                resp = getattr(exc, "resp", None)
                size_note = (resp.get("content-range", "") if resp is not None else "").strip()
                if getattr(resp, "status", None) == 416 and got == 0 and (not size_note or size_note.endswith("/0")):
                    if progress:
                        progress(0, 0)
                    return
                raise
            if status:
                got = int(status.resumable_progress)
                if progress:
                    progress(got, int(status.total_size or 0))

    def _media(self, path, size):
        from googleapiclient.http import MediaFileUpload
        mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if size <= SIMPLE_UPLOAD_MAX:
            return MediaFileUpload(path, mimetype=mime, resumable=False)
        return MediaFileUpload(path, mimetype=mime, resumable=True, chunksize=CHUNK)

    def _run_upload(self, req, size, progress, should_stop):
        if size <= SIMPLE_UPLOAD_MAX:
            res = req.execute(num_retries=5)
        else:
            res = None
            while res is None:
                if should_stop and should_stop():
                    raise InterruptedError("stopped")
                status, res = req.next_chunk(num_retries=5)
                if progress and status:
                    progress(int(status.resumable_progress), size)
        if progress:
            progress(size, size)
        return self._item(res)

    def upload_new(self, parent_id, name, path, modified_iso, size, progress=None, should_stop=None):
        body = {"name": name, "parents": [parent_id], "modifiedTime": modified_iso}
        req = self.api.files().create(body=body, media_body=self._media(path, size), fields=self.FIELDS)
        return self._run_upload(req, size, progress, should_stop)

    def upload_update(self, file_id, path, modified_iso, size, progress=None, should_stop=None):
        req = self.api.files().update(fileId=file_id, body={"modifiedTime": modified_iso},
                                      media_body=self._media(path, size), fields=self.FIELDS)
        return self._run_upload(req, size, progress, should_stop)

    def create_folder(self, parent_id, name):
        body = {"name": name, "mimeType": FOLDER, "parents": [parent_id]}
        return self._item(self.api.files().create(body=body, fields=self.FIELDS).execute(num_retries=5))

    def move(self, file_id, new_parent, old_parent, new_name):
        kw = {}
        if new_parent != old_parent:
            kw = dict(addParents=new_parent, removeParents=old_parent)
        return self._item(self.api.files().update(
            fileId=file_id, body={"name": new_name}, fields=self.FIELDS, **kw).execute(num_retries=5))

    def trash(self, file_id):
        self.api.files().update(fileId=file_id, body={"trashed": True}, fields="id").execute(num_retries=5)
