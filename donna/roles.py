"""Workspace roles: what each teammate may do with Donna, and the one-time links they join with.

Donna is the team's agent. The owner is the super admin: every tool, no limits, the only one who changes roles,
connections and settings. Everyone else is a team member (`team_members`) with one workspace role:

    admin   runs the team: every board, as its admin
    lead    runs their own boards
    member  works on their own boards
    intern  a member who sees less and has a smaller daily limit

What a role allows is a table the super admin edits (Team → Roles and rights): `DEFAULTS`, changed by the
`role_rights` setting. One person can differ from their role through their own switches (`team_members.rights`).

A board's own role can lift someone on that board only: its board admin has the Admin role's rights there (a "group
admin"), its team lead the Lead role's. The person's own switches still apply on top, and which boards they reach
(`boards`) always comes from the workspace role.

Everything here is checked in code, from the database, at the time of the action; the model never decides it.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
from datetime import datetime

from . import boards, contacts

ROLES = {"admin": "Admin", "lead": "Lead", "member": "Member", "intern": "Intern"}
ORDER = ("intern", "member", "lead", "admin")
ROLE_HELP = {"admin": "Runs the team: every client board, everyone's tasks and free time, meetings booked at once.",
             "lead": "Runs their own boards: updates, tasks for others, asks the team when they are free.",
             "member": "Works on their own boards: updates, their tasks, their free time.",
             "intern": "Like a member, with fewer messages a day and no meetings."}
SUPER = "Super admin"
LIFT = {"admin": "admin", "lead": "lead"}   # a board's own role → the workspace role it gives on that board

# The rights table. kind: switch (True/False), choice (one of `values`) or number.
RIGHTS: list[dict] = [
    {"key": "boards", "kind": "choice", "group": "Client boards", "label": "Which boards",
     "help": "Every board (as its admin), or only the boards they were added to.",
     "values": {"own": "Their own", "all": "Every board"}},
    {"key": "status", "kind": "switch", "group": "Client boards", "label": "Read status, progress and meetings",
     "help": "Who the client is, the stage, recent updates and upcoming meetings."},
    {"key": "private", "kind": "switch", "group": "Client boards", "label": "See the price and your private notes",
     "help": "The proposed value and \"Context to remember\" on the board's Client tab."},
    {"key": "update", "kind": "switch", "group": "Client boards", "label": "Post updates and tick off tasks", "help": ""},
    {"key": "assign", "kind": "switch", "group": "Client boards", "label": "Add tasks and give them to people", "help": ""},
    {"key": "tasks", "kind": "choice", "group": "Client boards", "label": "Pending tasks they see",
     "help": "Only their own and the ones nobody has yet, or everyone's on the board.", "values": {"mine": "Their own", "board": "Everyone's"}},
    {"key": "manage", "kind": "switch", "group": "Client boards", "label": "Move the stage and add people to a board", "help": ""},
    {"key": "free", "kind": "choice", "group": "Availability", "label": "See who is free",
     "help": "Their own free time is always theirs to set.", "values": {"off": "No", "boards": "Their boards", "all": "The whole team"}},
    {"key": "ask", "kind": "switch", "group": "Availability", "label": "Ask teammates now when they are free", "help": ""},
    {"key": "evening_ask", "kind": "switch", "group": "Availability", "label": "Set the daily evening ask",
     "help": "The time Donna asks a board's team every evening about the next day."},
    {"key": "meetings", "kind": "choice", "group": "Meetings and reminders", "label": "Meetings",
     "help": "Booked at once with the team (you are told), or waiting for your OK.",
     "values": {"off": "No", "approval": "Needs your OK", "on": "Booked at once"}},
    {"key": "reminders", "kind": "switch", "group": "Meetings and reminders", "label": "Reminders for themselves", "help": ""},
    {"key": "group_reminders", "kind": "switch", "group": "Meetings and reminders", "label": "Reminders for a group", "help": ""},
    {"key": "polls", "kind": "switch", "group": "Meetings and reminders", "label": "Polls in a group",
     "help": "Ask Donna to put a question to the group as a poll."},
    {"key": "web", "kind": "switch", "group": "The web app", "label": "Sign in to the web app",
     "help": "With a sign-in link from their profile. Off: their sign-in opens nothing."},
    {"key": "schedule", "kind": "choice", "group": "The web app", "label": "Scheduled tasks they see",
     "help": "Their own reminders are theirs to change. Other tasks are read-only for them.",
     "values": {"own": "Their own reminders", "boards": "Also their boards' tasks", "all": "Every task"}},
    {"key": "connectors", "kind": "switch", "group": "The web app", "label": "Connect their own Gmail, Calendar, Drive and Notion",
     "help": "Their accounts, used only in their own chats with Donna. Never yours."},
    {"key": "limit", "kind": "number", "group": "Limits", "label": "Messages Donna answers a day",
     "help": "Answers that need the model. Buttons, commands and menus don't count. 0 = menus only.", "min": 0, "max": 1000},
]
BY_KEY = {r["key"]: r for r in RIGHTS}
# Only the super admin, whatever the table says: shown in the editor as locked rows.
SUPER_ONLY = ["Scheduled AI tasks", "Your own connectors (Gmail, Notion, expenses): per person, in Contacts",
              "Inbox, Contacts and Settings in the web app", "Add teammates, change roles, connections and settings"]
DEFAULTS: dict[str, dict] = {
    "admin": {"boards": "all", "status": True, "private": True, "update": True, "assign": True, "tasks": "board", "manage": True,
              "free": "all", "ask": True, "evening_ask": True, "meetings": "on", "reminders": True, "group_reminders": True, "polls": True,
              "web": True, "schedule": "boards", "connectors": True, "limit": 150},
    "lead": {"boards": "own", "status": True, "private": False, "update": True, "assign": True, "tasks": "board", "manage": False,
             "free": "all", "ask": True, "evening_ask": False, "meetings": "approval", "reminders": True, "group_reminders": True, "polls": True,
             "web": True, "schedule": "boards", "connectors": True, "limit": 80},
    "member": {"boards": "own", "status": True, "private": False, "update": True, "assign": False, "tasks": "mine", "manage": False,
               "free": "all", "ask": False, "evening_ask": False, "meetings": "approval", "reminders": True, "group_reminders": True, "polls": True,
               "web": True, "schedule": "own", "connectors": True, "limit": 50},
    "intern": {"boards": "own", "status": True, "private": False, "update": True, "assign": False, "tasks": "mine", "manage": False,
               "free": "boards", "ask": False, "evening_ask": False, "meetings": "off", "reminders": True, "group_reminders": False, "polls": False,
               "web": True, "schedule": "own", "connectors": False, "limit": 20},
}
# A key of boards.CAN (what the menus and tools ask for) → the right that allows it.
CAN = {
    "status": lambda r: r["status"], "recent": lambda r: r["status"], "upcoming": lambda r: r["status"], "members": lambda r: r["status"],
    "log": lambda r: r["update"], "task_done": lambda r: r["update"], "add_task": lambda r: r["assign"],
    "availability": lambda r: r["free"] != "off", "schedule": lambda r: r["meetings"] != "off", "book": lambda r: r["meetings"] == "on",
    "add_member": lambda r: r["manage"], "stage": lambda r: r["manage"], "ask": lambda r: r["ask"], "daily_ask": lambda r: r["evening_ask"],
}
# The owner, where the owner acts through these rights (a group chat): everything, without a limit.
SUPER_RIGHTS = {**DEFAULTS["admin"], "limit": 10 ** 9, "role": "super", "as": "admin"}
INVITE_DAYS = 7


class RoleError(ValueError):
    pass


# ------------------------------------------------------------------------------ the table
def _value(key: str, value):
    """One right's value, checked. Raises RoleError."""
    spec = BY_KEY.get(key)
    if not spec:
        raise RoleError(f"Unknown right: {key}")
    if spec["kind"] == "switch":
        if not isinstance(value, bool):
            raise RoleError(f"\"{spec['label']}\" is on or off.")
        return value
    if spec["kind"] == "choice":
        if value not in spec["values"]:
            raise RoleError(f"\"{spec['label']}\" must be one of: {', '.join(spec['values'])}.")
        return value
    if isinstance(value, bool) or not isinstance(value, int) or not spec["min"] <= value <= spec["max"]:
        raise RoleError(f"\"{spec['label']}\" is a whole number from {spec['min']} to {spec['max']}.")
    return value


def clean(values: dict | None) -> dict:
    return {k: _value(k, v) for k, v in (values or {}).items()}


def _saved(values) -> dict:
    """Stored values that are still valid (a right that was renamed or removed is dropped, never an error)."""
    out = {}
    for k, v in (values or {}).items() if isinstance(values, dict) else []:
        try:
            out[k] = _value(k, v)
        except RoleError:
            continue
    return out


def table(settings: dict) -> dict[str, dict]:
    """Every role's rights: the defaults with the super admin's changes on top."""
    saved = settings.get("role_rights") or {}
    return {role: {**DEFAULTS[role], **_saved(saved.get(role))} for role in ROLES}


def set_table(store, changes: dict) -> dict:
    """Save the super admin's table. Only what differs from the defaults is stored, so a later default still applies."""
    unknown = set(changes) - set(ROLES)
    if unknown:
        raise RoleError(f"Unknown role: {', '.join(sorted(unknown))}")
    current = table(store.settings())
    saved = {}
    for role in ROLES:
        merged = {**current[role], **clean(changes.get(role))}
        diff = {k: v for k, v in merged.items() if v != DEFAULTS[role][k]}
        if diff:
            saved[role] = diff
    store.set_settings(role_rights=saved)
    return table(store.settings())


# ------------------------------------------------------------------------------ one person
def _row(store, contact_id: str) -> dict | None:
    return store.row("SELECT role, rights FROM team_members WHERE contact_id=?", (contact_id,))


def role_of(store, contact_id: str) -> str | None:
    """Their workspace role, or None when they aren't on the team."""
    r = _row(store, contact_id)
    return (r["role"] if r["role"] in ROLES else "member") if r else None


def own_switches(store, contact_id: str) -> dict:
    r = _row(store, contact_id)
    return _saved(json.loads(r["rights"] or "{}")) if r else {}


def lifted(role: str, board_role: str = "") -> str:
    """The role that counts on a board: the higher of their workspace role and what the board's own role gives."""
    up = LIFT.get(board_role or "", role)
    return up if ORDER.index(up) > ORDER.index(role) else role


def rights(store, contact_id: str, board_role: str = "") -> dict | None:
    """What this person may do (on a board where they have `board_role`). None when they aren't on the team.
    The owner has everything."""
    if store.row("SELECT 1 FROM contacts WHERE id=? AND is_owner=1", (contact_id,)):
        return dict(SUPER_RIGHTS)
    r = _row(store, contact_id)
    if not r:
        return None
    role = r["role"] if r["role"] in ROLES else "member"
    tbl = table(store.settings())
    out = {**tbl[lifted(role, board_role)], "boards": tbl[role]["boards"], **_saved(json.loads(r["rights"] or "{}"))}
    return {**out, "role": role, "as": lifted(role, board_role)}


def can(store, contact_id: str, board_role: str, key: str) -> bool:
    """May they do `key` (a key of boards.CAN) on a board where their board role is `board_role`?"""
    r = rights(store, contact_id, board_role)
    return bool(r and CAN[key](r))


def set_member(store, contact_id: str, role: str | None = None, switches: dict | None = None) -> None:
    """Change someone's workspace role and/or their own switches (None leaves it; {} clears the switches)."""
    if not _row(store, contact_id):
        raise RoleError("That person isn't a team member.")
    if role is not None:
        if role not in ROLES:
            raise RoleError(f"Role must be one of: {', '.join(ROLES)}.")
        store.execute("UPDATE team_members SET role=? WHERE contact_id=?", (role, contact_id))
    if switches is not None:
        store.execute("UPDATE team_members SET rights=? WHERE contact_id=?", (json.dumps(clean(switches)), contact_id))


# ------------------------------------------------------------------------------ their boards
def boards_of(store, contact_id: str) -> list[dict]:
    """The boards this person works on, each with `my_role` (their role on it). With "every board" they also get the
    boards nobody added them to, as that board's admin when their workspace role is Admin."""
    mine = boards.boards_of(store, contact_id)
    r = rights(store, contact_id)
    if not r or r["boards"] != "all":
        return mine
    on = {b["id"] for b in mine}
    rest = [{**boards._board(row), "my_role": "admin" if r["role"] in ("admin", "super") else "member"}
            for row in store.rows("SELECT * FROM boards WHERE archived=0") if row["id"] not in on]
    return sorted(mine + rest, key=lambda b: b["name"].lower())


def board_role(store, board_id: str, contact_id: str) -> str | None:
    """Their role on one board, or None when it isn't one of theirs."""
    return next((b["my_role"] for b in boards_of(store, contact_id) if b["id"] == board_id), None)


def board_admins(store, board_id: str) -> list[str]:
    """Who is told what happens on a board: its own admins, and everyone with the workspace role Admin."""
    ids = boards.admins(store, board_id)
    ids += [r["contact_id"] for r in store.rows("SELECT contact_id FROM team_members WHERE role='admin'") if r["contact_id"] not in ids]
    return ids


def words(store, contact_id: str, board_role: str = "") -> str:
    """"see the status and progress, log updates and tick off tasks", for this person on such a board."""
    r = rights(store, contact_id, board_role)
    said = [w for key, w in boards.CAN_WORDS if r and CAN[key](r)] or ["read what I send you"]
    return ", ".join(said[:-1]) + (" and " if len(said) > 1 else "") + said[-1]


def role_label(role: str) -> str:
    return ROLES.get(role, role)


def article(role: str) -> str:
    """"an Admin", "a Lead"."""
    label = ROLES.get(role, role)
    return f"{'an' if label[:1].lower() in 'aeiou' else 'a'} {label}"


def visible_tasks(store, contact_id: str, board: dict, items: list[dict]) -> list[dict]:
    """The board's tasks this person sees: everyone's, or only their own and the ones nobody has yet."""
    r = rights(store, contact_id, board.get("my_role", ""))
    return items if r and r["tasks"] == "board" else [i for i in items if i["assignee"] in ("", contact_id)]


# ------------------------------------------------------------------------------ the daily limit
def _midnight(settings: dict) -> float:
    now = datetime.now(boards.tz_of(settings))
    return now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def used_today(store, contact_id: str) -> int:
    """Model answers this teammate has had since midnight (their timezone is Donna's)."""
    return store.row("SELECT COUNT(*) AS n FROM audit_log WHERE action='team.turn' AND actor=? AND at>=?",
                     (f"contact:{contact_id}", _midnight(store.settings())))["n"]


def over_limit(store, contact_id: str) -> int | None:
    """Their daily limit when it is used up, else None (also None for people who aren't on the team)."""
    r = rights(store, contact_id)
    if not r:
        return None
    return r["limit"] if used_today(store, contact_id) >= r["limit"] else None


def told_limit_today(store, contact_id: str) -> bool:
    return bool(store.row("SELECT 1 FROM audit_log WHERE action='team.limit' AND actor=? AND at>=?",
                          (f"contact:{contact_id}", _midnight(store.settings()))))


# ------------------------------------------------------------------------------ joining with a one-time link
def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def new_invite(store, contact_id: str, kind: str = "member", channel_id: str = "telegram", days: float = INVITE_DAYS) -> dict:
    """A fresh single-use code for this person (their earlier unused codes stop working). The code is returned once."""
    if not contacts.get(store, contact_id):
        raise RoleError("Contact not found.")
    if kind == "member" and not _row(store, contact_id):
        raise RoleError("That person isn't a team member.")
    store.execute("DELETE FROM team_invites WHERE contact_id=? AND channel_id=? AND used_at IS NULL", (contact_id, channel_id))
    code, now = secrets.token_urlsafe(18), time.time()   # 24 characters of A-Z a-z 0-9 _ -: what a Telegram start link carries
    store.execute("INSERT INTO team_invites (code_hash, kind, contact_id, channel_id, created_at, expires_at) VALUES (?,?,?,?,?,?)",
                  (_hash(code), kind, contact_id, channel_id, now, now + days * 86400))
    return {"code": code, "expires_at": now + days * 86400}


def pending_invite(store, contact_id: str, channel_id: str = "telegram") -> float | None:
    """When this person's unused link expires, or None when there is none."""
    r = store.row("SELECT expires_at FROM team_invites WHERE contact_id=? AND channel_id=? AND used_at IS NULL AND expires_at>?",
                  (contact_id, channel_id, time.time()))
    return r["expires_at"] if r else None


def claim(store, code: str, channel_id: str, external_id: str, name: str = "") -> dict:
    """Someone opened a link: bind their account on that channel to the person the link was made for.
    → {"ok": True, "contact", "kind", "replaced"} or {"ok": False, "why"}. A code works once."""
    now = time.time()
    row = store.row("SELECT * FROM team_invites WHERE code_hash=?", (_hash(code or ""),))
    if not row or row["used_at"] or row["expires_at"] < now or row["channel_id"] != channel_id:
        return {"ok": False, "why": "expired"}
    contact = contacts.get(store, row["contact_id"])
    if not contact or (row["kind"] == "member" and not _row(store, contact["id"])):
        return {"ok": False, "why": "expired"}
    taken = store.row("SELECT contact_id FROM contact_identities WHERE channel_id=? AND external_id=?", (channel_id, external_id))
    other = contacts.get(store, taken["contact_id"]) if taken and taken["contact_id"] != contact["id"] else None
    if other and not other["discovered"]:
        return {"ok": False, "why": "taken", "name": other["display_name"]}
    if store.execute("UPDATE team_invites SET used_at=?, used_by=? WHERE code_hash=? AND used_at IS NULL",
                     (now, external_id, row["code_hash"])).rowcount != 1:
        return {"ok": False, "why": "expired"}
    if other:   # only ever seen as an unknown sender: that account now belongs to the invited person
        store.execute("DELETE FROM contact_identities WHERE channel_id=? AND external_id=?", (channel_id, external_id))
    contacts.add_identity(store, contact["id"], channel_id, external_id, "", name, verified=True)
    if row["kind"] == "owner" and not contact["is_owner"]:
        contacts.set_owner(store, contact["id"])
    return {"ok": True, "contact": contacts.get(store, contact["id"]), "kind": row["kind"], "replaced": other["id"] if other else ""}


def drop_stranger(store, contact_id: str) -> None:
    """Remove the "unknown sender" record that a joined account used to be, once nothing points at it."""
    c = contacts.get(store, contact_id)
    if c and c["discovered"] and not contacts.identities(store, contact_id) \
            and not store.row("SELECT 1 FROM channel_conversations WHERE contact_id=?", (contact_id,)):
        contacts.delete(store, contact_id)
