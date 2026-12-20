"""Signing in to the web app.

Donna began as one person's app on their own computer, with no sign-in. It stays that way until the owner creates
his account (Team → Web app). From then on every API call needs a session, and he can let teammates in: a one-time
link from their profile, where they choose a password.

    owner     the super admin: everything, as before
    member    a team member (`team_members`): only the routes in MEMBER_ROUTES, and each of those answers by their
              role's rights (donna/roles.py). Anything not listed is refused before it reaches a handler.

Passwords are scrypt hashes; a session is a random cookie value stored as its sha256; links are single use.
A member's own connectors (Google, Notion) are kept under their account in the vault (`vault.scope`).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time
import uuid
from dataclasses import dataclass

from . import boards, roles, vault

COOKIE = "donna_session"
SESSION_DAYS = 30
SEEN_EVERY = 300                 # a session's "last seen" is written at most this often
LINK_DAYS = 7
MIN_PASSWORD, MAX_PASSWORD = 10, 200
MAX_FAILS, LOCK_SECONDS = 5, 15 * 60   # wrong passwords for one email before it must wait
MARK = "login_on"                # vault: sign-in was switched on. A lost or swapped database never reopens the app.
_N, _R, _P = 2 ** 14, 8, 1
_EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s.]{2,24}")
_fails: dict[str, list[float]] = {}

# What a signed-in teammate may call at all (method, path under /api/v1). Every handler listed here reads the person
# from the request (`member(request)`) and answers by their rights; keep that when adding a line.
MEMBER_ROUTES: list[tuple[str, re.Pattern]] = [(m, re.compile(p)) for m, p in [
    ("GET", r"/health"), ("GET", r"/settings"), ("GET", r"/auth/me"), ("POST", r"/auth/(logout|password)"),
    ("GET|POST", r"/conversations"), ("PATCH|DELETE", r"/conversations/[^/]+"), ("GET|POST", r"/conversations/[^/]+/messages"),
    ("POST", r"/runs/[^/]+/(confirm|cancel)"),
    ("GET", r"/connections"), ("POST", r"/connections/google/(authorize/start|authorize/finish|test)"),
    ("DELETE", r"/connections/google"), ("POST|DELETE", r"/connections/notion"),
    ("GET", r"/(images|files|board-images)/[^/]+"),
    ("GET", r"/boards"), ("GET|PATCH", r"/boards/[^/]+"), ("POST", r"/boards/[^/]+/(entries|items|meetings|people|ask)"),
    ("PATCH|DELETE", r"/boards/[^/]+/items/\d+"), ("GET", r"/meetings"),
    ("GET", r"/team"), ("POST", r"/team/availability"),
    ("GET", r"/scheduler/health"), ("GET|POST", r"/scheduled-tasks"), ("POST", r"/scheduled-tasks/preview"),
    ("GET|DELETE", r"/scheduled-tasks/[^/]+"), ("POST", r"/scheduled-tasks/[^/]+/(cancel|pause|resume|snooze)"),
    ("GET", r"/notifications"), ("POST", r"/notifications/read"),
]]
# Reachable without a session: signing in, and the callers that prove themselves another way.
OPEN_ROUTES = re.compile(r"/auth/(state|login|setup|accept|link/[^/]+)|/webhooks/.+|/internal/.+")


class AuthError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Member:
    """A signed-in teammate, for one request."""
    account: dict
    contact: dict
    rights: dict

    @property
    def id(self) -> str:      # their contact id: what boards, roles and tasks know them by
        return self.contact["id"]

    @property
    def name(self) -> str:
        return self.contact["display_name"]


# ------------------------------------------------------------------------------ passwords
def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(digest)}"


_DUMMY = hash_password(secrets.token_urlsafe(16))   # checked when the email is unknown, so both cases take as long


def check_password(password: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, want = stored.split("$")
        if kind != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(got, base64.b64decode(want))
    except (ValueError, TypeError):
        return False


def clean_password(password: str, email: str = "") -> str:
    password = password or ""
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise AuthError(f"Choose a password of at least {MIN_PASSWORD} characters.")
    if email and password.strip().lower() == email.strip().lower():
        raise AuthError("Choose a password that isn't your email address.")
    return password


def clean_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not _EMAIL.fullmatch(email):
        raise AuthError("That doesn't look like an email address.")
    return email


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# ------------------------------------------------------------------------------ accounts
def owner(store) -> dict | None:
    return store.row("SELECT * FROM accounts WHERE is_owner=1")


def enabled(store) -> bool:
    """Whether the app asks for a sign-in: once the owner has an account (or ever had one on this machine)."""
    return bool(store.row("SELECT 1 FROM accounts WHERE is_owner=1")) or bool(vault.get(MARK))


def get(store, account_id: str) -> dict | None:
    return store.row("SELECT * FROM accounts WHERE id=?", (account_id,))


def for_contact(store, contact_id: str) -> dict | None:
    return store.row("SELECT * FROM accounts WHERE contact_id=?", (contact_id,))


def setup(store, email: str, name: str, password: str) -> dict:
    """The owner's own account: the first one, and it switches the sign-in on."""
    if enabled(store):
        raise AuthError("Sign-in is already set up. Sign in instead.", 409)
    email = clean_email(email)
    aid = "a_" + uuid.uuid4().hex[:10]
    store.execute("INSERT INTO accounts (id, email, name, password, is_owner, created_at) VALUES (?,?,?,?,1,?)",
                  (aid, email, (name or "").strip()[:80], hash_password(clean_password(password, email)), time.time()))
    vault.set(MARK, "1")
    return get(store, aid)


def invite(store, contact_id: str, email: str = "") -> dict:
    """A sign-in for a team member, and a fresh one-time link where they choose their password. For someone who has
    one already the link is a reset. Returns {"account", "code", "expires_at"}."""
    m = boards.member(store, contact_id)
    if not m:
        raise AuthError("That person isn't a team member.", 404)
    email = clean_email(email or m.get("email") or "")
    acct = for_contact(store, contact_id)
    taken = store.row("SELECT id FROM accounts WHERE email=?", (email,))
    if taken and (not acct or taken["id"] != acct["id"]):
        raise AuthError("Someone else already signs in with that email address.")
    if acct:
        store.execute("UPDATE accounts SET email=?, name=? WHERE id=?", (email, m["name"], acct["id"]))
    else:
        aid = "a_" + uuid.uuid4().hex[:10]
        store.execute("INSERT INTO accounts (id, email, name, contact_id, created_at) VALUES (?,?,?,?,?)",
                      (aid, email, m["name"], contact_id, time.time()))
        acct = get(store, aid)
    return {"account": get(store, acct["id"]), **new_link(store, acct["id"])}


def new_link(store, account_id: str, days: float = LINK_DAYS) -> dict:
    """A one-time "choose your password" link for this account. Earlier unused ones stop working."""
    store.execute("DELETE FROM account_links WHERE account_id=? AND used_at IS NULL", (account_id,))
    code = secrets.token_urlsafe(32)
    now = time.time()
    store.execute("INSERT INTO account_links (code_hash, account_id, created_at, expires_at) VALUES (?,?,?,?)",
                  (_hash(code), account_id, now, now + days * 86400))
    return {"code": code, "expires_at": now + days * 86400}


def pending_link(store, account_id: str) -> float | None:
    row = store.row("SELECT MAX(expires_at) AS t FROM account_links WHERE account_id=? AND used_at IS NULL AND expires_at>?",
                    (account_id, time.time()))
    return row["t"] if row and row["t"] else None


def _link(store, code: str) -> dict | None:
    return store.row("SELECT a.* FROM account_links l JOIN accounts a ON a.id=l.account_id "
                     "WHERE l.code_hash=? AND l.used_at IS NULL AND l.expires_at>?", (_hash(code or ""), time.time()))


def link_info(store, code: str) -> dict | None:
    """Who a link is for, so the page can greet them. None when it was used, replaced or has expired."""
    acct = _link(store, code)
    return {"name": acct["name"], "email": acct["email"], "new": not acct["password"]} if acct else None


def accept(store, code: str, password: str) -> dict:
    """Choose the password with a one-time link. Everything signed in as that account before is signed out."""
    acct = _link(store, code)
    if not acct:
        raise AuthError("This link was already used or has expired. Ask for a new one.", 410)
    hashed = hash_password(clean_password(password, acct["email"]))
    done = store.execute("UPDATE account_links SET used_at=? WHERE code_hash=? AND used_at IS NULL AND expires_at>?",
                         (time.time(), _hash(code), time.time()))
    if done.rowcount != 1:
        raise AuthError("This link was already used or has expired. Ask for a new one.", 410)
    store.execute("UPDATE accounts SET password=? WHERE id=?", (hashed, acct["id"]))
    end_sessions(store, acct["id"])
    _fails.pop(acct["email"].lower(), None)
    return get(store, acct["id"])


def remove(store, account_id: str) -> None:
    """Take a teammate's sign-in away, with their sessions and whatever they had connected."""
    acct = get(store, account_id)
    if not acct or acct["is_owner"]:
        return
    store.execute("DELETE FROM accounts WHERE id=?", (account_id,))
    store.execute("DELETE FROM conversations WHERE account_id=?", (account_id,))
    vault.forget_account(account_id)


def change_password(store, account: dict, current: str, new: str, keep_token: str = "") -> None:
    if not check_password(current or "", account["password"]):
        raise AuthError("Your current password isn't right.", 403)
    store.execute("UPDATE accounts SET password=? WHERE id=?", (hash_password(clean_password(new, account["email"])), account["id"]))
    end_sessions(store, account["id"], keep=keep_token)


# ------------------------------------------------------------------------------ signing in
def login(store, email: str, password: str) -> dict:
    key, now = (email or "").strip().lower()[:254], time.time()
    for k in [k for k, times in _fails.items() if not times or now - times[-1] > LOCK_SECONDS]:
        del _fails[k]
    if len([t for t in _fails.get(key, []) if now - t < LOCK_SECONDS]) >= MAX_FAILS or (key not in _fails and len(_fails) > 5000):
        raise AuthError("Too many wrong tries. Wait 15 minutes, or ask for a new sign-in link.", 429)
    acct = store.row("SELECT * FROM accounts WHERE email=?", (key,))
    right = check_password(password or "", acct["password"] if acct and acct["password"] else _DUMMY)
    if not (acct and acct["password"] and right):
        _fails.setdefault(key, []).append(now)
        raise AuthError("Wrong email or password.", 401)
    if not acct["is_owner"] and not member(store, acct):
        raise AuthError("Your access to this workspace was switched off. Ask your admin.", 403)
    _fails.pop(key, None)
    store.execute("UPDATE accounts SET last_login_at=? WHERE id=?", (now, acct["id"]))
    return acct


def start_session(store, account_id: str, agent: str = "") -> str:
    token, now = secrets.token_urlsafe(32), time.time()
    store.execute("DELETE FROM account_sessions WHERE expires_at<?", (now,))
    store.execute("INSERT INTO account_sessions (token_hash, account_id, created_at, seen_at, expires_at, agent) VALUES (?,?,?,?,?,?)",
                  (_hash(token), account_id, now, now, now + SESSION_DAYS * 86400, (agent or "")[:200]))
    return token


def account_for(store, token: str | None) -> dict | None:
    """The account a session cookie belongs to, or None. Using it keeps it alive."""
    if not token:
        return None
    now = time.time()
    row = store.row("SELECT a.*, s.seen_at AS _seen FROM account_sessions s JOIN accounts a ON a.id=s.account_id "
                    "WHERE s.token_hash=? AND s.expires_at>?", (_hash(token), now))
    if not row:
        return None
    if now - row.pop("_seen") > SEEN_EVERY:
        store.execute("UPDATE account_sessions SET seen_at=?, expires_at=? WHERE token_hash=?", (now, now + SESSION_DAYS * 86400, _hash(token)))
    return row


def end_session(store, token: str | None) -> None:
    if token:
        store.execute("DELETE FROM account_sessions WHERE token_hash=?", (_hash(token),))


def end_sessions(store, account_id: str, keep: str = "") -> None:
    store.execute("DELETE FROM account_sessions WHERE account_id=? AND token_hash<>?", (account_id, _hash(keep) if keep else ""))


# ------------------------------------------------------------------------------ who they are
def member(store, account: dict) -> Member | None:
    """The teammate behind a (non-owner) account, with today's rights. None when they left the team or their role's
    "Sign in to the web app" is off: the account then opens nothing."""
    if not account or account["is_owner"] or not account["contact_id"]:
        return None
    rights = roles.rights(store, account["contact_id"])
    contact = store.row("SELECT * FROM contacts WHERE id=?", (account["contact_id"],))
    if not rights or not contact or not rights.get("web", True):
        return None
    return Member(account=account, contact=contact, rights=rights)


def member_may(method: str, path: str) -> bool:
    """Whether a teammate may call this route at all (path as the browser sends it)."""
    path = path.removeprefix("/api/v1").rstrip("/")
    return any(pattern.fullmatch(path) and method in methods.split("|") for methods, pattern in MEMBER_ROUTES)


def apps(m: Member | None) -> list[str]:
    """The apps in the dock for this person (the ids of APPS in web/src/components/Sidebar.tsx)."""
    if m is None:
        return ["chat", "inbox", "contacts", "tasks", "boards", "team", "connections", "settings"]
    out = ["chat"]
    if m.rights["reminders"] or m.rights.get("schedule", "own") != "off":
        out.append("tasks")
    if m.rights["status"]:
        out.append("boards")
    out.append("team")
    if m.rights.get("connectors"):
        out.append("connections")
    return out


def me(store, account: dict | None) -> dict | None:
    """What the UI needs to know about whoever is signed in."""
    if not account:
        return None
    m = member(store, account)
    base = {"id": account["id"], "name": account["name"], "email": account["email"], "is_owner": bool(account["is_owner"])}
    if account["is_owner"]:
        return {**base, "role": "super", "role_label": roles.SUPER, "contact_id": "", "rights": None, "apps": apps(None)}
    if not m:
        return None
    return {**base, "name": m.name, "role": m.rights["role"], "role_label": roles.role_label(m.rights["role"]), "contact_id": m.id,
            "rights": {k: m.rights[k] for k in roles.BY_KEY if k in m.rights}, "apps": apps(m)}


def state(store, contact_id: str) -> dict | None:
    """A team member's sign-in as the Team page shows it. None when they have none."""
    acct = for_contact(store, contact_id)
    if not acct:
        return None
    return {"email": acct["email"], "active": bool(acct["password"]), "last_login_at": acct["last_login_at"],
            "link_expires": pending_link(store, acct["id"])}
