# tools/google_auth.py — One Google sign-in shared by the Gmail, Calendar and Drive tools.
#
# A teammate who signs in to the web app can add their own: the refresh token is then kept under their account
# (donna.vault.scope) and everything cached here is kept per account, so one person's sign-in is never another's.
# The OAuth client (credentials.json) is the workspace's: the owner uploads it once.
#
# The OAuth client (from credentials.json) and the refresh token live in Windows
# Credential Manager via donna.vault. Only the refresh token is stored (not the
# full token JSON) because Credential Manager rejects long values.

import json
import os
import threading
import time
from urllib.parse import parse_qs, urlsplit

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow, InstalledAppFlow
from googleapiclient.discovery import build

from donna import vault

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",   # read, drafts, labels, trash
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/drive.file",     # only files Donna creates, never the rest of Drive
]
DRIVE = "https://www.googleapis.com/auth/drive.file"
NEEDED = [s for s in SCOPES if s != DRIVE]             # a sign-in without these is refused; Drive may be left out
NO_DRIVE = ("Google Drive isn't allowed yet. Enable the Google Drive API in your Google Cloud project, then open "
            "Donna → Connections → Google Drive and sign in again.")
TOKEN_URI = "https://oauth2.googleapis.com/token"

NOT_CONNECTED = "Google isn't connected yet. Open Donna → Connections → Google to sign in."
EXPIRED = "Your Google sign-in expired. Open Donna → Connections and click Re-authorize."


class GoogleAuthError(Exception):
    """Raised when Google isn't set up or the sign-in has expired."""


_lock = threading.Lock()
_creds: dict[str, Credentials] = {}                     # by account ("" = the owner)
_status_cache: dict[str, tuple[float, dict]] = {}

# Signing in when Donna runs on a server (no browser there; the owner's browser is on another device).
# Google sends the browser back to this loopback address with the code. Nothing listens on it, so the tab shows
# "can't be reached" and the owner pastes that address into Donna. A Desktop-app OAuth client allows any loopback port.
LANDING = "http://127.0.0.1:53682/"
PENDING_SECONDS = 15 * 60
_pending: dict[str, tuple[float, Flow, str]] = {}      # by account: (started, flow with its PKCE verifier, state)


def parse_client_file(raw: str | bytes) -> dict:
    """Validate a credentials.json downloaded from Google Cloud and keep only what we need."""
    try:
        data = json.loads(raw)
    except (ValueError, TypeError) as e:
        raise ValueError("That file isn't valid JSON. Download the OAuth client JSON again.") from e
    section = data.get("installed") or data.get("web")
    if not section or not section.get("client_id") or not section.get("client_secret"):
        raise ValueError("This isn't an OAuth client file. Create an OAuth client ID of type 'Desktop app' and download its JSON.")
    return {
        "type": "installed" if "installed" in data else "web",
        "client_id": section["client_id"],
        "client_secret": section["client_secret"],
        "project_id": section.get("project_id", ""),
    }


def save_client(raw: str | bytes) -> dict:
    client = parse_client_file(raw)
    vault.set(vault.GOOGLE_CLIENT, json.dumps(client))
    _reset(everyone=True)
    return {"project_id": client["project_id"], "type": client["type"]}


def _client() -> dict | None:
    raw = vault.get(vault.GOOGLE_CLIENT)
    return json.loads(raw) if raw else None


def _token() -> dict | None:
    raw = vault.get(vault.GOOGLE_TOKEN)
    return json.loads(raw) if raw else None


def _who() -> str:
    return vault.scope.get()


def _reset(everyone: bool = False) -> None:
    """Forget what is cached for this account (for every account when the shared OAuth client changed)."""
    if everyone:
        _creds.clear()
        _status_cache.clear()
    else:
        _creds.pop(_who(), None)
        _status_cache.pop(_who(), None)


def _config() -> dict:
    client = _client()
    if not client:
        raise GoogleAuthError("Upload credentials.json first.")
    return {"installed": {
        "client_id": client["client_id"],
        "client_secret": client["client_secret"],
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": TOKEN_URI,
        "redirect_uris": ["http://localhost"],
    }}


def _save(creds: Credentials, scopes: list[str]) -> dict:
    """Keep the refresh token of a finished sign-in, with the account's address and what was allowed."""
    if not creds.refresh_token:
        raise GoogleAuthError("Google didn't return a refresh token. Remove Donna's access at myaccount.google.com/permissions and try again.")
    gmail = build("gmail", "v1", credentials=creds, cache_discovery=False)
    email = gmail.users().getProfile(userId="me").execute().get("emailAddress", "")
    vault.set(vault.GOOGLE_TOKEN, json.dumps({"refresh_token": creds.refresh_token, "scopes": scopes, "email": email}))
    with _lock:
        _reset()
    return {"email": email, "scopes": scopes}


def authorize(timeout_seconds: int = 300) -> dict:
    """Open the Google consent screen in a browser on this computer and store the refresh token. Blocking.
    Only works where Donna and the browser are on the same machine; on a server use begin() and finish()."""
    flow = InstalledAppFlow.from_client_config(_config(), SCOPES)
    creds = flow.run_local_server(
        port=0,
        open_browser=True,
        timeout_seconds=timeout_seconds,
        access_type="offline",
        prompt="consent",
        authorization_prompt_message="",
        success_message="Donna is connected to Google. You can close this tab and return to Donna.",
    )
    return _save(creds, SCOPES)


def begin() -> dict:
    """Start a sign-in for a browser on another device: the link to open, and the address the browser lands on."""
    flow = Flow.from_client_config(_config(), SCOPES, redirect_uri=LANDING, autogenerate_code_verifier=True)
    url, state = flow.authorization_url(access_type="offline", prompt="consent")
    _pending[_who()] = (time.time(), flow, state)
    return {"url": url, "lands_on": LANDING.rstrip("/")}


def finish(pasted: str) -> dict:
    """Finish the sign-in begin() started, from the address the browser landed on (or just its code)."""
    text = (pasted or "").strip()
    pending = _pending.get(_who())
    if not pending or time.time() - pending[0] > PENDING_SECONDS:
        _pending.pop(_who(), None)
        raise GoogleAuthError("That sign-in link has expired. Open Google sign-in again and paste the new address.")
    _, flow, state = pending
    query = parse_qs(urlsplit(text).query) if "=" in text else {}
    if query.get("error"):
        raise GoogleAuthError("Google says access wasn't allowed. Open Google sign-in again and choose Allow." if query["error"][0] == "access_denied"
                              else f"Google refused the sign-in ({query['error'][0][:60]}).")
    code = (query.get("code") or [""])[0] if query else text
    if not code or " " in code or len(code) > 600:
        raise GoogleAuthError("That isn't the address Google sent you to. Copy the whole address from the tab that says "
                              f"it can't be reached: it starts with {LANDING.rstrip('/')} and has code= in it.")
    if query.get("state") and query["state"][0] != state:
        raise GoogleAuthError("That address is from an older sign-in. Open Google sign-in again and paste the new address.")
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"   # Google lists what was allowed in its own order; checked below instead
    try:
        token = flow.fetch_token(code=code)
    except Exception as e:  # noqa: BLE001 - a used or mistyped code, or no network
        raise GoogleAuthError("Google didn't accept that address (each one works once, for a few minutes). "
                              "Open Google sign-in again and paste the new address.") from e
    allowed = token.get("scope") or []
    allowed = set(allowed.split() if isinstance(allowed, str) else allowed)
    if missing := [s.rsplit("/", 1)[-1] for s in NEEDED if s not in allowed]:
        raise GoogleAuthError(f"Google sign-in is missing a permission ({', '.join(missing)}). Open Google sign-in again and "
                              "tick every box on the page that lists what Donna may do.")
    _pending.pop(_who(), None)
    return _save(flow.credentials, [s for s in SCOPES if s in allowed])


def credentials() -> Credentials:
    """Authorized credentials, refreshed when needed. Raises GoogleAuthError with a user-facing message."""
    who = _who()
    with _lock:
        cached = _creds.get(who)
        if cached and cached.valid:
            return cached
        client, token = _client(), _token()
        if not client or not token:
            raise GoogleAuthError(NOT_CONNECTED)
        creds = cached or Credentials(
            None,
            refresh_token=token["refresh_token"],
            token_uri=TOKEN_URI,
            client_id=client["client_id"],
            client_secret=client["client_secret"],
            scopes=token.get("scopes", SCOPES),
        )
        try:
            creds.refresh(Request())
        except RefreshError as e:
            raise GoogleAuthError(EXPIRED) from e
        _creds[who] = creds
        return creds


def has_scope(scope: str) -> bool:
    """Whether the saved sign-in was granted `scope` (sign-ins from before Drive was added weren't)."""
    token = _token()
    return bool(token) and scope in token.get("scopes", [])


def service(api: str, version: str):
    """A googleapiclient service for `api` using the shared sign-in."""
    return build(api, version, credentials=credentials(), cache_discovery=False)


def status(max_age: float = 60) -> dict:
    """{"state": not_set_up | needs_auth | needs_reauth | connected, "email": ..., "project_id": ...}"""
    who, cached = _who(), _status_cache.get(_who())
    if cached and time.time() - cached[0] < max_age:
        return cached[1]
    client, token = _client(), _token()
    if not client:
        result = {"state": "not_set_up"}
    elif not token:
        result = {"state": "needs_auth", "project_id": client.get("project_id", "")}
    else:
        try:
            credentials()
            result = {"state": "connected", "email": token.get("email", ""), "project_id": client.get("project_id", "")}
        except GoogleAuthError:
            result = {"state": "needs_reauth", "email": token.get("email", ""), "project_id": client.get("project_id", "")}
        except Exception as e:  # network down etc. — keep the last known good state visible
            result = {"state": "connected", "email": token.get("email", ""), "warning": str(e)[:200]}
    _status_cache[who] = (time.time(), result)
    return result


def disconnect(forget_client: bool = False) -> None:
    vault.delete(vault.GOOGLE_TOKEN)
    if forget_client:
        vault.delete(vault.GOOGLE_CLIENT)
    with _lock:
        _reset(everyone=forget_client)
