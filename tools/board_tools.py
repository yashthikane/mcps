# tools/board_tools.py — Client boards and the team (donna/boards.py, donna/team_loop.py)
#
# For the owner's own chat (on the web and on their phone): create a board, read it, and change everything on it:
# the client brief, the stage, tasks, people, the progress log and meetings. Team members use the boards menu on
# WhatsApp instead (answered in code, no model); contacts never get these tools.

from datetime import timedelta

from donna import boards, tasks, team_loop
from mcp_instance import mcp

NOT_READY = "Error: boards aren't available right now."
FACTS = ("industry", "location", "website", "since", "value")   # the short facts kept in a board's props
CLEAR = ("-", "none", "clear")                                    # what the model passes to empty a field


def _svc():
    return team_loop.service


def _who(store, b: dict, assign_to: str) -> str:
    """'' | 'owner' | a team member's contact id, from "me" or a name. Raises BoardError when the name is unclear."""
    want = " ".join(assign_to.lower().split())
    if want in ("", "nobody", "no one", "unassigned", *CLEAR):
        return ""
    if want in ("me", "myself", "owner", "you"):
        return boards.OWNER
    team = [p for p in boards.people(store, b["id"]) if p["kind"] == "team"]
    match = [p for p in team if p["name"].lower() == want] or [p for p in team if want in p["name"].lower()]
    if len(match) != 1:
        raise boards.BoardError(f"couldn't tell who '{assign_to}' is on {b['name']}. "
                                f"Team on this board: {', '.join(p['name'] for p in team) or 'nobody yet'}.")
    return match[0]["contact_id"]


def _one(rows: list[dict], want: str, key: str, what: str, where: str) -> dict:
    """The single row whose `key` matches `want` (exact, then partial). Raises BoardError."""
    w = " ".join(want.lower().split())
    match = [r for r in rows if r[key].lower() == w] or [r for r in rows if w and w in r[key].lower()]
    if len(match) == 1:
        return match[0]
    names = ", ".join(r[key] for r in (match or rows)[:8]) or "none"
    raise boards.BoardError(f"{'several' if match else 'no'} {what} on {where} match{'' if match else 'es'} '{want}'. There: {names}.")


def _task_line(i: dict) -> str:
    extra = ", ".join(x for x in (i["assignee_name"], i["due"] and "due " + boards.day_label(i["due"])) if x)
    return f"- #{i['id']} {i['text']}" + (f" ({extra})" if extra else "")


@mcp.tool()
async def list_boards() -> str:
    """List the client boards: name, stage, open items and the next meeting. Use the name with the other board tools."""
    svc = _svc()
    if not svc:
        return NOT_READY
    rows = boards.list_all(svc.store)
    if not rows:
        return "There are no client boards yet. Make one with create_board."
    return "\n".join(f"- {b['name']} · stage {b['stage']} · {b['open_items']} open item(s)"
                     + (f" · next: {b['next_meeting']['title']}, {b['next_meeting']['when']}" if b["next_meeting"] else " · nothing planned")
                     for b in rows)


@mcp.tool()
async def board_status(board: str) -> str:
    """A client board: who the client is, what we are offering them, context, stage, summary, recent progress,
    open items, people and upcoming meetings. board: the board's name (or part of it)."""
    svc = _svc()
    if not svc:
        return NOT_READY
    try:
        b = boards.find(svc.store, board)
    except boards.BoardError as e:
        return f"Error: {e}"
    store = svc.store
    out = [boards.digest(store, b, entries_limit=8, brief=tuple(boards.BRIEF))]
    if b["props"].get("value"):
        out.append(f"Proposed value: {b['props']['value']}")
    out.append("Stages: " + " → ".join(b["stages"]))
    todo = [i for i in boards.items(store, b["id"]) if not i["done"]]
    if todo:
        out.append(f"Open tasks ({len(todo)}):\n" + "\n".join(_task_line(i) for i in todo[:20]))
    ahead = boards.meetings(store, board_id=b["id"], start_day=boards.today(store.settings()).isoformat(), statuses=("booked", "suggested"))
    if len(ahead) > 1:
        out.append("Meetings ahead: " + "; ".join(f"{m['title']} · {m['when']}" for m in ahead[:6]))
    who = [f"{p['name']} ({'team' if p['kind'] == 'team' else 'client'}, {p['role_label']}" + (f", {p['email']}" if p["email"] else "") + ")"
           for p in boards.people(store, b["id"])]
    out.append("People: " + ("; ".join(who) or "nobody yet"))
    return "\n".join(out)


@mcp.tool()
async def create_board(name: str, template: str = "freelance", tagline: str = "", about: str = "", offer: str = "",
                       context: str = "", industry: str = "", location: str = "", website: str = "", value: str = "") -> str:
    """Make a new client board. name: the client or project. template: freelance (default), retainer, discovery
    or internal. tagline: one short line. about: who the client is and what they do. industry, location, website:
    short facts. offer (what we offer them), context (background to remember), value (the proposed price): only
    what the user told you, never a guess.
    From a client's website: read it with read_webpage first, then fill name, tagline, about, industry and
    website from the page; leave out what the page doesn't say."""
    svc = _svc()
    if not svc:
        return NOT_READY
    store, name = svc.store, " ".join(name.split())
    if any(b["name"].lower() == name.lower() for b in boards.list_all(store)):
        return f"Error: there is already a board called {name}. Change it with update_board."
    facts = {"industry": industry, "location": location, "website": website, "value": value}
    try:
        b = boards.create(store, name, template.strip().lower() or "freelance", tagline, props=facts)
        b = boards.update(store, b["id"], {"about": about, "offer": offer, "context": context})
    except boards.BoardError as e:
        return f"Error: {e}"
    filled = {"tagline": b["tagline"], **{k: b[k] for k in boards.BRIEF}, **{k: b["props"].get(k, "") for k in facts}}
    return (f"Created the board {b['name']} (stage {b['stage']}, with {len(boards.items(store, b['id']))} starter tasks). "
            f"Filled in: {', '.join(k for k, v in filled.items() if v) or 'nothing yet'}. "
            f"Still empty: {', '.join(k for k, v in filled.items() if not v) or 'nothing'}. It is in the Client boards app.")


@mcp.tool()
async def update_board(board: str, name: str = "", tagline: str = "", stage: str = "", summary: str = "", about: str = "",
                       offer: str = "", context: str = "", industry: str = "", location: str = "", website: str = "",
                       since: str = "", value: str = "", daily_ask: str = "") -> str:
    """Change a client board. board: its name. Pass only what changes; each value replaces the old one ("-" empties
    it). stage: one of the board's stages, or "next". summary: where things stand now. about / offer / context:
    the client brief (to add a line instead of replacing, use note_about_client). industry, location, website,
    since (client since), value (proposed value): short facts. daily_ask: HH:MM, the time Donna asks this board's
    team every evening when they are free the next day ("off" stops it)."""
    svc = _svc()
    if not svc:
        return NOT_READY
    store = svc.store
    given = {"name": name, "tagline": tagline, "summary": summary, "about": about, "offer": offer, "context": context}
    facts = {"industry": industry, "location": location, "website": website, "since": since, "value": value}
    try:
        b = boards.find(store, board)
        patch = {k: ("" if v.strip().lower() in CLEAR else v) for k, v in given.items() if v.strip()}
        if any(v.strip() for v in facts.values()):
            patch["props"] = {**b["props"], **{k: ("" if v.strip().lower() in CLEAR else v.strip()) for k, v in facts.items() if v.strip()}}
        if stage.strip():
            want, at = stage.strip().lower(), b["stages"].index(b["stage"]) if b["stage"] in b["stages"] else -1
            if want == "next":
                if at + 1 >= len(b["stages"]):
                    return f"Error: {b['name']} is already at the last stage ({b['stage']})."
                patch["stage"] = b["stages"][at + 1]
            else:
                patch["stage"] = next((s for s in b["stages"] if s.lower() == want), stage.strip())
        if daily_ask.strip():
            patch["ask_time"] = "" if daily_ask.strip().lower() in ("off", *CLEAR) else daily_ask.strip()
        if not patch:
            return "Error: say what to change."
        new = boards.update(store, b["id"], patch, author="You" if "ask_time" in patch else "Donna")
    except boards.BoardError as e:
        return f"Error: {e}"
    changed = [k.replace("ask_time", "daily ask") for k in patch if k != "props"] + [k for k, v in facts.items() if v.strip()]
    return f"Updated {new['name']}: {', '.join(changed)}." + (f" Stage is now {new['stage']}." if "stage" in patch else "")


@mcp.tool()
async def delete_board(board: str) -> str:
    """Delete a client board with its tasks, people, progress and meetings. This can't be undone. board: its name.
    Its scheduled tasks are kept, without a client."""
    svc = _svc()
    if not svc:
        return NOT_READY
    try:
        b = boards.find(svc.store, board)
        boards.delete(svc.store, b["id"])
    except boards.BoardError as e:
        return f"Error: {e}"
    try:
        if tasks.service:
            await tasks.service.unlink_board(b["id"])
    except Exception:  # noqa: BLE001 - scheduling (PostgreSQL) is optional
        pass
    return f"Deleted the board {b['name']}."


@mcp.tool()
async def note_about_client(board: str, section: str, text: str) -> str:
    """Note something down in a client board's brief. board: the board's name. section: about (who the client
    is), offer (what we are offering them) or context (background to remember). text: one or two sentences;
    it is added to what is already there."""
    svc = _svc()
    if not svc:
        return NOT_READY
    section = section.strip().lower()
    try:
        b = boards.find(svc.store, board)
        boards.add_to_brief(svc.store, b["id"], section, text)
    except boards.BoardError as e:
        return f"Error: {e}"
    return f"Noted on {b['name']} under “{boards.BRIEF[section]}”."


@mcp.tool()
async def log_board_update(board: str, text: str, kind: str = "update") -> str:
    """Add an entry to a client board's progress log. board: the board's name. text: what happened, in a sentence
    or two. kind: update (default), decision, or note."""
    svc = _svc()
    if not svc:
        return NOT_READY
    if kind not in ("update", "decision", "note"):
        return "Error: kind must be update, decision or note."
    try:
        b = boards.find(svc.store, board)
        boards.add_entry(svc.store, b["id"], text, kind=kind, author="You", source="donna")
    except boards.BoardError as e:
        return f"Error: {e}"
    return f"Added to {b['name']}'s progress."


@mcp.tool()
async def add_board_task(board: str, text: str, assign_to: str = "", due: str = "") -> str:
    """Add a task (an open item) to a client board. board: the board's name. text: what needs doing.
    assign_to: "me", or the name of a team member on that board; empty = nobody yet.
    due: YYYY-MM-DD, "today", "tomorrow" or a weekday; empty = no date.
    (For something Donna should do or send at a time, use schedule_task with its `board` instead.)"""
    svc = _svc()
    if not svc:
        return NOT_READY
    try:
        b = boards.find(svc.store, board)
        who = _who(svc.store, b, assign_to)
        day = boards.parse_day(due, svc.store.settings()) if due.strip() else ""
        if due.strip() and not day:
            return "Error: due must be YYYY-MM-DD, today, tomorrow or a weekday (not a past day)."
        item = boards.add_item(svc.store, b["id"], text, who, day)
    except boards.BoardError as e:
        return f"Error: {e}"
    name = "you" if who == boards.OWNER else next((p["name"] for p in boards.people(svc.store, b["id"]) if p["contact_id"] == who), "")
    return (f"Added to {b['name']}: {item['text']}" + (f" · for {name}" if name else "")
            + (f" · due {boards.day_label(day)}" if day else ""))


@mcp.tool()
async def update_board_task(board: str, task: str, status: str = "", text: str = "", assign_to: str = "", due: str = "",
                            remove: bool = False) -> str:
    """Change a task on a client board. board: its name. task: the task's number (#12, from board_status) or part
    of its words. status: "done" or "open". text: new words. assign_to: "me", a team member on the board, or
    "nobody". due: YYYY-MM-DD, "today", "tomorrow", a weekday, or "none". remove: true deletes the task."""
    svc = _svc()
    if not svc:
        return NOT_READY
    store = svc.store
    try:
        b = boards.find(store, board)
        rows, want = boards.items(store, b["id"]), task.strip().lstrip("#")
        item = next((i for i in rows if want.isdigit() and i["id"] == int(want)), None)
        if not item:   # by its words: open tasks first, so a finished one with the same words doesn't get in the way
            todo = [i for i in rows if not i["done"]]
            item = _one(todo if any(want.lower() in i["text"].lower() for i in todo) else rows, want, "text", "task", b["name"])
        if remove:
            boards.delete_item(store, b["id"], item["id"])
            return f"Removed from {b['name']}: {item['text']}"
        patch, state = {}, status.strip().lower()
        if state:
            if state not in ("done", "open"):
                return "Error: status must be done or open."
            patch["done"] = state == "done"
        if text.strip():
            patch["text"] = text
        if assign_to.strip():
            patch["assignee"] = _who(store, b, assign_to)
        if due.strip():
            day = "" if due.strip().lower() in ("none", "no date", *CLEAR) else boards.parse_day(due, store.settings())
            if day is None:
                return "Error: due must be YYYY-MM-DD, today, tomorrow, a weekday or none (not a past day)."
            patch["due"] = day
        if not patch:
            return "Error: say what to change on the task."
        boards.update_item(store, b["id"], item["id"], patch)
    except boards.BoardError as e:
        return f"Error: {e}"
    now = next(i for i in boards.items(store, b["id"]) if i["id"] == item["id"])
    return f"{b['name']}: {'done' if now['done'] else 'open'} {_task_line(now)[2:]}"


@mcp.tool()
async def add_board_person(board: str, name: str, kind: str = "client", role: str = "", email: str = "", phone: str = "",
                           invite: bool = False) -> str:
    """Put someone on a client board, or change their role there. board: its name. name: the person.
    kind: "client" (someone from the client: only stored, and emailed meeting invites) or "team" (one of your team
    members, by name; they then see this board on WhatsApp). role: for team admin, lead, poc or member (default);
    for a client any words, e.g. "Founder". email, phone: for a client person. invite: true also tells a team
    member on WhatsApp that they are on the board and what they can do there."""
    svc = _svc()
    if not svc:
        return NOT_READY
    store, kind = svc.store, kind.strip().lower() or "client"
    try:
        b = boards.find(store, board)
        on_board = [p for p in boards.people(store, b["id"]) if p["kind"] == kind]
        if kind == "team":
            role = role.strip().lower() or "member"
            m = _one(boards.members(store), name, "name", "team member", "your team")
            already = next((p for p in on_board if p["contact_id"] == m["contact_id"]), None)
            if already:
                boards.update_person(store, b["id"], already["id"], {"role": role})
                told = " " + (await svc.invite(b["id"], m["contact_id"]))["message"] if invite else ""
                return f"{m['name']} is now {boards.ROLES[role].lower()} on {b['name']}.{told}"
            boards.add_team_person(store, b["id"], m["contact_id"], role, by="Donna")
            told = (await svc.invite(b["id"], m["contact_id"]))["message"] if invite else "They haven't been told on WhatsApp (invite=true does that)."
            return f"Added {m['name']} to {b['name']} as {boards.ROLES[role].lower()}. {told}"
        if kind != "client":
            return "Error: kind must be client or team."
        already = next((p for p in on_board if p["name"].lower() == " ".join(name.lower().split())), None)
        if already:
            boards.update_person(store, b["id"], already["id"], {k: v for k, v in (("role", role), ("email", email), ("phone", phone)) if v.strip()})
            return f"Updated {already['name']} on {b['name']}."
        p = boards.add_client_person(store, b["id"], name, email, phone, role or "Client")
        return f"Added {p['name']} ({p['role']}) to {b['name']} as a client contact."
    except boards.BoardError as e:
        return f"Error: {e}"


@mcp.tool()
async def remove_board_person(board: str, name: str) -> str:
    """Take someone off a client board (a team member or a client person). board: its name. name: the person.
    Their tasks stay on the board, with nobody on them."""
    svc = _svc()
    if not svc:
        return NOT_READY
    try:
        b = boards.find(svc.store, board)
        p = _one(boards.people(svc.store, b["id"]), name, "name", "person", b["name"])
        boards.remove_person(svc.store, b["id"], p["id"])
    except boards.BoardError as e:
        return f"Error: {e}"
    return f"Removed {p['name']} from {b['name']}."


@mcp.tool()
async def team_availability(day: str = "") -> str:
    """When each team member is free on a day, from their answers to Donna's evening check-in.
    day: YYYY-MM-DD, "today" or "tomorrow" (default tomorrow)."""
    svc = _svc()
    if not svc:
        return NOT_READY
    settings = svc.store.settings()
    d = boards.parse_day(day, settings) if day else (boards.today(settings) + timedelta(days=1)).isoformat()
    if not d:
        return "Error: day must be YYYY-MM-DD, today or tomorrow (not a past day)."
    rows = boards.team_day(svc.store, d)
    if not rows:
        return "There are no team members yet. They are created in the Team app."
    return f"Free on {boards.day_label(d)}:\n" + "\n".join(
        f"- {t['name']}: {t['text']}" + ("" if t["answered"] or not t["asked"] else " (asked, no answer yet)") for t in rows)


@mcp.tool()
async def schedule_board_meeting(board: str, title: str, day: str, duration_minutes: int = 30, start_time: str = "",
                                 include_client: bool = False) -> str:
    """Book a meeting for a client board: a Google Calendar event with a Meet link. The board's team members are
    told on WhatsApp and everyone with an email gets the invite.
    board: the board's name. day: YYYY-MM-DD, "today" or "tomorrow". start_time: HH:MM (24h); leave empty and the
    first time when everyone is free is used (from their check-in answers and your calendar).
    include_client: true to invite the board's client people by email too."""
    svc = _svc()
    if not svc:
        return NOT_READY
    settings = svc.store.settings()
    try:
        b = boards.find(svc.store, board)
        d = boards.parse_day(day, settings)
        if not d:
            return "Error: day must be YYYY-MM-DD, today or tomorrow (not a past day)."
        m = boards.create_meeting(svc.store, b["id"], title, d, duration_minutes, start_time,
                                  attendees=boards.default_attendees(svc.store, b["id"], include_client), requested_by="You")
    except boards.BoardError as e:
        return f"Error: {e}"
    res = await svc.book(m["id"])
    if not res["ok"]:
        await svc.cancel(m["id"], tell=False)
        return f"Error: {res['message']}"
    return res["message"]


@mcp.tool()
async def cancel_board_meeting(board: str, meeting: str = "") -> str:
    """Cancel an upcoming meeting of a client board: the calendar event is deleted and the team is told on WhatsApp.
    board: its name. meeting: part of the meeting's title; may be empty when the board has only one ahead."""
    svc = _svc()
    if not svc:
        return NOT_READY
    store = svc.store
    try:
        b = boards.find(store, board)
        ahead = boards.meetings(store, board_id=b["id"], start_day=boards.today(store.settings()).isoformat(), statuses=("booked", "suggested"))
        if not ahead:
            return f"Error: {b['name']} has no meeting ahead."
        m = ahead[0] if len(ahead) == 1 and not meeting.strip() else _one(ahead, meeting, "title", "meeting", b["name"])
    except boards.BoardError as e:
        return f"Error: {e}"
    res = await svc.cancel(m["id"])
    return f"Cancelled {m['title']} ({m['when']}) on {b['name']}." if res["ok"] else f"Error: {res['message']}"
