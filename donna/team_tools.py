"""Donna's board tools for a team member's own chat (WhatsApp / Telegram).

Someone who is on a client board works on that board with Donna directly: she answers from the board and does what
their role allows, instead of taking a message for the owner. Two rules hold in code, whatever the model writes:

- the person comes from the turn (`ctx.contact`), never from an argument, and a board is only ever looked up among
  `boards.boards_of(<that person>)`: no other board can be read or changed;
- every action is checked against their role on that board (`boards.CAN`), read from the database at call time.

The same actions are in the poll menu (`team_loop`, the word "boards"); both end in the same functions.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from . import audit, boards, identity
from .boards import BoardError, clock, day_label, minutes_of
from .hub import Tool

GROUP = "team_boards"


def _tool(name: str, description: str, props: dict, required: list[str], writes: bool = False) -> Tool:
    return Tool(name=name, remote=name, server="runtime", group=GROUP, description=description,
                schema={"type": "object", "properties": props, "required": required}, confirm=False, writes=writes)


_BOARD = {"type": "string", "description": "The board's name. May be empty when they are on one board only."}
TOOLS = [
    _tool("my_boards", "The client boards this person is on, their role on each and what that role lets them do. Use it "
          "when they ask what they can do or which boards they have.", {}, []),
    _tool("board_info", "Read one of their client boards. about: status (who the client is, stage, summary, recent "
          "progress, open tasks, next meeting), progress, tasks (with numbers like #12), meetings, people, or "
          "availability (when the team is free on `day`, default tomorrow).",
          {"board": _BOARD, "about": {"type": "string", "enum": ["status", "progress", "tasks", "meetings", "people", "availability"]},
           "day": {"type": "string", "description": "For availability: today, tomorrow or YYYY-MM-DD."}}, []),
    _tool("log_board_progress", "Add an update to their board's progress log, in their words.",
          {"board": _BOARD, "text": {"type": "string"}}, ["text"], writes=True),
    _tool("board_task", "A task on their board. action: add (text, optionally assign_to a team member's name or \"me\", "
          "and due: a day), done or reopen (task: its number like #12, or its words).",
          {"board": _BOARD, "action": {"type": "string", "enum": ["add", "done", "reopen"]}, "task": {"type": "string"},
           "text": {"type": "string"}, "assign_to": {"type": "string"}, "due": {"type": "string", "description": "tomorrow, friday, 12 dec or YYYY-MM-DD"}},
          ["action"], writes=True),
    _tool("request_board_meeting", "Ask for a meeting with everyone on their board. Donna finds a time when all are free "
          "on `day` (default tomorrow); give `start` only if they named a time. A board admin's meeting is booked at "
          "once, anyone else's waits for the owner's OK: the result says which.",
          {"board": _BOARD, "title": {"type": "string"}, "day": {"type": "string", "description": "today, tomorrow, friday or YYYY-MM-DD"},
           "minutes": {"type": "integer", "description": "Default 30."}, "start": {"type": "string", "description": "HH:MM, only if they said a time"}},
          ["title"], writes=True),
    _tool("board_admin", "Board admin actions. action: add_member (value: the name of someone already on the team), "
          "ask_team (ask everyone on the board now when they are free tomorrow), evening_ask (value: the time Donna "
          "asks them every evening, like \"10 pm\", or \"off\"), stage (value: a stage name, or \"next\").",
          {"board": _BOARD, "action": {"type": "string", "enum": ["add_member", "ask_team", "evening_ask", "stage"]},
           "value": {"type": "string"}}, ["action"], writes=True),
]
NAMES = {t.name for t in TOOLS}
# What a tool needs: at least one of these keys of boards.CAN on some board (empty: everyone on a board).
NEEDS = {"my_boards": (), "board_info": (), "log_board_progress": ("log",), "board_task": ("task_done", "add_task"),
         "request_board_meeting": ("schedule",), "board_admin": ("add_member", "ask", "daily_ask", "stage")}


def allowed(store, contact_id: str) -> set[str]:
    """The tools this person's turn may show the model: none unless they are a team member on a board."""
    if not store.row("SELECT 1 FROM team_members WHERE contact_id=?", (contact_id,)):
        return set()
    roles = {b["my_role"] for b in boards.boards_of(store, contact_id)}
    if not roles:
        return set()
    return {name for name, keys in NEEDS.items() if not keys or any(r in boards.CAN[k] for r in roles for k in keys)}


def prompt_block(store, contact: dict, owner: str, tools: set[str]) -> str:
    """Added to a team member's prompt: their boards, their role on each, and that Donna works with them directly."""
    mine = boards.boards_of(store, contact["id"])
    if not mine or not tools:
        return ""
    who = contact["display_name"]
    lines = [f"\n\n{who} is on {owner}'s team. For the client boards below you work with {who} directly, as the team's assistant:"]
    lines += [f"- {b['name']}: {boards.ROLES[b['my_role']].lower()}. Can {boards.can_words(b['my_role'])}." for b in mine]
    lines += [
        "Rules for board work:",
        f"- Answer from the board and do it yourself with these tools: {', '.join(t.name for t in TOOLS if t.name in tools)}. "
        f"Never record a request, and never say you will pass it on to {owner}, for something these tools can do.",
        "- When they ask what they can do, tell them their role on each board and what it allows, from the list above.",
        f"- If their role doesn't allow something, say so plainly and who can do it: the board's admin or {owner}.",
        f"- These are the only boards {who} is on. Never mention or guess at any other board, client or person.",
        "- Sending just the word \"boards\" shows the same things as a menu.",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------------------ helpers
def _board(store, contact_id: str, name: str) -> dict:
    """One of THEIR boards by name. Nothing outside boards_of() is ever searched."""
    mine = boards.boards_of(store, contact_id)
    if not mine:
        raise BoardError("They aren't on any client board.")
    n = (name or "").strip().lower()
    if not n and len(mine) == 1:
        return mine[0]
    exact = [b for b in mine if b["name"].lower() == n]
    part = exact or [b for b in mine if n and n in b["name"].lower()]
    if len(part) == 1:
        return part[0]
    names = ", ".join(b["name"] for b in mine)
    raise BoardError(f"Ask which board they mean: {names}." if not n or part else f"They aren't on a board called \"{name}\". Their boards: {names}.")


def _need(b: dict, key: str) -> None:
    if b["my_role"] not in boards.CAN[key]:
        can = " or ".join(boards.ROLES[r].lower() for r in boards.ROLES if r in boards.CAN[key])
        raise BoardError(f"Their role on {b['name']} is {boards.ROLES[b['my_role']].lower()}, which doesn't allow this (it needs: {can}). "
                         "Tell them so; the board's admin or the owner can do it.")


def _day(store, text: str, default_days: int = 1) -> str:
    settings = store.settings()
    if not (text or "").strip():
        return (boards.today(settings) + timedelta(days=default_days)).isoformat()
    day = boards.parse_day(text, settings)
    if not day:
        raise BoardError(f"\"{text}\" isn't a day I can read, or it has passed. Use today, tomorrow, a weekday or YYYY-MM-DD.")
    return day


def _task_line(i: dict) -> str:
    extra = ", ".join(x for x in (i["assignee_name"], i["due"] and "due " + day_label(i["due"])) if x)
    return f"- #{i['id']} {i['text']}" + (f" ({extra})" if extra else "")


def _find_task(store, b: dict, want: str, done: bool) -> dict:
    rows = [i for i in boards.items(store, b["id"]) if bool(i["done"]) == done]
    w = (want or "").strip().lower()
    if m := re.fullmatch(r"#?(\d+)", w):
        hit = [i for i in rows if i["id"] == int(m.group(1))]
    else:
        hit = [i for i in rows if i["text"].lower() == w] or [i for i in rows if w and w in i["text"].lower()]
    if len(hit) == 1:
        return hit[0]
    kind = "finished" if done else "open"
    if not hit:
        raise BoardError(f"No {kind} task on {b['name']} matches \"{want}\". " + ("They are:\n" + "\n".join(_task_line(i) for i in rows[:12]) if rows else f"There are no {kind} tasks."))
    raise BoardError("Several tasks match; ask which one:\n" + "\n".join(_task_line(i) for i in hit[:8]))


def _person(rows: list[dict], want: str, what: str) -> dict:
    w = (want or "").strip().lower()
    hit = [r for r in rows if r["name"].lower() == w] or [r for r in rows if w and (w in r["name"].lower().split() or w in r["name"].lower())]
    if len(hit) == 1:
        return hit[0]
    names = ", ".join(r["name"] for r in rows) or "nobody"
    raise BoardError(f"{'Several people match' if hit else 'Nobody matches'} \"{want}\" {what}: {names}.")


# ------------------------------------------------------------------------------ the tools
async def _my_boards(store, contact, args, svc) -> str:
    mine = boards.boards_of(store, contact["id"])
    if not mine:
        return "They aren't on any client board."
    return "\n".join(f"- {b['name']} · stage {b['stage']} · their role: {boards.ROLES[b['my_role']].lower()}. Can {boards.can_words(b['my_role'])}."
                     + (f" Evening ask at {clock(minutes_of(b['ask_time']))}." if b.get("ask_time") and b["my_role"] in boards.CAN["daily_ask"] else "")
                     for b in mine)


async def _board_info(store, contact, args, svc) -> str:
    b = _board(store, contact["id"], args.get("board", ""))
    about = str(args.get("about") or "status").strip().lower()
    today = boards.today(store.settings()).isoformat()
    if about in ("progress", "recent", "updates"):
        rows = boards.entries(store, b["id"], 8)
        return f"{b['name']} · recent progress\n" + ("\n".join(
            f"- {datetime.fromtimestamp(e['at']).strftime('%d %b')} · {e['author'] or 'Donna'}: {e['text'][:220]}" for e in rows) or "Nothing logged yet.")
    if about in ("tasks", "items", "todo"):
        rows = boards.items(store, b["id"])
        todo = [i for i in rows if not i["done"]]
        return f"{b['name']} · {len(todo)} open task(s), {len(rows) - len(todo)} done\n" + ("\n".join(_task_line(i) for i in todo[:20]) or "Nothing is open.")
    if about in ("meetings", "upcoming"):
        rows = boards.meetings(store, board_id=b["id"], start_day=today, statuses=("booked", "suggested"))[:6]
        return f"{b['name']} · upcoming meetings\n" + ("\n".join(
            f"- {m['when']} · {m['title']}" + (f" · Join: {m['meet_link']}" if m["meet_link"] else "" if m["status"] == "booked" else " (waiting to be confirmed)")
            for m in rows) or "Nothing is planned.")
    if about in ("people", "members", "team"):
        return f"{b['name']} · people\n" + "\n".join(
            f"- {p['name']} · {p['role_label']}" + (" (client)" if p["kind"] == "client" else "") for p in boards.people(store, b["id"]))
    if about == "availability":
        _need(b, "availability")
        day = _day(store, str(args.get("day", "")))
        on_board = {p["contact_id"] for p in boards.people(store, b["id"]) if p["kind"] == "team"}
        rows = [t for t in boards.team_day(store, day) if t["contact_id"] in on_board]
        return f"{b['name']} · free on {day_label(day)}\n" + "\n".join(f"- {t['name']}: {t['text']}" for t in rows)
    # The team sees who the client is and what is offered; the owner's private context and the price stay with the owner.
    return boards.digest(store, b, brief=("about", "offer")) + f"\nTheir role here: {boards.ROLES[b['my_role']].lower()}."


async def _log(store, contact, args, svc) -> str:
    b = _board(store, contact["id"], args.get("board", ""))
    _need(b, "log")
    text = str(args.get("text", "")).strip()
    if len(text) < 3:
        raise BoardError("Ask them what the update is.")
    boards.add_entry(store, b["id"], text, author=contact["display_name"], source="whatsapp")
    await _tell_owner(svc, f"{contact['display_name']} updated {b['name']}", text[:400], chat=False)
    return f"Added to {b['name']}'s progress."


async def _task(store, contact, args, svc) -> str:
    b = _board(store, contact["id"], args.get("board", ""))
    action = str(args.get("action", "")).strip().lower()
    if action == "add":
        _need(b, "add_task")
        text = str(args.get("text") or args.get("task") or "").strip()
        who, to = "", str(args.get("assign_to", "")).strip()
        team = [p for p in boards.people(store, b["id"]) if p["kind"] == "team"]
        if to.lower() in ("me", "myself", "self"):
            who = next(p for p in team if p["contact_id"] == contact["id"])
        elif to:
            who = _person(team, to, f"on {b['name']}'s team")
        due = _day(store, str(args.get("due", ""))) if str(args.get("due", "")).strip() else ""
        item = boards.add_item(store, b["id"], text, who["contact_id"] if who else "", due)
        await _tell_owner(svc, f"{contact['display_name']} added a task on {b['name']}", item["text"], chat=False)
        return f"Added to {b['name']}: #{item['id']} {item['text']}" + (f" · for {who['name']}" if who else "") + (f" · due {day_label(due)}" if due else "")
    if action in ("done", "reopen"):
        _need(b, "task_done")
        item = _find_task(store, b, str(args.get("task") or args.get("text") or ""), done=action == "reopen")
        boards.update_item(store, b["id"], item["id"], {"done": action == "done"})
        if action == "done":
            await _tell_owner(svc, f"{contact['display_name']} finished a task on {b['name']}", item["text"], chat=False)
        return f"{'Done' if action == 'done' else 'Open again'}: #{item['id']} {item['text']} ({b['name']})."
    raise BoardError("action must be add, done or reopen.")


async def _meeting(store, contact, args, svc) -> str:
    b = _board(store, contact["id"], args.get("board", ""))
    _need(b, "schedule")
    loop = _loop(svc)
    owner = identity.owner_name(store.settings(), store)
    start = str(args.get("start", "")).strip()
    if start:
        m = re.fullmatch(r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?", start, re.I)
        minute = boards._minute(m.group(1), m.group(2), m.group(3)) if m else None
        if minute is None:
            raise BoardError("Give the start as HH:MM, for example 19:30.")
        start = boards.hhmm(minute)
    try:
        minutes = int(args.get("minutes") or 30)
    except (TypeError, ValueError):
        minutes = 30
    res = await loop.request_meeting(contact, b, str(args.get("title", "")).strip()[:120], _day(store, str(args.get("day", ""))), minutes, start)
    m = res["meeting"]
    if res["booked"]:
        return (f"Booked: {m['title']} · {m['when']} · {m['minutes']} min" + (f" · Join: {m['meet_link']}" if m["meet_link"] else "") + ". "
                + ("Everyone on the board, they included, was sent the link on WhatsApp just now: don't repeat it." if res["told"]
                   else "The team on the board was sent the link.") + f" {owner} was told.")
    return (f"Requested (M{m['id']}): {m['title']} · {res['when']} · {m['minutes']} min. It is NOT booked yet: it waits for {owner} to "
            "confirm, and everyone gets the link when it is.")


async def _admin(store, contact, args, svc) -> str:
    b = _board(store, contact["id"], args.get("board", ""))
    action, value, name = str(args.get("action", "")).strip().lower(), str(args.get("value", "")).strip(), contact["display_name"]
    if action == "add_member":
        _need(b, "add_member")
        others = [m for m in boards.members(store) if b["id"] not in m["boards"]]
        if not others:
            raise BoardError(f"Everyone on the team is already on {b['name']}. Only the owner can create a new team member.")
        m = _person(others, value, "among the team members not yet on this board")
        boards.add_team_person(store, b["id"], m["contact_id"], by=name)
        invited = await _loop(svc).invite(b["id"], m["contact_id"], by=name)
        await _tell_owner(svc, f"{name} added {m['name']} to {b['name']}", "", chat=False)
        return f"{m['name']} is now on {b['name']} as a member. " + ("They were told on WhatsApp." if invited["ok"] else f"They couldn't be told: {invited['message']}")
    if action == "ask_team":
        _need(b, "ask")
        res = await _loop(svc).ask_board(b["id"], skip=contact["id"])
        said = [f"Asked {', '.join(res['asked'])} when they are free on {day_label(res['day'])}; each answer will be sent to them here."] if res["asked"] else []
        said += [f"Already answered: {', '.join(res['answered'])}."] if res["answered"] else []
        said += [f"Couldn't reach {', '.join(res['skipped'])}."] if res["skipped"] else []
        return " ".join(said) or f"Nobody on {b['name']} to ask yet."
    if action == "evening_ask":
        _need(b, "daily_ask")
        from .team_loop import evening_time   # team_loop imports the agent, which imports the runtime tools
        at = evening_time(value)
        if at is None:
            raise BoardError("Ask them for the time, like \"10 pm\" or \"21:30\", or \"off\" to stop it.")
        boards.update(store, b["id"], {"ask_time": at}, author=name)
        await _tell_owner(svc, f"{name} " + (f"set {b['name']}'s evening ask to {clock(minutes_of(at))}" if at else f"switched off {b['name']}'s evening ask"),
                                        "Every evening I'll ask that board's team when they are free the next day. You can change it on the board, under People." if at else "")
        return (f"Set: every evening at {clock(minutes_of(at))} Donna asks everyone on {b['name']} when they are free the next day, and sends "
                "them each answer." if at else f"The evening ask for {b['name']} is off.")
    if action == "stage":
        _need(b, "stage")
        stages = b["stages"]
        if value.lower() == "next":
            at = stages.index(b["stage"]) if b["stage"] in stages else -1
            if at + 1 >= len(stages):
                raise BoardError(f"{b['name']} is already at its last stage, {b['stage']}.")
            value = stages[at + 1]
        match = next((s for s in stages if s.lower() == value.lower()), None)
        if not match:
            raise BoardError(f"The stages of {b['name']} are: {' → '.join(stages)}.")
        boards.update(store, b["id"], {"stage": match}, author=name)
        await _tell_owner(svc, f"{name} moved {b['name']} to {match}", "", chat=False)
        return f"{b['name']} is now at the stage {match}."
    raise BoardError("action must be add_member, ask_team, evening_ask or stage.")


async def _tell_owner(svc, title: str, body: str = "", chat: bool = True) -> None:
    if svc.channels:
        await svc.channels.notify_owner(title, body, chat=chat)


def _loop(svc):
    loop = getattr(svc.channels, "team", None)
    if not loop:
        raise BoardError("The team service isn't running right now.")
    return loop


HANDLERS = {"my_boards": _my_boards, "board_info": _board_info, "log_board_progress": _log, "board_task": _task,
            "request_board_meeting": _meeting, "board_admin": _admin}


async def call(name: str, args: dict, ctx, store, svc) -> tuple[bool, str]:
    contact = ctx.contact if ctx is not None and ctx.is_contact else None
    if not contact or name not in allowed(store, contact["id"]):   # checked again here, at call time
        return False, "Error: this is only for a team member, about a client board they are on."
    try:
        out = await HANDLERS[name](store, contact, args or {}, svc)
    except BoardError as e:
        return False, f"Error: {e}"
    if next(t for t in TOOLS if t.name == name).writes:
        audit.record(store, f"contact:{contact['id']}", "board.team_tool", str((args or {}).get("board", "")), tool=name,
                     did=str((args or {}).get("action", "")), result=out[:200])
    return True, out
