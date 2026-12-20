"""HTTP routes for client boards and the team (`/api/v1/boards…`, `/api/v1/team…`, `/api/v1/meetings…`).
The rules live in boards.py and team_loop.py; this file only translates."""
from __future__ import annotations

import time
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import audit, auth, boards, contacts, groups, identity, member_web, roles, team_loop
from .channels.base import ChannelError

router = APIRouter(prefix="/api/v1")


def S(request: Request):
    return request.app.state.store


def T(request: Request) -> team_loop.TeamLoop:
    return request.app.state.team


def M(request: Request) -> auth.Member | None:
    """The signed-in teammate behind this request (None: the owner, who may do everything). Every route a teammate
    can reach (auth.MEMBER_ROUTES) asks member_web what they may see and do."""
    return getattr(request.state, "member", None)


async def _tell_owner(request: Request, title: str, body: str = "") -> None:
    try:
        await request.app.state.channels.notify_owner(title, body, chat=False)
    except Exception:  # noqa: BLE001 - a notice, never the reason an action fails
        pass


def _try(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (boards.BoardError, contacts.ContactError, roles.RoleError) as e:
        raise HTTPException(400, str(e)) from e


def _telegram(request: Request) -> dict:
    """The Telegram bot, as far as invite links need it: {"connected", "username"}."""
    row = request.app.state.channels.row("telegram") or {}
    return {"connected": bool(row.get("enabled")), "username": (row.get("config") or {}).get("username", "")}


def _link(request: Request, contact_id: str, kind: str) -> dict:
    """A fresh one-time link that binds whoever opens it in Telegram to this person. The earlier unused one stops working."""
    bot = _telegram(request)
    if not bot["connected"] or not bot["username"]:
        raise HTTPException(400, "Connect Donna's Telegram bot first (Connections → Telegram).")
    invite = _try(roles.new_invite, S(request), contact_id, kind)
    audit.record(S(request), "owner", "team.invite", contact_id, kind=kind)
    return {"link": f"https://t.me/{bot['username']}?start={invite['code']}", "expires_at": invite["expires_at"], "bot": bot["username"]}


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
    role: str = "member"               # the workspace role (donna/roles.py)


class MemberPatch(BaseModel):
    name: str | None = None
    email: str | None = None
    title: str | None = None
    job_hours: dict | None = None
    checkin: bool | None = None
    role: str | None = None
    switches: dict | None = None       # this person's own switches on top of the role; {} clears them


@router.get("/team")
def team(request: Request, day: str = ""):
    store = S(request)
    settings = store.settings()
    day = day or (boards.today(settings) + timedelta(days=1)).isoformat()
    try:
        out = T(request).overview(day)
    except ValueError as e:
        raise HTTPException(400, "day must be YYYY-MM-DD") from e
    if member := M(request):
        return member_web.team_view(store, member, out)
    member_ids = {m["contact_id"] for m in out["team"]}
    table = roles.table(settings)
    for m in out["team"]:   # what the role comes to for this person, and how they reach Donna
        mine = roles.rights(store, m["contact_id"]) or {}
        m.update(role_label=roles.role_label(m["role"]), limit=mine.get("limit", 0), used_today=roles.used_today(store, m["contact_id"]),
                 invite_expires=roles.pending_invite(store, m["contact_id"]), can=roles.words(store, m["contact_id"]),
                 web=auth.state(store, m["contact_id"]))
    mine_login = auth.owner(store)
    out["login"] = {"enabled": auth.enabled(store), "email": mine_login["email"] if mine_login else ""}
    name = identity.owner_name(store.settings(), store)
    out["owner_name"] = "" if name == "the owner" else name
    owner = contacts.owner(store)
    out["roles"] = [{"id": r, "label": label, "help": roles.ROLE_HELP[r]} for r, label in roles.ROLES.items()]
    out["rights"] = roles.RIGHTS
    out["role_rights"], out["role_defaults"], out["super_only"] = table, roles.DEFAULTS, roles.SUPER_ONLY
    out["telegram"] = {**_telegram(request), "owner_linked": bool(owner and any(
        i["channel_id"] == "telegram" for i in contacts.identities(store, owner["id"])))}
    out["workspace_name"], out["agent_line"] = settings.get("workspace_name", ""), identity.agent_line(settings, store)
    out["groups"] = [{**g, "added_by_name": (contacts.get(store, g["added_by"]) or {}).get("display_name", "")} for g in groups.list_all(store)]
    out["group_memory_days"] = int(settings.get("group_memory_days") or 0)
    out["board_options"] = [{"id": b["id"], "name": b["name"]} for b in boards.list_all(store, False)]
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
    """Create a team member: an existing contact, or a new one from a name. A WhatsApp number is optional: without
    one they join on Telegram with their one-time link (POST /team/members/{id}/invite)."""
    store = S(request)
    cid, made = body.contact_id, False
    if body.role not in roles.ROLES:
        raise HTTPException(400, f"Role must be one of: {', '.join(roles.ROLES)}.")
    if not cid and not body.name.strip():
        raise HTTPException(400, "Give the name.")
    if not cid and not body.phone.strip():   # Telegram only: nothing to reach them on until they open their link
        cid, made = _try(contacts.create, store, body.name, mode="auto", relationship="colleague")["id"], True
    if not cid:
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
    roles.set_member(store, cid, role=body.role)
    audit.record(store, "owner", "team.member.create", cid, role=body.role)
    return boards.member(store, cid)


@router.patch("/team/members/{contact_id}")
def patch_member(contact_id: str, body: MemberPatch, request: Request):
    store, patch = S(request), body.model_dump(exclude_none=True)
    m = _try(boards.update_member, store, contact_id, patch)
    if "role" in patch or "switches" in patch:
        _try(roles.set_member, store, contact_id, patch.get("role"), patch.get("switches"))
        audit.record(store, "owner", "team.member.role", contact_id, role=patch.get("role"), switches=patch.get("switches"))
        m = boards.member(store, contact_id)
    return m


@router.post("/team/members/{contact_id}/invite")
def invite_member(contact_id: str, request: Request):
    """A one-time Telegram link for this teammate (7 days, single use). Send it to them yourself; opening it and
    tapping Start binds their Telegram account to this person and shows them what their role allows."""
    return _link(request, contact_id, "member")


class WebInviteIn(BaseModel):
    email: str = ""


@router.post("/team/members/{contact_id}/web-invite")
def web_invite(contact_id: str, body: WebInviteIn, request: Request):
    """A one-time link where this teammate chooses a password for the web app (for someone who has one: a reset)."""
    store = S(request)
    if not auth.owner(store):
        raise HTTPException(400, "Create your own sign-in first (Team → Web app): until then the web app has no sign-in at all.")
    try:
        made = auth.invite(store, contact_id, body.email)
    except auth.AuthError as e:
        raise HTTPException(e.status, str(e)) from e
    audit.record(store, "owner", "auth.invite", contact_id)
    from .app import public_base   # the app imports this module
    return {"link": f"{public_base(request)}/?invite={made['code']}", "expires_at": made["expires_at"], "email": made["account"]["email"],
            "web": auth.state(store, contact_id)}


@router.delete("/team/members/{contact_id}/web-access")
def web_remove(contact_id: str, request: Request):
    """Take their sign-in away: they are signed out everywhere and what they connected is forgotten."""
    store = S(request)
    if acct := auth.for_contact(store, contact_id):
        auth.remove(store, acct["id"])
        audit.record(store, "owner", "auth.remove", contact_id)
    return {"ok": True}


@router.post("/team/owner-link")
def owner_link(request: Request):
    """Your own one-time link: opening it makes that Telegram account the super admin's."""
    store = S(request)
    owner = contacts.owner(store)
    if not owner:
        name = (store.settings().get("owner_name") or "").strip() or "Me"
        owner = contacts.set_owner(store, _try(contacts.create, store, name, mode="auto")["id"])
    return _link(request, owner["id"], "owner")


class RolesIn(BaseModel):
    roles: dict[str, dict]


@router.put("/team/roles")
def put_roles(body: RolesIn, request: Request):
    """What each workspace role may do (the super admin's table). Applies from the next message on."""
    table = _try(roles.set_table, S(request), body.roles)
    audit.record(S(request), "owner", "team.roles", "", changed=S(request).settings().get("role_rights"))
    return {"role_rights": table}


class WorkspaceIn(BaseModel):
    name: str


@router.put("/team/workspace")
def put_workspace(body: WorkspaceIn, request: Request):
    """The company or team Donna says she works for ("the AI agent at <name>")."""
    S(request).set_settings(workspace_name=body.name.strip()[:60])
    return {"workspace_name": S(request).settings()["workspace_name"], "agent_line": identity.agent_line(S(request).settings(), S(request))}


class GroupPatch(BaseModel):
    board_id: str | None = None      # "" = a team group, not one client's
    enabled: bool | None = None


@router.patch("/team/groups/{channel_id}/{chat_id}")
def patch_group(channel_id: str, chat_id: str, body: GroupPatch, request: Request):
    """Link a group Donna is in to a client board (then only that board is worked on there), or switch her off in it."""
    g = _try(groups.update, S(request), channel_id, chat_id, body.model_dump(exclude_none=True))
    audit.record(S(request), "owner", "group.update", chat_id, **body.model_dump(exclude_none=True))
    return g


@router.delete("/team/groups/{channel_id}/{chat_id}")
async def delete_group(channel_id: str, chat_id: str, request: Request):
    """Take Donna out of a group and forget what was said there."""
    if not groups.get(S(request), channel_id, chat_id):
        raise HTTPException(404, "Donna isn't in that group.")
    await request.app.state.channels.leave_group(channel_id, chat_id)
    return {"ok": True}


class GroupMemoryIn(BaseModel):
    days: int


@router.put("/team/group-memory")
def put_group_memory(body: GroupMemoryIn, request: Request):
    """How long a group's messages (text only) are kept for summaries. 0 keeps nothing and forgets what is kept."""
    days = max(0, min(int(body.days), 90))
    S(request).set_settings(group_memory_days=days)
    S(request).execute("DELETE FROM group_messages WHERE created_at<?", (time.time() - days * 86400,))
    audit.record(S(request), "owner", "group.memory", "", days=days)
    return {"group_memory_days": days}


@router.delete("/team/members/{contact_id}")
def delete_member(contact_id: str, request: Request):
    if acct := auth.for_contact(S(request), contact_id):   # off the team: no sign-in either
        auth.remove(S(request), acct["id"])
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
    if (member := M(request)) and body.contact_id != member.id:
        raise HTTPException(403, "You can only set your own free time.")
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
    member = M(request)
    home = {"boards": boards.list_all(store, archived and not member), "templates": boards.TEMPLATES, "covers": list(boards.ART_COVERS),
            "roles": boards.ROLES, "today": today, "me": {"owner": True},
            "today_meetings": boards.meetings(store, day=today, statuses=("booked", "suggested")),
            "waiting": boards.meetings(store, start_day=today, statuses=("suggested",))}
    return member_web.boards_home(store, member, home) if member else home


@router.post("/boards")
def create_board(body: BoardIn, request: Request):
    b = _try(boards.create, S(request), body.name, body.template, body.tagline, body.cover)
    audit.record(S(request), "owner", "board.create", b["id"], name=b["name"])
    return b


@router.get("/boards/{board_id}")
def get_board(board_id: str, request: Request):
    store = S(request)
    member = M(request)
    if member:
        member_web.board_for(store, member, board_id)
    out = _try(boards.full, store, board_id)
    out["today"] = boards.today(store.settings()).isoformat()
    if member:
        return member_web.board_page(store, member, out)
    out["me"] = {"owner": True}
    on_board = {p["contact_id"] for p in out["people"] if p["kind"] == "team"}
    out["team"] = [m for m in boards.members(store) if m["contact_id"] not in on_board]   # who can still be added
    out["hints"] = boards.rule_suggestions(store, out) if not out["suggestions"] else []
    return out


@router.patch("/boards/{board_id}")
def patch_board(board_id: str, body: BoardPatch, request: Request):
    store, patch = S(request), body.model_dump(exclude_none=True)
    if member := M(request):   # a teammate: the stage, and the board's own evening ask, each by its right. Nothing else.
        b = member_web.board_for(store, member, board_id)
        if not patch or set(patch) - {"stage", "ask_time"}:
            raise HTTPException(403, "Only the super admin can change this part of a board.")
        if "stage" in patch:
            member_web.need(store, member, b, "stage", "move the stage")
        if "ask_time" in patch:
            member_web.need(store, member, b, "daily_ask", "set the evening ask")
        _try(boards.update, store, board_id, patch, member.name)
        audit.record(store, f"contact:{member.id}", "board.update", board_id, where="web", **patch)
        return member_web.board_page(store, member, {**boards.full(store, board_id), "today": boards.today(store.settings()).isoformat()})
    return _try(boards.update, store, board_id, patch)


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
    if member := M(request):   # a teammate who manages the board: an existing team member, as a member
        b = member_web.board_for(store, member, board_id)
        member_web.need(store, member, b, "add_member", "add people")
        if not body.contact_id:
            raise HTTPException(403, "Only the super admin adds client people.")
        _try(boards.add_team_person, store, board_id, body.contact_id, "member", member.name)
        if body.invite:
            await T(request).invite(board_id, body.contact_id, by=member.name)
        audit.record(store, f"contact:{member.id}", "board.add_person", board_id, where="web", who=body.contact_id)
        await _tell_owner(request, f"{member.name} added someone to {b['name']}")
        return member_web.board_page(store, member, {**boards.full(store, board_id), "today": ""})["people"]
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
    if member := M(request):
        member_web.need(S(request), member, member_web.board_for(S(request), member, board_id), "ask", "ask the team when they are free")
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
    if member := M(request):
        b = member_web.board_for(store, member, board_id)
        member_web.need(store, member, b, "log", "post updates")
        entry = _try(boards.add_entry, store, board_id, body.text, body.kind if body.kind != "meeting" else "note", member.name, "web")
        audit.record(store, f"contact:{member.id}", "board.entry", board_id, where="web")
        return entry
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
    store = S(request)
    _try(boards.need, store, board_id)
    if member := M(request):
        b = member_web.board_for(store, member, board_id)
        member_web.need(store, member, b, "add_task", "add tasks")
        item = _try(boards.add_item, store, board_id, body.text, member_web.assignee(store, member, b, body.assignee), body.due)
        audit.record(store, f"contact:{member.id}", "board.task", board_id, where="web", did="add", task=item["id"])
        return item
    return _try(boards.add_item, store, board_id, body.text, body.assignee, body.due)


@router.patch("/boards/{board_id}/items/{item_id}")
def patch_item(board_id: str, item_id: int, body: ItemPatch, request: Request):
    store, patch = S(request), body.model_dump(exclude_none=True)
    if member := M(request):   # ticking off needs "update"; changing the words, the person or the day needs "assign"
        b = member_web.board_for(store, member, board_id)
        member_web.item_for(store, member, b, item_id)
        if "done" in patch:
            member_web.need(store, member, b, "task_done", "tick off tasks")
        if set(patch) - {"done"}:
            member_web.need(store, member, b, "add_task", "change tasks")
        if "assignee" in patch:
            patch["assignee"] = member_web.assignee(store, member, b, patch["assignee"])
        _try(boards.update_item, store, board_id, item_id, patch)
        audit.record(store, f"contact:{member.id}", "board.task", board_id, where="web", did="change", task=item_id)
        return roles.visible_tasks(store, member.id, b, boards.items(store, board_id))
    _try(boards.update_item, store, board_id, item_id, patch)
    return boards.items(store, board_id)


@router.delete("/boards/{board_id}/items/{item_id}")
def delete_item(board_id: str, item_id: int, request: Request):
    store = S(request)
    if member := M(request):
        b = member_web.board_for(store, member, board_id)
        member_web.item_for(store, member, b, item_id)
        member_web.need(store, member, b, "add_task", "remove tasks")
        boards.delete_item(store, board_id, item_id)
        audit.record(store, f"contact:{member.id}", "board.task", board_id, where="web", did="remove", task=item_id)
        return roles.visible_tasks(store, member.id, b, boards.items(store, board_id))
    boards.delete_item(store, board_id, item_id)
    return boards.items(store, board_id)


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
    rows = boards.meetings(S(request), board_id=board_id or None, start_day=start or None, end_day=end or None,
                           statuses=("suggested", "booked", "done"))
    if member := M(request):   # only their boards' meetings
        mine = {b["id"] for b in roles.boards_of(S(request), member.id)} if member.rights["status"] else set()
        return [member_web._meeting(m, member_web._owner(store)) for m in rows if m["board_id"] in mine]
    return rows


@router.post("/boards/{board_id}/meetings")
async def create_meeting(board_id: str, body: MeetingIn, request: Request):
    store = S(request)
    _try(boards.need, store, board_id)
    if member := M(request):   # like asking Donna on Telegram: an admin's is booked with the team, anyone else's waits for the owner
        b = member_web.board_for(store, member, board_id)
        member_web.need(store, member, b, "schedule", "ask for meetings")
        try:
            res = await T(request).request_meeting(member.contact, b, body.title.strip()[:120], body.day, body.minutes, body.start)
        except boards.BoardError as e:
            raise HTTPException(400, str(e)) from e
        audit.record(store, f"contact:{member.id}", "board.meeting", board_id, where="web", meeting=res["meeting"]["id"])
        owner = identity.owner_name(store.settings(), store)
        return {"ok": True, "meeting": member_web._meeting(res["meeting"], owner),
                "message": "Booked. Everyone on the board was sent the link." if res["booked"]
                else f"Requested for {res['when']}. It waits for {owner} to confirm; everyone gets the link then."}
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
