# tools/board_tools.py — Client boards and the team (donna/boards.py, donna/team_loop.py)
#
# For the owner's own chat: what's happening on a client board, log an update, see who is free, and schedule a
# meeting. Team members use the boards menu on WhatsApp instead (answered in code, no model).

from datetime import timedelta

from donna import boards, team_loop
from mcp_instance import mcp

NOT_READY = "Error: boards aren't available right now."


def _svc():
    return team_loop.service


@mcp.tool()
async def list_boards() -> str:
    """List the client boards: name, stage, open items and the next meeting. Use the name with the other board tools."""
    svc = _svc()
    if not svc:
        return NOT_READY
    rows = boards.list_all(svc.store)
    if not rows:
        return "There are no client boards yet. They are created in the Boards app."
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
    who = ", ".join(f"{p['name']} ({p['role_label']})" for p in boards.people(svc.store, b["id"])) or "nobody yet"
    return boards.digest(svc.store, b, entries_limit=8, brief=tuple(boards.BRIEF)) + f"\nPeople: {who}"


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
        who, want = "", " ".join(assign_to.lower().split())
        if want in ("me", "myself", "owner", "you"):
            who = boards.OWNER
        elif want:
            team = [p for p in boards.people(svc.store, b["id"]) if p["kind"] == "team"]
            match = [p for p in team if p["name"].lower() == want] or [p for p in team if want in p["name"].lower()]
            if len(match) != 1:
                return (f"Error: couldn't tell who '{assign_to}' is on {b['name']}. "
                        f"Team on this board: {', '.join(p['name'] for p in team) or 'nobody yet'}.")
            who = match[0]["contact_id"]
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
