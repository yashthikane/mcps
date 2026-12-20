"""Client boards and the team (docs/Donna_Client_Board_Scope.md): the data and the rules.

A board is one page per client or project: cover and profile picture, stage, people with roles, a progress log,
open items, meetings and Donna's suggestions. Team members are contacts with an email and usual job hours.

Nothing here talks to WhatsApp or the model: `team_loop.py` runs the nightly check-in, the morning brief and the
WhatsApp answers on top of these functions, and times for meetings are always worked out in code (`find_slot`),
never by the model.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import DATA_DIR, contacts

DIR = DATA_DIR / "boards"   # uploaded cover and profile pictures
MAX_IMAGE = 6 * 1024 * 1024
IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
# Built-in covers and profile pictures are drawn by the web UI (components/boardArt.ts); the server only keeps the name.
ART_COVERS = ("aurora", "dusk", "grid", "topo", "waves", "city", "dunes", "paper", "stars", "blueprint", "bloom", "forest")
COVERS = ART_COVERS + ("ocean", "sand", "plum", "slate")   # the last four are the older plain gradients
ICON = re.compile(r"builtin:(mo|em|sh):[a-z0-9]{1,12}")    # a built-in profile picture: monogram, emblem or shape
OWNER = "owner"                                            # a task's assignee when it is the owner's own

TEMPLATES: dict[str, dict] = {
    "freelance": {"label": "Freelance client project",
                  "stages": ["Lead", "Discussion", "Quotation", "Agreement", "Build", "Delivery", "Support"],
                  "items": ["Understand the requirement", "Send the quotation", "Sign the agreement"]},
    "retainer": {"label": "Retainer or support", "stages": ["Onboarding", "Active", "Review", "Renewal"],
                 "items": ["Agree the monthly scope", "Set the review date"]},
    "discovery": {"label": "Product discovery", "stages": ["Brief", "Research", "Proposal", "Decision"],
                  "items": ["Collect the brief", "List open questions"]},
    "internal": {"label": "Internal project", "stages": ["Idea", "Plan", "Build", "Ship"], "items": ["Write the plan"]},
}
ROLES = {"admin": "Board admin", "lead": "Team lead", "poc": "Point of contact", "member": "Member"}
# What a team role may do with a board from WhatsApp (the owner may do everything, from the app).
CAN = {
    "status": set(ROLES), "recent": set(ROLES), "upcoming": set(ROLES), "log": set(ROLES), "members": set(ROLES),
    "task_done": set(ROLES), "add_task": {"admin", "lead"},
    "availability": {"admin", "lead"}, "schedule": {"admin", "lead", "poc"}, "add_member": {"admin"},
    "ask": {"admin"},        # ask the board's team now when they are free
    "daily_ask": {"admin"},  # set the time Donna asks them every evening
    "book": {"admin"},       # their meeting is booked straight away (setting board_admins_book); others wait for the owner
    "stage": {"admin"},      # move the board to another stage (through Donna, not in the poll menu)
}
# What a role can do, in words, for the welcome message.
CAN_WORDS = [("status", "see the status and progress"), ("log", "log updates"), ("task_done", "tick off tasks"), ("add_task", "add tasks"),
             ("stage", "move the stage"),
             ("availability", "see when the team is free"), ("ask", "ask them for their schedule"), ("schedule", "ask for a meeting"),
             ("add_member", "add team members")]
DAY_START, DAY_END = 8 * 60, 23 * 60   # the hours a meeting may be placed in, as minutes of the day


class BoardError(ValueError):
    pass


# ------------------------------------------------------------------------------ time helpers
def tz_of(settings: dict) -> ZoneInfo:
    try:
        return ZoneInfo(settings.get("timezone") or "UTC")
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


def today(settings: dict, now: datetime | None = None) -> date:
    return (now or datetime.now(tz_of(settings))).astimezone(tz_of(settings)).date()


def minutes_of(hhmm: str) -> int:
    h, m = str(hhmm).split(":")[:2]
    return int(h) * 60 + int(m)


def clock(minute: int) -> str:
    """450 → "7:30 am"; 1170 → "7:30 pm"."""
    h, m = divmod(int(minute) % 1440, 60)
    return f"{(h % 12) or 12}{f':{m:02d}' if m else ''} {'am' if h < 12 else 'pm'}"


def hhmm(minute: int) -> str:
    return f"{int(minute) // 60:02d}:{int(minute) % 60:02d}"


def day_label(day: str) -> str:
    """"2026-12-10" → "Thu 10 Dec"."""
    d = date.fromisoformat(day)
    return d.strftime("%a %d %b").replace(" 0", " ")


def span_text(slots: list[list[int]]) -> str:
    return ", ".join(f"{clock(a)} – {clock(b)}" for a, b in slots) if slots else "not free"


def merge(slots: list[list[int]]) -> list[list[int]]:
    out: list[list[int]] = []
    for a, b in sorted([int(a), int(b)] for a, b in slots if int(b) > int(a)):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def subtract(slots: list[list[int]], busy: list[list[int]]) -> list[list[int]]:
    out = merge(slots)
    for ba, bb in merge(busy):
        nxt = []
        for a, b in out:
            if bb <= a or ba >= b:
                nxt.append([a, b])
                continue
            if a < ba:
                nxt.append([a, ba])
            if bb < b:
                nxt.append([bb, b])
        out = nxt
    return out


def intersect(x: list[list[int]], y: list[list[int]]) -> list[list[int]]:
    out = []
    for a, b in merge(x):
        for c, d in merge(y):
            lo, hi = max(a, c), min(b, d)
            if hi > lo:
                out.append([lo, hi])
    return merge(out)


# ------------------------------------------------------------------------------ what people type about their day
BANDS = [  # the night check-in's poll options
    {"id": "morning", "label": "🌅 Morning (9 am – 12 pm)", "slot": [540, 720]},
    {"id": "afternoon", "label": "☀️ Afternoon (12 – 5 pm)", "slot": [720, 1020]},
    {"id": "evening", "label": "🌆 Evening (5 – 9 pm)", "slot": [1020, 1260]},
    {"id": "late", "label": "🌙 Late (9 – 11 pm)", "slot": [1260, 1380]},
    {"id": "none", "label": "🚫 Not free tomorrow", "slot": None},
]
_NOT_FREE = re.compile(r"^\W*(not (free|available)|no time|busy( all day| whole day| tomorrow)?|can'?t( tomorrow)?|nahi|nahin|"
                       r"none|no|na|not tomorrow|on leave|leave|off|out of (town|station))\b[\s\w]*[.!]*$", re.I)
_ALL_DAY = re.compile(r"\b(all day|whole day|any ?time|free (all|whole|the whole) day|full day|free tomorrow|puri din|din bhar)\b", re.I)
_WORD_BANDS = {"morning": [540, 720], "subah": [540, 720], "sakali": [540, 720], "afternoon": [720, 1020], "dopahar": [720, 1020],
               "dupari": [720, 1020], "evening": [1020, 1260], "shaam": [1020, 1260], "sham": [1020, 1260],
               "sandhyakali": [1020, 1260], "night": [1260, 1380], "raat": [1260, 1380], "ratri": [1260, 1380]}
_T = r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?"
_RANGE = re.compile(_T + r"\s*(?:-|–|—|to|till|until|se|te)\s*" + _T, re.I)
_AFTER = re.compile(r"\b(?:after|post|from|busy (?:till|until|til)|free (?:after|from))\s*" + _T
                    + r"|" + _T + r"\s*(?:ke baad|nantar|onwards|onward|\+)", re.I)
_BEFORE = re.compile(r"\b(?:before|free (?:till|until|til)|till|until|upto|up to)\s*" + _T, re.I)


def _minute(h: str, m: str | None, ap: str | None, hint: str = "") -> int | None:
    hour, minute = int(h), int(m or 0)
    if hour > 23 or minute > 59:
        return None
    ap = (ap or hint or "").lower().replace(".", "")
    if ap == "pm" and hour < 12:
        hour += 12
    elif ap == "am" and hour == 12:
        hour = 0
    elif not ap and 1 <= hour <= 7:
        hour += 12  # "after 7", "3-5": people mean the afternoon and evening
    return hour * 60 + minute


def parse_times(text: str) -> list[list[int]] | None:
    """When someone says they are free → [[startMinute, endMinute], …]; [] = not free; None = not an answer."""
    t = (text or "").strip()
    if not t or len(t) > 200:
        return None
    if _NOT_FREE.match(t) and not re.search(r"\d", t):  # "busy till 6" is an answer with a time in it
        return []
    slots: list[list[int]] = []
    rest = t
    for m in _RANGE.finditer(t):
        end_ap = m.group(6)
        a = _minute(m.group(1), m.group(2), m.group(3), hint=end_ap or "")
        b = _minute(m.group(4), m.group(5), end_ap)
        if a is None or b is None:
            continue
        if not m.group(3) and end_ap and a >= b and a >= 720:
            a -= 720  # "11-1 pm": the start was before noon
        if b <= a and b + 720 <= 1440:
            b += 720  # "10-1": the end is after noon
        if b > a:
            slots.append([a, b])
            rest = rest.replace(m.group(0), " ")
    for m in _AFTER.finditer(rest):
        g = m.groups()
        a = _minute(*g[0:3]) if g[0] else _minute(*g[3:6])
        if a is not None and a < DAY_END:
            slots.append([a, DAY_END])
            rest = rest.replace(m.group(0), " ")
    for m in _BEFORE.finditer(rest):
        b = _minute(m.group(1), m.group(2), m.group(3))
        if b is not None and b > DAY_START:
            slots.append([DAY_START, b])
    low = t.lower()
    for word, slot in _WORD_BANDS.items():
        if re.search(rf"\b{word}\b", low):
            slots.append(list(slot))
    if not slots and _ALL_DAY.search(t):
        slots.append([540, 1320])
    return merge(slots) if slots else None


def bands_from_votes(selected: list[str]) -> list[list[int]] | None:
    """The check-in poll's ticked options → free time. None when none of the labels is ours."""
    picked = [b for b in BANDS if b["label"] in selected]
    if not picked:
        return None
    return merge([b["slot"] for b in picked if b["slot"]])


def parse_day(text: str, settings: dict, now: datetime | None = None) -> str | None:
    """"today", "tomorrow", "friday", "12 dec", "2026-12-12" → YYYY-MM-DD (never a day that has passed)."""
    base = today(settings, now)
    low = (text or "").lower()
    if m := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", low):
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return d.isoformat() if d >= base else None
        except ValueError:
            return None
    if re.search(r"\b(day after tomorrow|parso|parva)\b", low):
        return (base + timedelta(days=2)).isoformat()
    if re.search(r"\b(tomorrow|tmrw|tmr|kal|udya)\b", low):
        return (base + timedelta(days=1)).isoformat()
    if re.search(r"\b(today|tonight|aaj|aj)\b", low):
        return base.isoformat()
    days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    if m := re.search(r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\b", low):
        ahead = (days.index(m.group(1)) - base.weekday()) % 7 or 7
        return (base + timedelta(days=ahead)).isoformat()
    months = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    if m := re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", low):
        for year in (base.year, base.year + 1):
            try:
                d = date(year, months.index(m.group(2)) + 1, int(m.group(1)))
            except ValueError:
                return None
            if d >= base:
                return d.isoformat()
    return None


# ------------------------------------------------------------------------------ team members
def _member(row: dict | None, store) -> dict | None:
    if not row:
        return None
    c = contacts.get(store, row["contact_id"]) or {}
    idents = c.get("identities") or []
    phone = next((i["phone"] for i in idents if i.get("phone")), "")
    return {"contact_id": row["contact_id"], "name": c.get("display_name", ""), "address_as": c.get("address_as") or "",
            "email": row["email"], "title": row["title"], "job_hours": json.loads(row["job_hours"] or "{}"),
            "checkin": bool(row["checkin"]), "phone": phone, "mode": c.get("mode", "disabled"), "paused": bool(c.get("paused")),
            "role": row.get("role") or "member", "switches": json.loads(row.get("rights") or "{}"),   # donna/roles.py
            "channels": sorted({i["channel_id"] for i in idents}),
            "reachable": bool(idents) and c.get("mode") != "disabled" and not c.get("paused"),
            "boards": [r["board_id"] for r in store.rows("SELECT board_id FROM board_people WHERE contact_id=?", (row["contact_id"],))]}


def members(store) -> list[dict]:
    rows = store.rows("SELECT t.* FROM team_members t JOIN contacts c ON c.id=t.contact_id ORDER BY c.display_name COLLATE NOCASE")
    return [_member(r, store) for r in rows]


def member(store, contact_id: str) -> dict | None:
    return _member(store.row("SELECT * FROM team_members WHERE contact_id=?", (contact_id,)), store)


def _email(value: str) -> str:
    v = (value or "").strip()
    if v and not re.fullmatch(r"[^@\s,]+@[^@\s,]+\.[^@\s,]+", v):
        raise BoardError("That email address doesn't look right.")
    return v[:200]


def _job_hours(value: dict | None) -> dict:
    if not value:
        return {}
    try:
        start, end = hhmm(minutes_of(value.get("start", "10:00"))), hhmm(minutes_of(value.get("end", "19:00")))
        days = sorted({int(d) for d in value.get("days", [0, 1, 2, 3, 4]) if 0 <= int(d) <= 6})
    except (TypeError, ValueError) as e:
        raise BoardError("Job hours need a start and end like 10:00 and 19:00.") from e
    if minutes_of(end) <= minutes_of(start):
        raise BoardError("Job hours must end after they start.")
    return {"days": days, "start": start, "end": end}


def create_member(store, contact_id: str, email: str = "", title: str = "", job_hours: dict | None = None,
                  checkin: bool = True) -> dict:
    """Make a contact a team member. They may then be messaged first (the night check-in), so this also switches on
    "Message them first" and, for a disabled contact, Auto reply: creating a team member is the owner's OK."""
    c = contacts.get(store, contact_id)
    if not c:
        raise BoardError("Contact not found.")
    if c["is_owner"]:
        raise BoardError("You are on every board already; team members are the other people.")
    store.execute("INSERT INTO team_members (contact_id, email, title, job_hours, checkin, created_at) VALUES (?,?,?,?,?,?) "
                  "ON CONFLICT(contact_id) DO UPDATE SET email=excluded.email, title=excluded.title, job_hours=excluded.job_hours, "
                  "checkin=excluded.checkin",
                  (contact_id, _email(email), title.strip()[:80], json.dumps(_job_hours(job_hours)), 1 if checkin else 0, time.time()))
    patch = {}
    if c["mode"] == "disabled":
        patch["mode"] = "auto"
    if not c.get("relationship"):
        patch["relationship"] = "colleague"
    if patch:
        contacts.update(store, contact_id, patch)
    caps = contacts.policies(store, contact_id).get("", {})
    if caps.get("initiate") != "on":
        contacts.set_policy(store, contact_id, "", {**caps, "initiate": "on"})
    return member(store, contact_id)


def update_member(store, contact_id: str, patch: dict) -> dict:
    cur = store.row("SELECT * FROM team_members WHERE contact_id=?", (contact_id,))
    if not cur:
        raise BoardError("That person isn't a team member.")
    sets, vals = [], []
    if "email" in patch and patch["email"] is not None:
        sets.append("email=?"); vals.append(_email(patch["email"]))
    if "title" in patch and patch["title"] is not None:
        sets.append("title=?"); vals.append(str(patch["title"]).strip()[:80])
    if "job_hours" in patch and patch["job_hours"] is not None:
        sets.append("job_hours=?"); vals.append(json.dumps(_job_hours(patch["job_hours"])))
    if "checkin" in patch and patch["checkin"] is not None:
        sets.append("checkin=?"); vals.append(1 if patch["checkin"] else 0)
    if sets:
        store.execute(f"UPDATE team_members SET {', '.join(sets)} WHERE contact_id=?", [*vals, contact_id])
    if patch.get("name"):
        contacts.update(store, contact_id, {"display_name": patch["name"]})
    return member(store, contact_id)


def remove_member(store, contact_id: str) -> None:
    """They stop being a team member and leave every board; the contact itself stays."""
    store.execute("UPDATE board_items SET assignee='' WHERE assignee=?", (contact_id,))
    store.execute("DELETE FROM board_people WHERE contact_id=?", (contact_id,))
    store.execute("DELETE FROM team_members WHERE contact_id=?", (contact_id,))
    store.execute("DELETE FROM team_prompts WHERE contact_id=?", (contact_id,))


# ------------------------------------------------------------------------------ boards
def _board(row: dict | None) -> dict | None:
    if not row:
        return None
    b = dict(row)
    b["stages"] = json.loads(b.get("stages") or "[]")
    b["props"] = json.loads(b.get("props") or "{}")
    b["archived"] = bool(b["archived"])
    return b


def get(store, board_id: str) -> dict | None:
    return _board(store.row("SELECT * FROM boards WHERE id=?", (board_id,)))


def need(store, board_id: str) -> dict:
    b = get(store, board_id)
    if not b:
        raise BoardError("Board not found.")
    return b


def list_all(store, archived: bool = False) -> list[dict]:
    out = []
    for r in store.rows("SELECT * FROM boards WHERE archived=? ORDER BY updated_at DESC", (1 if archived else 0,)):
        b = _board(r)
        b["people"] = store.row("SELECT COUNT(*) AS n FROM board_people WHERE board_id=?", (b["id"],))["n"]
        b["open_items"] = store.row("SELECT COUNT(*) AS n FROM board_items WHERE board_id=? AND done=0", (b["id"],))["n"]
        nxt = store.row("SELECT * FROM board_meetings WHERE board_id=? AND status IN ('suggested','booked') AND day>=? "
                        "ORDER BY day, start LIMIT 1", (b["id"], today(store.settings()).isoformat()))
        b["next_meeting"] = _meeting(nxt, store) if nxt else None
        last = store.row("SELECT text, at FROM board_entries WHERE board_id=? ORDER BY at DESC LIMIT 1", (b["id"],))
        b["last_entry"] = last
        out.append(b)
    return out


def find(store, name: str) -> dict:
    """A board by id or name (exact, then a unique partial match)."""
    n = (name or "").strip().lower()
    rows = [_board(r) for r in store.rows("SELECT * FROM boards WHERE archived=0")]
    exact = [b for b in rows if b["id"] == n or b["name"].lower() == n]
    part = exact or [b for b in rows if n and n in b["name"].lower()]
    if len(part) == 1:
        return part[0]
    if not part:
        raise BoardError(f"No board matches \"{name}\". Boards: {', '.join(b['name'] for b in rows) or 'none yet'}.")
    raise BoardError(f"Several boards match \"{name}\": {', '.join(b['name'] for b in part)}.")


def create(store, name: str, template: str = "freelance", tagline: str = "", cover: str = "", props: dict | None = None) -> dict:
    name = (name or "").strip()[:120]
    if not name:
        raise BoardError("Give the board a name.")
    tpl = TEMPLATES.get(template)
    if not tpl:
        raise BoardError(f"Unknown template. Choose one of: {', '.join(TEMPLATES)}.")
    bid, now = uuid.uuid4().hex[:10], time.time()
    cover = cover if cover.startswith("builtin:") and cover[8:] in COVERS else f"builtin:{ART_COVERS[len(list_all(store)) % len(ART_COVERS)]}"
    store.execute("INSERT INTO boards (id, name, tagline, template, stages, stage, stage_since, cover, props, created_at, updated_at) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?)", (bid, name, tagline.strip()[:200], template, json.dumps(tpl["stages"]),
                                                    tpl["stages"][0], now, cover, json.dumps(_props(props or {})), now, now))
    for item in tpl["items"]:
        store.execute("INSERT INTO board_items (board_id, text, created_at) VALUES (?,?,?)", (bid, item, now))
    add_entry(store, bid, f"Board created from the \"{tpl['label']}\" template.", kind="note", author="Donna", source="donna")
    return get(store, bid)


# The client brief: three free texts on the board. Short facts (industry, location, website, since) are in props.
BRIEF = {"about": "About the client", "offer": "What we are offering", "context": "Context to remember"}


def add_to_brief(store, board_id: str, section: str, text: str) -> dict:
    """Add a line to one part of the client brief (from chat), keeping what is already there."""
    b = need(store, board_id)
    if section not in BRIEF:
        raise BoardError(f"section must be one of: {', '.join(BRIEF)}.")
    text = " ".join(str(text).split())
    if not text:
        raise BoardError("Say what to note down.")
    return update(store, board_id, {section: "\n".join(x for x in (b[section], text) if x)})


def _props(props: dict) -> dict:
    return {str(k)[:40]: str(v)[:200] for k, v in props.items() if str(v).strip()}


def update(store, board_id: str, patch: dict, author: str = "") -> dict:
    b = need(store, board_id)
    sets, vals = [], []
    for key, limit in (("name", 120), ("tagline", 200), ("summary", 4000), *((k, 4000) for k in BRIEF)):
        if patch.get(key) is not None:
            value = str(patch[key]).strip()[:limit]
            if key == "name" and not value:
                raise BoardError("Give the board a name.")
            sets.append(f"{key}=?"); vals.append(value)
    if patch.get("props") is not None:
        sets.append("props=?"); vals.append(json.dumps(_props(patch["props"])))
    if patch.get("archived") is not None:
        sets.append("archived=?"); vals.append(1 if patch["archived"] else 0)
    if patch.get("ask_time") is not None:   # the board's own nightly "when are you free tomorrow?" ('' = off)
        at = str(patch["ask_time"]).strip()
        if at and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
            raise BoardError("Give the time as HH:MM, for example 22:00.")
        sets += ["ask_time=?", "ask_by=?"]; vals += [at, (author or "You") if at else ""]
    if patch.get("cover") is not None and (patch["cover"] == "" or (patch["cover"].startswith("builtin:") and patch["cover"][8:] in COVERS)):
        _drop_image(b["cover"])
        sets.append("cover=?"); vals.append(patch["cover"])
    if patch.get("icon") is not None and (patch["icon"] == "" or ICON.fullmatch(patch["icon"])):
        _drop_image(b["icon"])
        sets.append("icon=?"); vals.append(patch["icon"])
    if patch.get("stage") is not None and patch["stage"] != b["stage"]:
        if patch["stage"] not in b["stages"]:
            raise BoardError(f"Stage must be one of: {', '.join(b['stages'])}.")
        sets += ["stage=?", "stage_since=?"]; vals += [patch["stage"], time.time()]
        add_entry(store, board_id, f"Stage: {b['stage']} → {patch['stage']}", kind="stage", author=author or "You")
    if sets:
        store.execute(f"UPDATE boards SET {', '.join(sets)}, updated_at=? WHERE id=?", [*vals, time.time(), board_id])
    return get(store, board_id)


def delete(store, board_id: str) -> None:
    b = need(store, board_id)
    _drop_image(b["cover"]); _drop_image(b["icon"])
    store.execute("DELETE FROM boards WHERE id=?", (board_id,))


# ------------------------------------------------------------------------------ pictures (cover, profile)
def image_path(name: str) -> Path | None:
    if not re.fullmatch(r"b_[0-9a-f]{16}\.(jpg|png|webp)", name or ""):
        return None
    p = DIR / name
    return p if p.is_file() else None


def _drop_image(name: str) -> None:
    p = image_path(name)
    if p:
        p.unlink(missing_ok=True)


def _sniff(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def set_image(store, board_id: str, slot: str, data: bytes) -> dict:
    """Save an uploaded cover or profile picture (JPEG, PNG or WebP, by its bytes, not its name)."""
    b = need(store, board_id)
    if slot not in ("cover", "icon"):
        raise BoardError("Upload a cover or an icon.")
    if not data or len(data) > MAX_IMAGE:
        raise BoardError("The picture must be under 6 MB.")
    ext = _sniff(data)
    if not ext:
        raise BoardError("Upload a JPEG, PNG or WebP picture.")
    DIR.mkdir(parents=True, exist_ok=True)
    name = f"b_{uuid.uuid4().hex[:16]}.{ext}"
    (DIR / name).write_bytes(data)
    _drop_image(b[slot])
    store.execute(f"UPDATE boards SET {slot}=?, updated_at=? WHERE id=?", (name, time.time(), board_id))
    return get(store, board_id)


# ------------------------------------------------------------------------------ people
def people(store, board_id: str) -> list[dict]:
    out = []
    for r in store.rows("SELECT * FROM board_people WHERE board_id=? ORDER BY kind DESC, id", (board_id,)):
        p = dict(r)
        if p["kind"] == "team":
            m = member(store, p["contact_id"]) or {}
            p.update(name=m.get("name", p["name"]), email=m.get("email", ""), phone=m.get("phone", ""), title=m.get("title", ""),
                     reachable=m.get("reachable", False), role_label=ROLES.get(p["role"], p["role"]))
        else:
            p["role_label"] = p["role"] or "Client"
        out.append(p)
    return out


def role_of(store, board_id: str, contact_id: str) -> str | None:
    r = store.row("SELECT role FROM board_people WHERE board_id=? AND contact_id=?", (board_id, contact_id))
    return r["role"] if r else None


def admins(store, board_id: str) -> list[str]:
    """Contact ids of the board's admins."""
    return [r["contact_id"] for r in store.rows("SELECT contact_id FROM board_people WHERE board_id=? AND kind='team' AND role='admin'", (board_id,))]


def can_words(role: str) -> str:
    """"see the status and progress, log updates and tick off tasks", for a role."""
    words = [w for key, w in CAN_WORDS if role in CAN[key]]
    return ", ".join(words[:-1]) + (" and " if len(words) > 1 else "") + words[-1]


def mark_invited(store, board_id: str, contact_id: str) -> None:
    store.execute("UPDATE board_people SET invited_at=? WHERE board_id=? AND contact_id=?", (time.time(), board_id, contact_id))


def boards_of(store, contact_id: str) -> list[dict]:
    """The boards a team member is on (what they may see from WhatsApp)."""
    rows = store.rows("SELECT b.*, p.role AS my_role FROM boards b JOIN board_people p ON p.board_id=b.id "
                      "WHERE p.contact_id=? AND b.archived=0 ORDER BY b.name COLLATE NOCASE", (contact_id,))
    return [{**_board(r), "my_role": r["my_role"]} for r in rows]


def add_team_person(store, board_id: str, contact_id: str, role: str = "member", by: str = "You") -> dict:
    """Add an existing team member to a board (creating a team member happens on the Team page)."""
    need(store, board_id)
    m = member(store, contact_id)
    if not m:
        raise BoardError("Create them as a team member first (Team → Create a team member).")
    if role not in ROLES:
        raise BoardError(f"Role must be one of: {', '.join(ROLES)}.")
    if role_of(store, board_id, contact_id):
        raise BoardError(f"{m['name']} is already on this board.")
    store.execute("INSERT INTO board_people (board_id, kind, contact_id, role, created_at) VALUES (?,?,?,?,?)",
                  (board_id, "team", contact_id, role, time.time()))
    add_entry(store, board_id, f"{m['name']} joined as {ROLES[role].lower()}.", kind="note", author=by, source="donna")
    return m


def add_client_person(store, board_id: str, name: str, email: str = "", phone: str = "", role: str = "Client") -> dict:
    need(store, board_id)
    name = (name or "").strip()[:120]
    if not name:
        raise BoardError("Give the person a name.")
    cur = store.execute("INSERT INTO board_people (board_id, kind, name, email, phone, role, created_at) VALUES (?,?,?,?,?,?,?)",
                        (board_id, "client", name, _email(email), re.sub(r"[^\d+]", "", phone)[:20], (role or "Client").strip()[:60], time.time()))
    return store.row("SELECT * FROM board_people WHERE id=?", (cur.lastrowid,))


def update_person(store, board_id: str, person_id: int, patch: dict) -> None:
    p = store.row("SELECT * FROM board_people WHERE id=? AND board_id=?", (person_id, board_id))
    if not p:
        raise BoardError("That person isn't on this board.")
    if p["kind"] == "team":
        if patch.get("role") not in ROLES:
            raise BoardError(f"Role must be one of: {', '.join(ROLES)}.")
        store.execute("UPDATE board_people SET role=? WHERE id=?", (patch["role"], person_id))
        return
    store.execute("UPDATE board_people SET name=?, email=?, phone=?, role=? WHERE id=?",
                  ((patch.get("name") or p["name"]).strip()[:120], _email(patch.get("email", p["email"])),
                   re.sub(r"[^\d+]", "", patch.get("phone", p["phone"]))[:20], (patch.get("role") or p["role"]).strip()[:60], person_id))


def remove_person(store, board_id: str, person_id: int) -> None:
    p = store.row("SELECT contact_id FROM board_people WHERE id=? AND board_id=?", (person_id, board_id))
    if p and p["contact_id"]:   # their tasks stay on the board, with nobody on them
        store.execute("UPDATE board_items SET assignee='' WHERE board_id=? AND assignee=?", (board_id, p["contact_id"]))
    store.execute("DELETE FROM board_people WHERE id=? AND board_id=?", (person_id, board_id))


# ------------------------------------------------------------------------------ progress log, open items
def add_entry(store, board_id: str, text: str, kind: str = "update", author: str = "You", source: str = "web",
              meeting_id: int | None = None) -> dict:
    text = (text or "").strip()[:4000]
    if not text:
        raise BoardError("Write the update first.")
    now = time.time()
    cur = store.execute("INSERT INTO board_entries (board_id, kind, text, author, source, meeting_id, at) VALUES (?,?,?,?,?,?,?)",
                        (board_id, kind, text, author[:80], source, meeting_id, now))
    store.execute("UPDATE boards SET updated_at=? WHERE id=?", (now, board_id))
    return store.row("SELECT * FROM board_entries WHERE id=?", (cur.lastrowid,))


def entries(store, board_id: str, limit: int = 100) -> list[dict]:
    return store.rows("SELECT * FROM board_entries WHERE board_id=? ORDER BY at DESC, id DESC LIMIT ?", (board_id, limit))


def delete_entry(store, board_id: str, entry_id: int) -> None:
    store.execute("DELETE FROM board_entries WHERE id=? AND board_id=?", (entry_id, board_id))


def items(store, board_id: str) -> list[dict]:
    """The board's tasks: open ones first, by the day they are due (no date last)."""
    names = {p["contact_id"]: p["name"] for p in people(store, board_id) if p["kind"] == "team"}
    rows = store.rows("SELECT * FROM board_items WHERE board_id=? ORDER BY done, due='', due, id", (board_id,))
    for r in rows:
        r["assignee_name"] = "You" if r["assignee"] == OWNER else names.get(r["assignee"], "")
    return rows


def _assignee(store, board_id: str, value: str | None) -> str:
    """Who a task is for: '' (nobody), the owner, or a team member who is on this board."""
    v = (value or "").strip()
    if v in ("", OWNER):
        return v
    if not role_of(store, board_id, v):
        raise BoardError("A task can only go to you or to someone from your team who is on this board.")
    return v


def _due(value: str | None) -> str:
    v = (value or "").strip()
    if not v:
        return ""
    try:
        return date.fromisoformat(v).isoformat()
    except ValueError as e:
        raise BoardError("Give the due date as YYYY-MM-DD.") from e


def add_item(store, board_id: str, text: str, assignee: str = "", due: str = "") -> dict:
    text = (text or "").strip()[:300]
    if not text:
        raise BoardError("Write the item first.")
    cur = store.execute("INSERT INTO board_items (board_id, text, assignee, due, created_at) VALUES (?,?,?,?,?)",
                        (board_id, text, _assignee(store, board_id, assignee), _due(due), time.time()))
    return store.row("SELECT * FROM board_items WHERE id=?", (cur.lastrowid,))


def set_item(store, board_id: str, item_id: int, done: bool) -> None:
    store.execute("UPDATE board_items SET done=?, done_at=? WHERE id=? AND board_id=?",
                  (1 if done else 0, time.time() if done else None, item_id, board_id))


def update_item(store, board_id: str, item_id: int, patch: dict) -> None:
    """Change a task: done, its words, who it is for (assignee) or the day it is due."""
    if not store.row("SELECT id FROM board_items WHERE id=? AND board_id=?", (item_id, board_id)):
        raise BoardError("That task isn't on this board.")
    if patch.get("done") is not None:
        set_item(store, board_id, item_id, bool(patch["done"]))
    sets, vals = [], []
    if patch.get("text") is not None:
        text = str(patch["text"]).strip()[:300]
        if not text:
            raise BoardError("Write the item first.")
        sets.append("text=?"); vals.append(text)
    if patch.get("assignee") is not None:
        sets.append("assignee=?"); vals.append(_assignee(store, board_id, patch["assignee"]))
    if patch.get("due") is not None:
        sets.append("due=?"); vals.append(_due(patch["due"]))
    if sets:
        store.execute(f"UPDATE board_items SET {', '.join(sets)} WHERE id=? AND board_id=?", [*vals, item_id, board_id])


def delete_item(store, board_id: str, item_id: int) -> None:
    store.execute("DELETE FROM board_items WHERE id=? AND board_id=?", (item_id, board_id))


# ------------------------------------------------------------------------------ availability
def availability(store, contact_id: str, day: str) -> dict | None:
    r = store.row("SELECT * FROM team_availability WHERE contact_id=? AND day=?", (contact_id, day))
    if r:
        r["slots"] = json.loads(r["slots"] or "[]")
    return r


def mark_asked(store, contact_id: str, day: str, nudge: bool = False) -> None:
    now = time.time()
    store.execute("INSERT INTO team_availability (contact_id, day, asked_at) VALUES (?,?,?) ON CONFLICT(contact_id, day) DO UPDATE SET "
                  + ("nudged_at=?" if nudge else "asked_at=COALESCE(asked_at, ?)"), (contact_id, day, now, now))


def set_availability(store, contact_id: str, day: str, slots: list[list[int]], raw: str = "") -> dict:
    now = time.time()
    store.execute("INSERT INTO team_availability (contact_id, day, slots, raw, answered_at) VALUES (?,?,?,?,?) "
                  "ON CONFLICT(contact_id, day) DO UPDATE SET slots=excluded.slots, raw=excluded.raw, answered_at=excluded.answered_at",
                  (contact_id, day, json.dumps(merge(slots)), raw[:300], now))
    return availability(store, contact_id, day)


def usual_free(m: dict, day: str) -> list[list[int]]:
    """A member's free time on a day from their usual job hours alone (used, marked as a guess, when they haven't answered)."""
    whole = [[DAY_START, DAY_END]]
    hours = m.get("job_hours") or {}
    if not hours or date.fromisoformat(day).weekday() not in hours.get("days", []):
        return whole
    return subtract(whole, [[minutes_of(hours["start"]), minutes_of(hours["end"])]])


def team_day(store, day: str) -> list[dict]:
    """Everyone's availability for a day, as the Team page draws it."""
    out = []
    for m in members(store):
        a = availability(store, m["contact_id"], day)
        answered = bool(a and a["answered_at"])
        out.append({**m, "day": day, "answered": answered, "asked": bool(a and a["asked_at"]),
                    "slots": a["slots"] if answered else [], "guess": [] if answered else usual_free(m, day),
                    "raw": a["raw"] if a else "", "text": span_text(a["slots"]) if answered else "not answered"})
    return out


# ------------------------------------------------------------------------------ meetings
def _meeting(row: dict | None, store) -> dict | None:
    if not row:
        return None
    m = dict(row)
    m["attendees"] = json.loads(m.get("attendees") or "[]")
    m["rsvps"] = {r["contact_id"]: {"answer": r["answer"], "reason": r["reason"]}
                  for r in store.rows("SELECT * FROM meeting_rsvps WHERE meeting_id=?", (m["id"],))}
    b = store.row("SELECT name FROM boards WHERE id=?", (m["board_id"],)) if m.get("board_id") else None
    m["board_name"] = b["name"] if b else ""
    m["when"] = f"{day_label(m['day'])}, {clock(minutes_of(m['start']))}" if m["start"] else f"{day_label(m['day'])}, time not set"
    return m


def meeting(store, meeting_id: int) -> dict | None:
    return _meeting(store.row("SELECT * FROM board_meetings WHERE id=?", (meeting_id,)), store)


def meetings(store, board_id: str | None = None, day: str | None = None, start_day: str | None = None,
             end_day: str | None = None, statuses: tuple[str, ...] = ()) -> list[dict]:
    sql, params = "SELECT * FROM board_meetings WHERE 1=1", []
    if board_id:
        sql += " AND board_id=?"; params.append(board_id)
    if day:
        sql += " AND day=?"; params.append(day)
    if start_day:
        sql += " AND day>=?"; params.append(start_day)
    if end_day:
        sql += " AND day<=?"; params.append(end_day)
    if statuses:
        sql += f" AND status IN ({','.join('?' * len(statuses))})"; params += list(statuses)
    return [_meeting(r, store) for r in store.rows(sql + " ORDER BY day, start, id", params)]


def default_attendees(store, board_id: str, with_client: bool = False) -> list[dict]:
    """The owner, the board's team and (when asked) its client people."""
    out = [{"contact_id": "", "name": "You", "email": "", "kind": "owner"}]
    for p in people(store, board_id):
        if p["kind"] == "team":
            out.append({"contact_id": p["contact_id"], "name": p["name"], "email": p["email"], "kind": "team"})
        elif with_client:
            out.append({"contact_id": "", "name": p["name"], "email": p["email"], "kind": "client"})
    return out


def create_meeting(store, board_id: str, title: str, day: str, minutes: int = 30, start: str = "", attendees: list[dict] | None = None,
                   requested_by: str = "You", note: str = "") -> dict:
    b = need(store, board_id)
    title = (title or "").strip()[:160] or f"{b['name']} sync"
    try:
        date.fromisoformat(day)
        if start:
            start = hhmm(minutes_of(start))
    except (TypeError, ValueError) as e:
        raise BoardError("Give the day as YYYY-MM-DD and the time as HH:MM.") from e
    minutes = int(minutes or 30)
    if not 10 <= minutes <= 240:
        raise BoardError("A meeting lasts between 10 minutes and 4 hours.")
    att = attendees if attendees is not None else default_attendees(store, board_id)
    now = time.time()
    cur = store.execute("INSERT INTO board_meetings (board_id, title, day, start, minutes, attendees, requested_by, note, created_at, updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?)", (board_id, title, day, start, minutes, json.dumps(att), requested_by[:80], note[:300], now, now))
    return meeting(store, cur.lastrowid)


def update_meeting(store, meeting_id: int, **fields) -> dict:
    allowed = {"title", "day", "start", "minutes", "status", "event_id", "meet_link", "note", "reminded_at", "attendees"}
    sets, vals = [], []
    for k, v in fields.items():
        if k in allowed and v is not None:
            sets.append(f"{k}=?"); vals.append(json.dumps(v) if k == "attendees" else v)
    if sets:
        store.execute(f"UPDATE board_meetings SET {', '.join(sets)}, updated_at=? WHERE id=?", [*vals, time.time(), meeting_id])
    return meeting(store, meeting_id)


def set_rsvp(store, meeting_id: int, contact_id: str, answer: str, reason: str = "") -> None:
    store.execute("INSERT INTO meeting_rsvps (meeting_id, contact_id, answer, reason, at) VALUES (?,?,?,?,?) "
                  "ON CONFLICT(meeting_id, contact_id) DO UPDATE SET answer=excluded.answer, reason=excluded.reason, at=excluded.at",
                  (meeting_id, contact_id, answer, reason.strip()[:500], time.time()))


def meetings_for(store, contact_id: str, day: str, statuses: tuple[str, ...] = ("booked",)) -> list[dict]:
    return [m for m in meetings(store, day=day, statuses=statuses) if any(a.get("contact_id") == contact_id for a in m["attendees"])]


def find_slot(store, day: str, minutes: int, attendees: list[dict], owner_busy: list[list[int]] | None = None,
              not_before: int = 0, skip_meeting: int | None = None) -> dict:
    """The first time on `day` when every attendee is free for `minutes`.

    Team members count by what they answered for that day; one who hasn't answered counts by their usual job hours
    and is listed in "unconfirmed". The owner counts by `owner_busy` (their calendar, [[startMinute, endMinute]]).
    Meetings already placed that day block their attendees. Client people don't constrain the time.
    Returns {"start": "HH:MM" | "", "unconfirmed": [names], "note": str}."""
    free = [[max(DAY_START, not_before), DAY_END]]
    free = subtract(free, owner_busy or [])
    unconfirmed, detail = [], []
    ids = {a.get("contact_id") for a in attendees if a.get("kind") == "team" and a.get("contact_id")}
    for other in meetings(store, day=day, statuses=("suggested", "booked")):
        if other["id"] == skip_meeting or not other["start"]:
            continue
        involved = {a.get("contact_id") for a in other["attendees"] if a.get("contact_id")} & ids
        owner_in = any(a.get("kind") == "owner" for a in other["attendees"]) and any(a.get("kind") == "owner" for a in attendees)
        if involved or owner_in:
            s = minutes_of(other["start"])
            free = subtract(free, [[s, s + other["minutes"]]])
    for cid in ids:
        m = member(store, cid)
        if not m:
            continue
        a = availability(store, cid, day)
        if a and a["answered_at"]:
            theirs = a["slots"]
            detail.append(f"{m['name']}: {span_text(theirs)}")
        else:
            theirs = usual_free(m, day)
            unconfirmed.append(m["name"])
            detail.append(f"{m['name']}: not answered")
        free = intersect(free, theirs)
    for a, b in free:
        a = -(-a // 15) * 15  # on a quarter hour
        if b - a >= minutes:
            note = f"Everyone is free {clock(a)} – {clock(b)}." if not unconfirmed else \
                f"Fits everyone who answered; {', '.join(unconfirmed)} {'has' if len(unconfirmed) == 1 else 'have'}n't answered yet."
            return {"start": hhmm(a), "unconfirmed": unconfirmed, "note": note}
    return {"start": "", "unconfirmed": unconfirmed,
            "note": f"No {minutes}-minute slot when everyone is free on {day_label(day)}. " + "; ".join(detail)}


# ------------------------------------------------------------------------------ suggestions
def suggestions(store, board_id: str, status: str = "open") -> list[dict]:
    return store.rows("SELECT * FROM board_suggestions WHERE board_id=? AND status=? ORDER BY id DESC", (board_id, status))


def replace_suggestions(store, board_id: str, new: list[dict]) -> list[dict]:
    store.execute("DELETE FROM board_suggestions WHERE board_id=? AND status='open'", (board_id,))
    for s in new[:3]:
        text = str(s.get("text", "")).strip()[:300]
        if text:
            action = s.get("action") if s.get("action") in ("meeting", "item", "note") else "note"
            store.execute("INSERT INTO board_suggestions (board_id, text, reason, action, created_at) VALUES (?,?,?,?,?)",
                          (board_id, text, str(s.get("reason", "")).strip()[:300], action, time.time()))
    return suggestions(store, board_id)


def set_suggestion(store, board_id: str, suggestion_id: int, status: str) -> None:
    if status not in ("done", "dismissed"):
        raise BoardError("A suggestion is done or dismissed.")
    store.execute("UPDATE board_suggestions SET status=? WHERE id=? AND board_id=?", (status, suggestion_id, board_id))


def rule_suggestions(store, board: dict, now: float | None = None) -> list[dict]:
    """Suggestions that need no model: things anyone can check on the board (quiet for a week, no next meeting…)."""
    now = now or time.time()
    out = []
    last = store.row("SELECT at FROM board_entries WHERE board_id=? AND kind IN ('update','meeting','decision') ORDER BY at DESC LIMIT 1",
                     (board["id"],))
    quiet = int((now - (last["at"] if last else board["created_at"])) / 86400)
    upcoming = meetings(store, board_id=board["id"], start_day=today(store.settings()).isoformat(), statuses=("suggested", "booked"))
    if not upcoming:
        out.append({"text": "Schedule the next sync", "action": "meeting",
                    "reason": f"Nothing is planned and the last update was {quiet} day{'s' if quiet != 1 else ''} ago." if quiet
                    else "No meeting is planned for this board."})
    if quiet >= 7:
        out.append({"text": "Log where things stand", "reason": f"No update for {quiet} days.", "action": "note"})
    since = int((now - (board["stage_since"] or board["created_at"])) / 86400)
    if since >= 14 and board["stage"] != (board["stages"] or [""])[-1]:
        out.append({"text": f"Decide whether to move on from \"{board['stage']}\"", "reason": f"This board has been in {board['stage']} for {since} days.",
                    "action": "note"})
    open_items = [i for i in items(store, board["id"]) if not i["done"]]
    old = [i for i in open_items if now - i["created_at"] > 10 * 86400]
    if old:
        out.append({"text": f"Close or drop: {old[0]['text']}", "reason": f"Open for {int((now - old[0]['created_at']) / 86400)} days.", "action": "item"})
    return out[:3]


def digest(store, board: dict, entries_limit: int = 8, brief: tuple[str, ...] = (), only_for: str = "") -> str:
    """The board in a few lines, for a status reply in a chat and as context for the model.
    `brief` names the parts of the client brief to include (none for the team's menu status); `only_for` (a contact
    id) keeps only that person's open tasks and the ones nobody has yet."""
    lines = [f"*{board['name']}* · stage: {board['stage']}"]
    facts = [f"{k}: {board['props'][k]}" for k in ("industry", "location", "website", "since") if brief and board["props"].get(k)]
    if facts:
        lines.append("Client · " + " · ".join(facts))
    lines += [f"{BRIEF[k]}: {board[k][:700]}" for k in brief if board.get(k)]
    if board["summary"]:
        lines.append(board["summary"][:600])
    recent = entries(store, board["id"], entries_limit)
    if recent:
        lines.append("Recent:")
        lines += [f"• {datetime.fromtimestamp(e['at']).strftime('%d %b')}: {e['text'][:160]}" for e in recent[:4]]
    open_items = [i["text"] + (f" ({', '.join(x for x in (i['assignee_name'], i['due'] and 'due ' + day_label(i['due'])) if x)})"
                               if i["assignee_name"] or i["due"] else "") for i in items(store, board["id"])
                  if not i["done"] and (not only_for or i["assignee"] in ("", only_for))]
    if open_items:
        lines.append("Open: " + "; ".join(open_items[:5]))
    nxt = meetings(store, board_id=board["id"], start_day=today(store.settings()).isoformat(), statuses=("booked", "suggested"))
    if nxt:
        lines.append(f"Next: {nxt[0]['title']} · {nxt[0]['when']}" + ("" if nxt[0]["status"] == "booked" else " (not confirmed)"))
    return "\n".join(lines)


def full(store, board_id: str) -> dict:
    """Everything the board page shows, in one read."""
    b = need(store, board_id)
    return {**b, "people": people(store, board_id), "entries": entries(store, board_id), "items": items(store, board_id),
            "meetings": meetings(store, board_id=board_id), "suggestions": suggestions(store, board_id),
            "templates": {k: v["label"] for k, v in TEMPLATES.items()}, "roles": ROLES}
