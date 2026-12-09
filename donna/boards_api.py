"""HTTP routes for client boards and the team (`/api/v1/boards…`, `/api/v1/team…`, `/api/v1/meetings…`).
The rules live in boards.py and team_loop.py; this file only translates."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import audit, boards, contacts, team_loop
from .channels.base import ChannelError

router = APIRouter(prefix="/api/v1")


def S(request: Request):
    return request.app.state.store


def T(request: Request) -> team_loop.TeamLoop:
    return request.app.state.team


def _try(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (boards.BoardError, contacts.ContactError) as e:
        raise HTTPException(400, str(e)) from e


# =============================================================================== team
class MemberIn(BaseModel):
    contact_id: str | None = None      # an existing contact; otherwise name + phone create one
    name: str = ""
    phone: str = ""
    channel_id: str = "whatsapp"
    email: str = ""
    title: str = ""
    job_hours: dict | None = None
    checkin: bool = True


class MemberPatch(BaseModel):
    name: str | None = None
    email: str | None = None
    title: str | None = None
    job_hours: dict | None = None
    checkin: bool | None = None


@router.get("/team")
def team(request: Request, day: str = ""):
    store = S(request)
    settings = store.settings()
    day = day or (boards.today(settings) + timedelta(days=1)).isoformat()
    try:
        out = T(request).overview(day)
    except ValueError as e:
        raise HTTPException(400, "day must be YYYY-MM-DD") from e
    member_ids = {m["contact_id"] for m in out["team"]}
    out["today"] = boards.today(settings).isoformat()
    out["candidates"] = [{"id": c["id"], "name": c["display_name"]} for c in contacts.list_all(store)
                         if not c["is_owner"] and not c["discovered"] and c["id"] not in member_ids]
    out["settings"] = {k: settings.get(k) for k in ("team_loop_enabled", "team_checkin_time", "team_nudge_time", "team_plan_time",
                                                    "team_brief_time", "team_days", "team_reminder_minutes", "board_ai_suggestions",
                                                    "board_admins_book")}
    out["messages"] = {k: {"default": v, "text": (settings.get("board_messages") or {}).get(k) or v} for k, v in team_loop.MESSAGES.items()}
    out["waiting"] = boards.meetings(store, start_day=out["today"], statuses=("suggested",))
    return out


@router.post("/team/members")
def create_member(body: MemberIn, request: Request):
    """Create a team member: an existing contact, or a new one from a name and a WhatsApp number."""
    store = S(request)
    cid, made = body.contact_id, False
    if not cid:
        if not body.name.strip() or not body.phone.strip():
            raise HTTPException(400, "Give the name and the WhatsApp number.")
        from .channels.registry import REGISTRY
        if body.channel_id not in REGISTRY:
            raise HTTPException(400, f"Unknown channel: {body.channel_id}")
        try:
            external_id, phone = request.app.state.channels.adapter(body.channel_id).identity_for(body.phone)
        except ChannelError as e:
            raise HTTPException(400, str(e)) from e
        taken = store.row("SELECT contact_id FROM contact_identities WHERE channel_id=? AND (external_id=? OR (phone<>'' AND phone=?))",
                          (body.channel_id, external_id, contacts.digits(phone)))
        if taken:
            cid = taken["contact_id"]
            if (contacts.get(store, cid) or {}).get("discovered"):   # only seen as an unknown sender so far: use the name given
                contacts.update(store, cid, {"display_name": body.name.strip()})
        else:
            c = _try(contacts.create, store, body.name, mode="auto", relationship="colleague")
            cid, made = c["id"], True
            try:
                contacts.add_identity(store, cid, body.channel_id, external_id, phone, verified=True)
            except contacts.ContactError as e:
                contacts.delete(store, cid)
                raise HTTPException(400, str(e)) from e
    try:
        m = boards.create_member(store, cid, body.email, body.title, body.job_hours, body.checkin)
    except boards.BoardError as e:
        if made:
            contacts.delete(store, cid)
        raise HTTPException(400, str(e)) from e
    audit.record(store, "owner", "team.member.create", cid)
    return m


@router.patch("/team/members/{contact_id}")
def patch_member(contact_id: str, body: MemberPatch, request: Request):
    return _try(boards.update_member, S(request), contact_id, body.model_dump(exclude_none=True))


@router.delete("/team/members/{contact_id}")
def delete_member(contact_id: str, request: Request):
    boards.remove_member(S(request), contact_id)
    audit.record(S(request), "owner", "team.member.remove", contact_id)
    return {"ok": True}


class CheckinIn(BaseModel):
    day: str | None = None
    contact_ids: list[str] | None = None


@router.post("/team/checkin")
async def ask_now(body: CheckinIn, request: Request):
    """Ask now (everyone with the check-in on, or the people named), even if they were asked already."""
    return await T(request).checkin(body.day, set(body.contact_ids) if body.contact_ids else None, again=True)


@router.post("/team/plan")
async def plan_now(body: CheckinIn, request: Request):
    return await T(request).plan(body.day, tell_owner=False)


@router.post("/team/brief")
async def brief_now(request: Request):
    return await T(request).brief()


class AvailabilityIn(BaseModel):
    contact_id: str
    day: str
    text: str


@router.post("/team/availability")
def set_availability(body: AvailabilityIn, request: Request):
    """Enter someone's free time yourself (they told you on a call): the same words they would type."""
    store = S(request)
    if not boards.member(store, body.contact_id):
        raise HTTPException(404, "That person isn't a team member.")
    slots = boards.parse_times(body.text)
    if slots is None:
        raise HTTPException(400, "Write times like \"7 – 9 pm\", \"after 6\", \"morning\" or \"not free\".")
    return boards.set_availability(store, body.contact_id, body.day, slots, body.text)


class MessagesIn(BaseModel):
    messages: dict[str, str]


@router.put("/team/messages")
def put_messages(body: MessagesIn, request: Request):
    unknown = set(body.messages) - set(team_loop.MESSAGES)
    if unknown:
        raise HTTPException(400, f"Unknown message: {', '.join(sorted(unknown))}")
    saved = {k: v.strip()[:600] for k, v in body.messages.items() if v.strip() and v.strip() != team_loop.MESSAGES[k]}
    S(request).set_settings(board_messages=saved)
    return {"ok": True, "messages": saved}


# =============================================================================== boards
class BoardIn(BaseModel):
    name: str
    template: str = "freelance"
    tagline: str = ""
    cover: str = ""


class BoardPatch(BaseModel):
    name: str | None = None
    tagline: str | None = None
    summary: str | None = None
    about: str | None = None       # the client brief: who they are,
    offer: str | None = None       # what we are offering them,
    context: str | None = None     # and context to remember
    stage: str | None = None
    props: dict | None = None
    cover: str | None = None
    icon: str | None = None
    archived: bool | None = None
    ask_time: str | None = None    # 'HH:MM': the board's own evening "when are you free tomorrow?"; '' switches it off


@router.get("/boards")
def list_boards(request: Request, archived: bool = False):
    store = S(request)
    settings = store.settings()
    today = boards.today(settings).isoformat()
    return {"boards": boards.list_all(store, archived), "templates": boards.TEMPLATES, "covers": list(boards.ART_COVERS),
            "roles": boards.ROLES, "today": today,
            "today_meetings": boards.meetings(store, day=today, statuses=("booked", "suggested")),
            "waiting": boards.meetings(store, start_day=today, statuses=("suggested",))}


@router.post("/boards")
def create_board(body: BoardIn, request: Request):
    b = _try(boards.create, S(request), body.name, body.template, body.tagline, body.cover)
    audit.record(S(request), "owner", "board.create", b["id"], name=b["name"])
    return b


@router.get("/boards/{board_id}")
def get_board(board_id: str, request: Request):
    store = S(request)
    out = _try(boards.full, store, board_id)
    out["today"] = boards.today(store.settings()).isoformat()
    on_board = {p["contact_id"] for p in out["people"] if p["kind"] == "team"}
    out["team"] = [m for m in boards.members(store) if m["contact_id"] not in on_board]   # who can still be added
    out["hints"] = boards.rule_suggestions(store, out) if not out["suggestions"] else []
    return out


@router.patch("/boards/{board_id}")
def patch_board(board_id: str, body: BoardPatch, request: Request):
    return _try(boards.update, S(request), board_id, body.model_dump(exclude_none=True))


@router.delete("/boards/{board_id}")
async def delete_board(board_id: str, request: Request):
    _try(boards.delete, S(request), board_id)
    try:   # its scheduled tasks stay, without a client
        await request.app.state.tasks.unlink_board(board_id)
    except Exception:  # noqa: BLE001 - scheduling (PostgreSQL) is optional
        pass
    audit.record(S(request), "owner", "board.delete", board_id)
    return {"ok": True}


@router.post("/boards/{board_id}/image/{slot}")
async def upload_image(board_id: str, slot: str, file: UploadFile, request: Request):
    """Upload the cover or the profile picture (slot = cover | icon): JPEG, PNG or WebP, up to 6 MB."""
    data = await file.read(boards.MAX_IMAGE + 1)
    return _try(boards.set_image, S(request), board_id, slot, data)


@router.get("/board-images/{name}")
def board_image(name: str):
    target = boards.image_path(name)
    if not target:
        raise HTTPException(404, "No such picture")
    return FileResponse(target, headers={"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"})


class PersonIn(BaseModel):
    contact_id: str | None = None      # an existing team member
    role: str = "member"
    name: str = ""                      # a client person
    email: str = ""
    phone: str = ""
    invite: bool = False                # a team member: also tell them on WhatsApp


class PersonPatch(BaseModel):
    role: str | None = None
    name: str | None = None
    email: str | None = None
    phone: str | None = None


@router.post("/boards/{board_id}/people")
async def add_person(board_id: str, body: PersonIn, request: Request):
    """Add an existing team member to the board (contact_id + role), or a client person (name, email, phone)."""
    store = S(request)
    if body.contact_id:
        _try(boards.add_team_person, store, board_id, body.contact_id, body.role)
        if body.invite:   # the person is on the board either way; a message that didn't go out shows as "not told yet"
            await T(request).invite(board_id, body.contact_id)
    else:
        _try(boards.add_client_person, store, board_id, body.name, body.email, body.phone, body.role if body.role != "member" else "Client")
    return boards.people(store, board_id)


@router.post("/boards/{board_id}/ask")
async def ask_board_now(board_id: str, request: Request):
    """Ask this board's team now when they are free tomorrow (those who answered already aren't asked again)."""
    _try(boards.need, S(request), board_id)
    return await T(request).ask_board(board_id)


@router.post("/boards/{board_id}/people/{person_id}/invite")
async def invite_person(board_id: str, person_id: int, request: Request):
    """Tell a team member on WhatsApp that they are on this board and what they can do there."""
    store = S(request)
    p = next((p for p in _try(boards.people, store, board_id) if p["id"] == person_id and p["kind"] == "team"), None)
    if not p:
        raise HTTPException(404, "That team member isn't on this board.")
    res = await T(request).invite(board_id, p["contact_id"])
    if not res["ok"]:
        raise HTTPException(400, res["message"])
    return {**res, "people": boards.people(store, board_id)}


@router.patch("/boards/{board_id}/people/{person_id}")
def patch_person(board_id: str, person_id: int, body: PersonPatch, request: Request):
    _try(boards.update_person, S(request), board_id, person_id, body.model_dump(exclude_none=True))
    return boards.people(S(request), board_id)


@router.delete("/boards/{board_id}/people/{person_id}")
def delete_person(board_id: str, person_id: int, request: Request):
    boards.remove_person(S(request), board_id, person_id)
    return boards.people(S(request), board_id)


class EntryIn(BaseModel):
    text: str
    kind: str = "update"


@router.post("/boards/{board_id}/entries")
def add_entry(board_id: str, body: EntryIn, request: Request):
    store = S(request)
    _try(boards.need, store, board_id)
    if body.kind not in ("update", "decision", "note", "meeting"):
        raise HTTPException(400, "kind must be update, decision, note or meeting")
    return _try(boards.add_entry, store, board_id, body.text, body.kind, "You", "notes" if body.kind == "meeting" else "web")


@router.delete("/boards/{board_id}/entries/{entry_id}")
def delete_entry(board_id: str, entry_id: int, request: Request):
    boards.delete_entry(S(request), board_id, entry_id)
    return {"ok": True}


class ItemIn(BaseModel):
    text: str = ""
    assignee: str = ""                 # "" nobody, "owner" you, or a team member's contact id
    due: str = ""                      # YYYY-MM-DD


class ItemPatch(BaseModel):
    text: str | None = None
    done: bool | None = None
    assignee: str | None = None
    due: str | None = None


@router.post("/boards/{board_id}/items")
def add_item(board_id: str, body: ItemIn, request: Request):
    _try(boards.need, S(request), board_id)
    return _try(boards.add_item, S(request), board_id, body.text, body.assignee, body.due)


@router.patch("/boards/{board_id}/items/{item_id}")
def patch_item(board_id: str, item_id: int, body: ItemPatch, request: Request):
    _try(boards.update_item, S(request), board_id, item_id, body.model_dump(exclude_none=True))
    return boards.items(S(request), board_id)


@router.delete("/boards/{board_id}/items/{item_id}")
def delete_item(board_id: str, item_id: int, request: Request):
    boards.delete_item(S(request), board_id, item_id)
    return boards.items(S(request), board_id)


@router.post("/boards/{board_id}/suggestions/refresh")
async def refresh_suggestions(board_id: str, request: Request):
    try:
        return await T(request).suggest(board_id)
    except boards.BoardError as e:
        raise HTTPException(404, str(e)) from e


class SuggestionPatch(BaseModel):
    status: str


@router.patch("/boards/{board_id}/suggestions/{suggestion_id}")
def patch_suggestion(board_id: str, suggestion_id: int, body: SuggestionPatch, request: Request):
    _try(boards.set_suggestion, S(request), board_id, suggestion_id, body.status)
    return boards.suggestions(S(request), board_id)


# =============================================================================== meetings
class MeetingIn(BaseModel):
    title: str = ""
    day: str
    start: str = ""                    # HH:MM; empty = Donna finds the first time everyone is free
    minutes: int = 30
    people: list[int] | None = None    # board_people ids; None = the whole team on the board
    with_client: bool = False
    book: bool = False                 # book it now (you are the owner: no further approval)


class BookIn(BaseModel):
    day: str = ""
    start: str = ""


@router.get("/meetings")
def list_meetings(request: Request, start: str = "", end: str = "", board_id: str = ""):
    return boards.meetings(S(request), board_id=board_id or None, start_day=start or None, end_day=end or None,
                           statuses=("suggested", "booked", "done"))


@router.post("/boards/{board_id}/meetings")
async def create_meeting(board_id: str, body: MeetingIn, request: Request):
    store = S(request)
    _try(boards.need, store, board_id)
    if body.people is None:
        attendees = boards.default_attendees(store, board_id, body.with_client)
    else:
        chosen = [p for p in boards.people(store, board_id) if p["id"] in set(body.people)]
        attendees = [{"contact_id": "", "name": "You", "email": "", "kind": "owner"}] + [
            {"contact_id": p["contact_id"] or "", "name": p["name"], "email": p["email"], "kind": p["kind"]} for p in chosen]
    m = _try(boards.create_meeting, store, board_id, body.title, body.day, body.minutes, body.start, attendees)
    m = await T(request).place(m["id"])
    result = {"ok": True, "message": m["note"], "meeting": m}
    if body.book:
        result = await T(request).book(m["id"])
    return result


@router.post("/meetings/{meeting_id}/book")
async def book_meeting(meeting_id: int, body: BookIn, request: Request):
    return await T(request).book(meeting_id, body.day, body.start)


@router.post("/meetings/{meeting_id}/place")
async def place_meeting(meeting_id: int, request: Request):
    """Look again for a time that fits everyone (after more people answered)."""
    store = S(request)
    m = boards.meeting(store, meeting_id)
    if not m or m["status"] != "suggested":
        raise HTTPException(404, "No such meeting waiting for a time.")
    boards.update_meeting(store, meeting_id, start="")
    return await T(request).place(meeting_id)


@router.post("/meetings/{meeting_id}/cancel")
async def cancel_meeting(meeting_id: int, request: Request):
    return await T(request).cancel(meeting_id)
