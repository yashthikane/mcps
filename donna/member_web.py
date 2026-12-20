"""What a signed-in teammate sees and does in the web app (the owner sees everything, as before).

The routes a teammate may call at all are `auth.MEMBER_ROUTES`. Each of those asks this module, which answers from
the same rights as their Telegram chat (donna/roles.py): which boards, the price and the owner's notes only with
"private", only their own tasks unless their role shows everyone's, and so on. Nothing here trusts an id from the
browser: a board is looked up among `roles.boards_of(them)` and every action is checked with `roles.can`.
"""
from __future__ import annotations

from fastapi import HTTPException

from . import boards, identity, roles, team_tools, vault
from .auth import Member
from .permissions import TurnContext

# How Donna writes in the web chat (it renders Markdown).
WEB_STYLE = ("FORMAT: this chat renders Markdown. Use short paragraphs, bullet lists for several items and **bold** for the "
             "names, dates and numbers that matter. No tables unless they ask.")
GENERAL = {"general": "on", "news": "on", "documents": "on", "memory": "on"}   # what every teammate's web chat has
OWN_SETTINGS = ("timezone", "owner_name", "workspace_name", "model", "llm_provider", "reduce_motion", "pixel_grid",
                "automations_enabled")


def forbid(m: Member, what: str = "this") -> HTTPException:
    return HTTPException(403, f"Your role ({roles.role_label(m.rights['role'])}) doesn't allow {what}. Ask an admin.")


# ------------------------------------------------------------------------------ their own connectors
def own_groups(m: Member) -> set[str]:
    """The connections this person has signed in to themselves (tool groups of hub.BUILTIN)."""
    if not m.rights.get("connectors"):
        return set()
    out: set[str] = set()
    with vault.scoped(m.account["id"]):
        if vault.get(vault.GOOGLE_TOKEN) and vault.get(vault.GOOGLE_CLIENT):
            from tools import google_auth
            out |= {"gmail", "calendar"} | ({"drive"} if google_auth.has_scope(google_auth.DRIVE) else set())
        if vault.get(vault.NOTION_TOKEN):
            out.add("notion")
    return out


# ------------------------------------------------------------------------------ their chat with Donna
def turn(store, m: Member) -> TurnContext:
    """A teammate's own web chat: the team tools their role allows, plus their own connected accounts. Actions that
    send, change or delete wait for THEIR click in the chat (it is their own mailbox and calendar)."""
    settings = store.settings()
    tools = team_tools.allowed(store, m.id)
    own = own_groups(m)
    names = {"gmail": "Gmail", "calendar": "Google Calendar", "drive": "Google Drive", "notion": "Notion"}
    connected = (f"\n\n{m.name} connected their own {', '.join(names[g] for g in sorted(own))}: those tools act on THEIR account, "
                 f"never on {identity.owner_name(settings, store)}'s. Tools that send, change or delete ask them to confirm first; just call them."
                 if own else f"\n\n{m.name} hasn't connected any account of their own. For email or calendar, tell them to connect it in Connections.")
    return TurnContext(audience="contact", channel_id="web", channel_label="the Donna web app", contact=dict(m.contact),
                       capabilities=dict(GENERAL), on_gated="confirm", team_tools=tools, style=WEB_STYLE,
                       scope=m.account["id"], own_groups=own,
                       extra_prompt=team_tools.prompt_block(store, m.contact, identity.owner_name(settings, store), tools) + connected)


def settings_view(store, usage: dict) -> dict:
    s = store.settings()
    return {**{k: s.get(k) for k in OWN_SETTINGS}, "onboarded": True, "permission_mode": "manual", "messaging_enabled": None,
            "usage": usage, "home": ""}


# ------------------------------------------------------------------------------ boards
def board_for(store, m: Member, board_id: str) -> dict:
    """One of THEIR boards (with `my_role`). Anything else doesn't exist for them."""
    b = next((b for b in roles.boards_of(store, m.id) if b["id"] == board_id), None)
    if not b or not roles.can(store, m.id, b["my_role"], "status"):
        raise HTTPException(404, "Board not found.")
    return b


def need(store, m: Member, b: dict, key: str, what: str) -> None:
    if not roles.can(store, m.id, b["my_role"], key):
        raise HTTPException(403, f"Your role ({roles.role_label(m.rights['role'])}, {boards.ROLES[b['my_role']].lower()} on "
                                 f"{b['name']}) doesn't allow you to {what}. Ask an admin.")


def can(store, m: Member, b: dict) -> dict:
    """What they may do on this board, for the page to show or hide its controls."""
    mine = roles.rights(store, m.id, b["my_role"]) or {}
    return {**{key: bool(check(mine)) for key, check in roles.CAN.items()}, "private": bool(mine.get("private")),
            "all_tasks": mine.get("tasks") == "board", "owner": False}


def _public(b: dict, private: bool) -> dict:
    """A board without what only "private" shows: the price and the owner's own notes."""
    if private:
        return b
    return {**b, "context": "", "props": {k: v for k, v in (b.get("props") or {}).items() if k != "value"}}


def _owner(store) -> str:
    """The super admin's name: what the owner's own pages call "You" is somebody else to a teammate."""
    return identity.owner_name(store.settings(), store) or "The super admin"


def _meeting(mt: dict, owner: str) -> dict:
    """A meeting for a teammate: no email addresses, and the owner by name."""
    return {**mt, "requested_by": owner if mt.get("requested_by") == "You" else mt.get("requested_by", ""),
            "attendees": [{**a, "email": "", "name": owner if a.get("kind") == "owner" else a["name"]} for a in mt.get("attendees", [])]}


def boards_home(store, m: Member, home: dict) -> dict:
    mine = {b["id"]: b for b in roles.boards_of(store, m.id)} if m.rights["status"] else {}
    cards = [{**_public(b, bool((roles.rights(store, m.id, mine[b["id"]]["my_role"]) or {}).get("private"))), "my_role": mine[b["id"]]["my_role"]}
             for b in home["boards"] if b["id"] in mine]
    owner = _owner(store)
    return {**home, "boards": cards, "templates": {}, "me": {"owner": False},
            "today_meetings": [_meeting(x, owner) for x in home["today_meetings"] if x["board_id"] in mine],
            "waiting": [_meeting(x, owner) for x in home["waiting"] if x["board_id"] in mine]}


def board_page(store, m: Member, full: dict) -> dict:
    b = board_for(store, m, full["id"])
    mine = can(store, m, b)
    people = [p if p["kind"] == "team" else {**p, "email": "" if not mine["private"] else p["email"], "phone": "" if not mine["private"] else p["phone"]}
              for p in full["people"]]
    people = [{**p, "phone": ""} if p["kind"] == "team" else p for p in people]
    on_board = {p["contact_id"] for p in full["people"] if p["kind"] == "team"}
    owner = _owner(store)
    return {**_public(full, mine["private"]), "people": people,
            "items": [{**i, "assignee_name": owner} if i.get("assignee") == "owner" else i for i in roles.visible_tasks(store, m.id, b, full["items"])],
            "meetings": [_meeting(x, owner) for x in full["meetings"]],
            "entries": [{**e, "author": owner} if e.get("author") == "You" else e for e in full["entries"]],
            "suggestions": [], "hints": [], "templates": {},
            "team": [{"contact_id": t["contact_id"], "name": t["name"], "title": t.get("title", "")} for t in boards.members(store)
                     if t["contact_id"] not in on_board] if mine["add_member"] else [],
            "my_role": b["my_role"], "me": {**mine, "contact_id": m.id, "role_label": boards.ROLES[b["my_role"]]}}


def item_for(store, m: Member, b: dict, item_id: int) -> dict:
    """A task on their board that they can see (someone who sees only their own never reaches another person's)."""
    item = next((i for i in roles.visible_tasks(store, m.id, b, boards.items(store, b["id"])) if i["id"] == item_id), None)
    if not item:
        raise HTTPException(404, "Task not found.")
    return item


def assignee(store, m: Member, b: dict, value: str | None) -> str:
    """Who a teammate may give a task to: nobody, themselves, or someone on that board's team. Never the owner."""
    value = (value or "").strip()
    if value in ("", m.id):
        return value
    if value == boards.OWNER or value not in {p["contact_id"] for p in boards.people(store, b["id"]) if p["kind"] == "team"}:
        raise HTTPException(400, f"A task goes to someone on {b['name']}'s team, or to nobody.")
    return value


# ------------------------------------------------------------------------------ the team
def team_view(store, m: Member, overview: dict) -> dict:
    """The Team page for a teammate: who is on the team, and (by their "See who is free" right) when people are free.
    Their own line is always there. No roles editor, no invite links, no groups."""
    free = m.rights["free"]
    near = {p["contact_id"] for b in roles.boards_of(store, m.id) for p in boards.people(store, b["id"]) if p["kind"] == "team"}
    rows = []
    for t in overview["team"]:
        me, shown = t["contact_id"] == m.id, free == "all" or (free == "boards" and t["contact_id"] in near)
        row = {"contact_id": t["contact_id"], "name": t["name"], "title": t.get("title", ""), "role": t["role"],
               "role_label": roles.role_label(t["role"]), "boards": [], "job_hours": t.get("job_hours") if me or shown else None,
               "day": t["day"], "me": me, "shown": me or shown}
        if me or shown:
            row.update({k: t[k] for k in ("answered", "asked", "slots", "guess", "raw", "text")})
        else:
            row.update(answered=False, asked=False, slots=[], guess=[], raw="", text="")
        rows.append(row)
    mine = {b["id"] for b in roles.boards_of(store, m.id)}
    return {"day": overview["day"], "label": overview["label"], "bands": overview["bands"], "window": overview["window"],
            "team": sorted(rows, key=lambda r: (not r["me"], r["name"].lower())),
            "meetings": [_meeting(x, _owner(store)) for x in overview["meetings"] if x["board_id"] in mine],
            "today": boards.today(store.settings()).isoformat(),
            "me": {"contact_id": m.id, "role": m.rights["role"], "role_label": roles.role_label(m.rights["role"]),
                   "can": roles.words(store, m.id), "free": free, "limit": m.rights["limit"], "used_today": roles.used_today(store, m.id)}}


# ------------------------------------------------------------------------------ scheduled tasks
def own_task(m: Member, task: dict) -> bool:
    """A reminder to themselves: the only kind a teammate creates, and the only kind they may change."""
    return task.get("type") == "reminder" and task.get("deliver_contact_id") == m.id


def sees_task(store, m: Member, task: dict, mine: set[str] | None = None) -> bool:
    if own_task(m, task):
        return True
    level = m.rights.get("schedule", "own")
    if level == "all":
        return True
    mine = {b["id"] for b in roles.boards_of(store, m.id)} if mine is None else mine
    return level == "boards" and bool(task.get("board_id")) and task["board_id"] in mine


def task_view(m: Member, task: dict) -> dict:
    """Someone else's task is read-only and without its prompt (what Donna is told to do is the owner's)."""
    return {**task, "mine": True} if own_task(m, task) else {**task, "prompt": "", "mine": False}


def tasks(store, m: Member, rows: list[dict]) -> list[dict]:
    mine = {b["id"] for b in roles.boards_of(store, m.id)}
    return [task_view(m, t) for t in rows if sees_task(store, m, t, mine)]


def reminder(m: Member, data: dict) -> dict:
    """What a teammate may schedule from the web: a reminder to themselves. Never an AI task, never to someone else."""
    if not m.rights["reminders"]:
        raise forbid(m, "reminders")
    if data.get("type", "reminder") != "reminder":
        raise HTTPException(403, "Only the super admin can schedule AI tasks. You can set reminders for yourself.")
    message = " ".join(str(data.get("message") or data.get("title") or "").split())[:500]
    if not message:
        raise HTTPException(400, "Say what the reminder is about.")
    keep = {k: data[k] for k in ("run_at", "timezone", "recurrence_type", "recurrence_rule") if data.get(k) is not None}
    return {**keep, "title": str(data.get("title") or message)[:120], "type": "reminder", "permission_mode": "manual",
            "message": message if message.startswith("⏰") else f"⏰ Reminder: {message}", "deliver_contact_id": m.id}
