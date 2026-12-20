"""The team's daily loop and the boards in a teammate's chat, Telegram or WhatsApp (docs/Donna_Client_Board_Scope.md §5, §6, §9).

Every evening Donna asks each team member when they are free tomorrow (a poll, or typed times), nudges once, and
places the meetings that are waiting; the owner approves the plan and the meetings are booked with a Google Meet
link. Every morning she sends each member their meetings (with the link) and asks whether they can join; a "no"
gets "what's the reason?", and the owner and the board's admin are told. A team member with a role on a board can
also run that board from their chat by sending "boards"; what they may do there is `donna/roles.py`. The slash
commands (/free, /team, /tasks, /today, /help) are answered here too.

Everything in this file is code: no model call is made for the questions, the answers, the plan or the menu.
`ChannelManager` calls `inbound()` before any model call; `run_due()` is ticked twice a minute by the app.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from datetime import datetime, timedelta

from . import audit, availability, boards, identity, llm, roles
from .agent import call_tool, find_tool
from .boards import BoardError, clock, day_label, minutes_of

log = logging.getLogger("donna.team")
TICK_SECONDS = 30
MENU_SECONDS = 30 * 60        # a boards-menu question stays open this long
ANSWER_SECONDS = 14 * 3600    # typed answers to the check-in / "can you join?" count for this long
REASON_SECONDS = 3 * 3600

MESSAGES = {  # every text Donna sends in the loop; each can be changed in Team → Messages ({name}, {day}, …)
    "checkin": "Hi {name}, when are you free tomorrow ({day})? Tick all that fit, or type exact times like 7:30 – 9 pm.",
    "nudge": "{name}, a quick reminder: when are you free tomorrow ({day})? Type times like 7 – 9 pm, or \"not free\".",
    "thanks": "Thanks {name}. Noted for {day}: {times}.",
    "brief": "Good morning {name}. Today's meetings:\n{meetings}",
    "rsvp": "Can you join?",
    "reason": "No problem. What's the reason? One line is enough; I'll pass it on to {owner}.",
    "reminder": "⏰ {meeting} starts at {time}, in {minutes} minutes.{link}",
    "booked": "📅 {meeting} · {board}\n{when} · {minutes} min{link}",
    "debrief": "How did \"{meeting}\" go? Reply in one message and I'll add it to {board}'s progress.",
    "welcome": "Hi {name}, {by} added you to the client board *{board}* as {role}. Send *boards* here any time: you can {can}.",
    "passed_on": "🕒 {name} is free on {day}: {times} ({board})",
    "joined": "Hi {name}, you're in. I'm Donna, {agent}. You are {role} here: you can {can}.\n\nTap / for the commands, or just "
              "write to me in your own words.",
}
COMMANDS = [("free", "Say when you are free"), ("team", "Who is free tomorrow"), ("boards", "Your client boards"),
            ("tasks", "Your open tasks"), ("today", "Today's meetings"), ("help", "What you can do here")]
_CMD = re.compile(r"^/([a-z_]{1,20})(?:@\w+)?(?:\s+(.*))?$", re.I | re.S)
TOLD_AFTER = 90               # seconds an answer rests before the board's admins get it (a poll sends one event per tick)
TOLD_WITHIN = 6 * 3600        # an answer older than this is no longer passed on
RSVP = [
    {"id": "yes", "label": "✅ Yes, I'll be there"},
    {"id": "late", "label": "⏰ Yes, but a little late"},
    {"id": "no", "label": "❌ Can't make it"},
]
ACTIONS = [  # the boards menu; `can` is the key in boards.CAN
    {"id": "status", "label": "📊 Status", "can": "status"},
    {"id": "recent", "label": "🗂 Recent progress", "can": "recent"},
    {"id": "upcoming", "label": "📅 Upcoming meetings", "can": "upcoming"},
    {"id": "log", "label": "📝 Log an update", "can": "log"},
    {"id": "members", "label": "👥 Members", "can": "members"},
    {"id": "availability", "label": "🕒 Team availability", "can": "availability"},
    {"id": "schedule", "label": "📹 Schedule a meeting", "can": "schedule"},
    {"id": "add_member", "label": "➕ Add a team member", "can": "add_member"},
    {"id": "task_done", "label": "☑️ Tick off a task", "can": "task_done"},
    {"id": "add_task", "label": "🆕 Add a task", "can": "add_task"},
    {"id": "ask", "label": "📣 Ask the team when they're free", "can": "ask"},
    {"id": "daily_ask", "label": "🌙 Ask them every evening", "can": "daily_ask"},
]   # a WhatsApp poll holds 12 options at most: an admin sees all 12
MENU_KINDS = ("board", "action", "update", "meet", "addmember", "task", "taskdone", "asktime")
_DAYWORD = (r"(?:day after tomorrow|today|tonight|tomorrow|tmrw|(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*|\d{4}-\d{2}-\d{2}|"
            r"\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*)")
_DUE = re.compile(r"[,;]?\s*\b(?:(?:due\s+)?(?:by|on|before|till|until)|due)\s+(" + _DAYWORD + r")\b(?!['’])|[,;]?\s*\b(today|tomorrow)\s*[.!]?\s*$", re.I)
_OFF = re.compile(r"^\s*(off|stop|none|no|never|cancel|band|nako)\s*[.!]?\s*$", re.I)
_CLOCK = re.compile(r"^\s*(?:at\s+|every (?:day|evening|night) at\s+)?(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?\s*[.!]?\s*$", re.I)
_BOARDS = re.compile(r"^\s*(?:@?donna[,:]?\s+)?(?:my\s+|client\s+)?(boards?|projects?)\s*[?.!]*\s*$", re.I)
_YES = re.compile(r"^\s*(yes|yep|yeah|y|haan|ha|ho|hoy|ok|okay|sure|will join|i'?ll (be there|join)|joining|👍)\b", re.I)
_LATE = re.compile(r"\b(late|delay(ed)?|usheer|der)\b", re.I)
_NO = re.compile(r"^\s*(no|nope|n|nahi|nahin|nako|can'?t|cannot|won'?t|not (able|possible|joining|coming))\b[\s,.:;-]*", re.I)
OWNER_CMD = re.compile(r"^\s*(approve|book|decline|reject|cancel)\s+(plan|M\d+)\s*[.!]?\s*$", re.I)


def evening_time(raw: str) -> str | None:
    """"10 pm", "21:30", "9:30" (no am/pm means the evening) → "HH:MM"; "off" → ""; anything else → None."""
    if _OFF.match(raw or ""):
        return ""
    m = _CLOCK.match(raw or "")
    if not m:
        return None
    hour, ap = int(m.group(1)), (m.group(3) or "").lower()
    hour += 12 if ap == "pm" and hour < 12 else 0
    hour = 0 if ap == "am" and hour == 12 else hour
    hour += 12 if not ap and 1 <= hour <= 11 else 0
    if hour > 23 or int(m.group(2) or 0) > 59:
        return None
    return f"{hour:02d}:{int(m.group(2) or 0):02d}"


def text_of(settings: dict, key: str, **values) -> str:
    template = (settings.get("board_messages") or {}).get(key) or MESSAGES[key]
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1), m.group(0))), template)


def first_name(contact: dict) -> str:
    return (contact.get("address_as") or "").strip() or (contact.get("display_name") or contact.get("name") or "").split(" ")[0]


class TeamLoop:
    def __init__(self, store, channels, hub):
        self.store, self.channels, self.hub = store, channels, hub
        self.busy_fn = None  # tests: the owner's busy blocks for a day, as [[startMinute, endMinute]]

    # ================================================================== small helpers
    def _settings(self) -> dict:
        return self.store.settings()

    def _now(self) -> datetime:
        return datetime.now(boards.tz_of(self._settings()))

    def _prompt(self, contact_id: str) -> dict | None:
        p = self.store.row("SELECT * FROM team_prompts WHERE contact_id=?", (contact_id,))
        if not p:
            return None
        limit = ANSWER_SECONDS if p["kind"] == "rsvp" else REASON_SECONDS if p["kind"] == "reason" else MENU_SECONDS
        return p if time.time() - p["asked_at"] < limit else None

    def _ask(self, contact_id: str, kind: str, ref: str = "") -> None:
        self.store.execute("INSERT INTO team_prompts (contact_id, kind, ref, asked_at) VALUES (?,?,?,?) ON CONFLICT(contact_id) "
                           "DO UPDATE SET kind=excluded.kind, ref=excluded.ref, asked_at=excluded.asked_at",
                           (contact_id, kind, ref, time.time()))

    def _clear(self, contact_id: str) -> None:
        self.store.execute("DELETE FROM team_prompts WHERE contact_id=?", (contact_id,))

    async def _say(self, conv: dict, text: str, heard: str = "", options: list[str] | None = None) -> None:
        """Reply in a member's chat, keeping both sides in the conversation so a later model turn knows about it.
        `options`: buttons under it where the channel has them (a tap sends the label back)."""
        if heard:
            self.store.add_message(conv["conversation_id"], "user", heard)
        self.store.add_message(conv["conversation_id"], "assistant", text)
        await self.channels.send_text(conv, text, author="donna", **({"options": options} if options is not None else {}))

    async def _poll(self, conv: dict, question: str, labels: list[str], multi: bool = False) -> bool:
        fallback = question + "\n" + "\n".join(f"{i}. {label}" for i, label in enumerate(labels, 1)) + \
            ("\nReply with the numbers." if multi else "\nReply with the number.")
        self.store.add_message(conv["conversation_id"], "assistant", fallback)
        sent = await self.channels.send_poll(conv, question, labels, fallback, multi=multi)
        return sent.ok or sent.uncertain

    @staticmethod
    def _pick(text: str, labels: list[str], selected: list[str]) -> int | None:
        """Which option they chose: a poll vote (by its label), a number, or the option's words."""
        for s in selected:
            if s in labels:
                return labels.index(s)
        t = (text or "").strip().lower()
        if m := re.fullmatch(r"(\d{1,2})[.)]?", t):
            i = int(m.group(1)) - 1
            return i if 0 <= i < len(labels) else None
        plain = [re.sub(r"[^\w\s]", "", label).strip().lower() for label in labels]
        hits = [i for i, p in enumerate(plain) if t and (t == p or t in p or p in t)]
        return hits[0] if len(hits) == 1 else None

    async def owner_busy(self, day: str) -> list[list[int]]:
        """The owner's busy time that day from Google Calendar (free/busy only). Empty when it isn't connected."""
        if self.busy_fn:
            return self.busy_fn(day)
        tz = boards.tz_of(self._settings())
        start = datetime.fromisoformat(day).replace(tzinfo=tz)
        try:
            blocks = await asyncio.to_thread(availability._busy, start, start + timedelta(days=1))
        except Exception as e:  # noqa: BLE001 - not signed in, offline…: plan without the calendar
            log.info("Calendar free/busy unavailable for the plan: %s", e)
            return []
        out = []
        for a, b in blocks:
            a, b = a.astimezone(tz), b.astimezone(tz)
            lo = 0 if a.date() < start.date() else a.hour * 60 + a.minute
            hi = 1440 if b.date() > start.date() else b.hour * 60 + b.minute
            if hi > lo:
                out.append([lo, hi])
        return out

    # ================================================================== the night check-in
    async def checkin(self, day: str | None = None, only: set[str] | None = None, again: bool = False) -> dict:
        """Ask each team member when they are free on `day` (default: tomorrow). Each is asked once per day."""
        settings = self._settings()
        day = day or (boards.today(settings) + timedelta(days=1)).isoformat()
        asked, skipped = [], []
        for m in boards.members(self.store):
            if (only is not None and m["contact_id"] not in only) or (only is None and not m["checkin"]):
                continue
            a = boards.availability(self.store, m["contact_id"], day)
            if a and (a["asked_at"] or a["answered_at"]) and not again:
                continue
            conv = self.channels.conv_for_contact(m["contact_id"]) if m["reachable"] else None
            if not conv:
                skipped.append(f"{m['name']} (hasn't joined on Telegram or WhatsApp, or switched off in Contacts)")
                continue
            question = text_of(settings, "checkin", name=first_name(m), day=day_label(day), owner=identity.owner_name(settings, self.store))
            if identity.needs_introduction(self.store, conv):  # her first message to them: say who she is, in words
                sent = await self.channels.send_to_contact(m["contact_id"], question)
                if not sent["ok"]:
                    skipped.append(f"{m['name']} ({sent['detail']})")
                    continue
                question = f"Free tomorrow ({day_label(day)})?"
            if not await self._poll(conv, question, [b["label"] for b in boards.BANDS], multi=True):
                skipped.append(f"{m['name']} (not delivered)")
                continue
            boards.mark_asked(self.store, m["contact_id"], day)
            asked.append(m["name"])
        audit.record(self.store, "donna", "team.checkin", day, asked=asked, skipped=skipped)
        return {"day": day, "asked": asked, "skipped": skipped}

    async def nudge(self, day: str | None = None) -> dict:
        settings = self._settings()
        day = day or (boards.today(settings) + timedelta(days=1)).isoformat()
        nudged = []
        for m in boards.members(self.store):
            a = boards.availability(self.store, m["contact_id"], day)
            if not a or not a["asked_at"] or a["answered_at"] or a["nudged_at"] or not m["reachable"]:
                continue
            sent = await self.channels.send_to_contact(m["contact_id"], text_of(settings, "nudge", name=first_name(m), day=day_label(day)))
            if sent["ok"]:
                boards.mark_asked(self.store, m["contact_id"], day, nudge=True)
                nudged.append(m["name"])
        return {"day": day, "nudged": nudged}

    # ================================================================== a board's own evening ask, and passing answers on
    async def invite(self, board_id: str, contact_id: str, by: str = "") -> dict:
        """Tell a team member in their chat that they are on a board, and what they can do there. {"ok", "message"}."""
        settings = self._settings()
        board, m = boards.need(self.store, board_id), boards.member(self.store, contact_id)
        role = boards.role_of(self.store, board_id, contact_id)
        if not m or not role:
            return {"ok": False, "message": "They aren't on this board."}
        if not m["reachable"]:
            return {"ok": False, "message": f"{m['name']} can't be messaged: they haven't joined on Telegram or WhatsApp, or are switched off in Contacts."}
        text = text_of(settings, "welcome", name=first_name(m), by=by or identity.owner_name(settings, self.store), board=board["name"],
                       role=boards.ROLES[role].lower(), can=roles.words(self.store, contact_id, role), owner=identity.owner_name(settings, self.store))
        sent = await self.channels.send_to_contact(contact_id, text)
        if not sent["ok"]:
            return {"ok": False, "message": re.sub(r"^Error:?\s*", "", sent["detail"])}
        boards.mark_invited(self.store, board_id, contact_id)
        audit.record(self.store, "donna", "board.invite", board_id, contact=contact_id, by=by or "owner")
        return {"ok": True, "message": f"Told {m['name']} on {self._where(contact_id)}."}

    async def ask_board(self, board_id: str, day: str | None = None, again: bool = True, skip: str = "") -> dict:
        """Ask the board's team when they are free on `day` (default tomorrow). Those who answered already aren't asked,
        nor is anyone whose check-in the owner switched off in Team, nor `skip` (the admin who is asking)."""
        day = day or (boards.today(self._settings()) + timedelta(days=1)).isoformat()
        team = [m for m in boards.members(self.store) if board_id in m["boards"] and m["checkin"] and m["contact_id"] != skip]
        waiting = {m["contact_id"] for m in team if not (boards.availability(self.store, m["contact_id"], day) or {}).get("answered_at")}
        res = await self.checkin(day, only=waiting, again=again) if waiting else {"day": day, "asked": [], "skipped": []}
        return {**res, "answered": [m["name"] for m in team if m["contact_id"] not in waiting]}

    async def run_boards(self, now: datetime | None = None) -> list[str]:
        """Each tick, while Donna is on: boards whose evening ask is due, and answers the board admins haven't seen yet.
        This doesn't need the daily loop switched on: a board's ask is set on that board."""
        settings = self._settings()
        if not settings.get("messaging_enabled", True):
            return []
        now = now or self._now()
        minute, today = now.hour * 60 + now.minute, now.date().isoformat()
        ran = []
        if now.weekday() in set(settings.get("team_days") or range(7)):
            for b in self.store.rows("SELECT id, name, ask_time FROM boards WHERE archived=0 AND ask_time<>''"):
                at = minutes_of(b["ask_time"])
                if at <= minute < at + 120 and self._ran(f"ask:{b['id']}", today):
                    res = await self.ask_board(b["id"], (now.date() + timedelta(days=1)).isoformat(), again=False)
                    ran.append(f"asked {b['name']}: {', '.join(res['asked']) or 'nobody new'}")
        ran += await self.tell_admins()
        return ran

    async def tell_admins(self) -> list[str]:
        """Pass each new availability answer on to the admins of the boards that member is on. (The owner sees every
        answer in Team and in the nightly plan.)"""
        t = time.time()
        rows = self.store.rows("SELECT * FROM team_availability WHERE answered_at IS NOT NULL AND answered_at<=? AND answered_at>? "
                               "AND (told_at IS NULL OR told_at<answered_at)", (t - TOLD_AFTER, t - TOLD_WITHIN))
        told = []
        for a in rows:
            self.store.execute("UPDATE team_availability SET told_at=? WHERE contact_id=? AND day=?", (t, a["contact_id"], a["day"]))
            m = boards.member(self.store, a["contact_id"])
            if not m:
                continue
            times, to = boards.span_text(json.loads(a["slots"] or "[]")), {}
            for b in boards.boards_of(self.store, a["contact_id"]):
                for admin in roles.board_admins(self.store, b["id"]):
                    if admin != a["contact_id"]:
                        to.setdefault(admin, []).append(b["name"])
            for admin, names in to.items():
                sent = await self.channels.send_to_contact(admin, text_of(self._settings(), "passed_on", name=m["name"], day=day_label(a["day"]),
                                                                          times=times, board=", ".join(names)))
                if sent["ok"]:
                    told.append(f"{m['name']} → {(boards.member(self.store, admin) or {}).get('name', admin)}")
        return told

    def _open_checkin(self, contact_id: str) -> dict | None:
        """The day this member was last asked about, while an answer still makes sense."""
        today = boards.today(self._settings()).isoformat()
        return self.store.row("SELECT * FROM team_availability WHERE contact_id=? AND asked_at IS NOT NULL AND asked_at>? AND day>=? "
                              "ORDER BY asked_at DESC LIMIT 1", (contact_id, time.time() - ANSWER_SECONDS, today))

    async def _availability_answer(self, conv: dict, contact: dict, day: str, slots: list[list[int]], raw: str,
                                   confirm: bool = False) -> str:
        first = not (boards.availability(self.store, contact["id"], day) or {}).get("answered_at")
        boards.set_availability(self.store, contact["id"], day, slots, raw)
        if first or confirm:  # a poll sends one event per tick: thank them once, then just keep the latest answer
            await self._say(conv, text_of(self._settings(), "thanks", name=first_name(contact), day=day_label(day),
                                          times=boards.span_text(slots)), heard=raw)
        else:
            self.store.add_message(conv["conversation_id"], "user", raw)
        return f"availability for {day}: {boards.span_text(slots)}"

    # ================================================================== the plan
    async def place(self, meeting_id: int) -> dict:
        """Pick the time for a meeting that has none yet (the first slot when everyone is free)."""
        m = boards.meeting(self.store, meeting_id)
        if not m or m["start"]:
            return m
        now = self._now()
        not_before = now.hour * 60 + now.minute + 30 if m["day"] == now.date().isoformat() else 0
        slot = boards.find_slot(self.store, m["day"], m["minutes"], m["attendees"], await self.owner_busy(m["day"]),
                                not_before=not_before, skip_meeting=m["id"])
        return boards.update_meeting(self.store, m["id"], start=slot["start"], note=slot["note"])

    async def plan(self, day: str | None = None, tell_owner: bool = True) -> dict:
        """Place tomorrow's waiting meetings and tell the owner what needs their OK."""
        settings = self._settings()
        day = day or (boards.today(settings) + timedelta(days=1)).isoformat()
        waiting = []
        for m in boards.meetings(self.store, day=day, statuses=("suggested",)):
            waiting.append(await self.place(m["id"]) if not m["start"] else m)
        team = boards.team_day(self.store, day)
        lines = [f"Tomorrow, {day_label(day)}"]
        answered = [f"{t['name']} ({t['text']})" for t in team if t["answered"]]
        silent = [t["name"] for t in team if not t["answered"] and t["asked"]]
        if answered:
            lines.append("Free: " + "; ".join(answered))
        if silent:
            lines.append("No answer yet: " + ", ".join(silent))
        if waiting:
            lines.append("Waiting for your OK:")
            lines += [f"• M{m['id']} {m['title']} ({m['board_name']}) · " + (f"{clock(minutes_of(m['start']))}, {m['minutes']} min" if m["start"]
                      else "no time fits") for m in waiting]
            lines.append("Reply \"approve plan\" to book them, or open Team.")
        elif not answered and not silent:
            return {"day": day, "meetings": [], "told": False}
        if tell_owner:
            await self.channels.notify_owner("Tomorrow's plan", "\n".join(lines[1:]) if len(lines) > 1 else "Nothing is planned.")
        return {"day": day, "meetings": waiting, "told": tell_owner, "text": "\n".join(lines)}

    # ================================================================== booking
    async def book(self, meeting_id: int, day: str = "", start: str = "", actor: str = "owner") -> dict:
        """The owner approved a meeting: create the Calendar event with a Meet link (Google emails the invites) and
        tell each team attendee on WhatsApp. Returns {"ok", "message", "meeting"}."""
        settings = self._settings()
        m = boards.meeting(self.store, meeting_id)
        if not m:
            return {"ok": False, "message": "That meeting doesn't exist.", "meeting": None}
        if m["status"] == "booked":
            return {"ok": True, "message": f"{m['title']} is already booked for {m['when']}.", "meeting": m}
        if m["status"] != "suggested":
            return {"ok": False, "message": f"{m['title']} is {m['status']}.", "meeting": m}
        try:
            if day or start:
                m = boards.update_meeting(self.store, m["id"], day=day or None, start=boards.hhmm(minutes_of(start)) if start else None)
        except (TypeError, ValueError):
            return {"ok": False, "message": "Give the time as HH:MM.", "meeting": m}
        if not m["start"]:
            m = await self.place(m["id"])
            if not m["start"]:
                return {"ok": False, "message": m["note"] or "No time fits everyone; pick one yourself.", "meeting": m}
        begins = datetime.fromisoformat(f"{m['day']}T{m['start']}")
        if begins.replace(tzinfo=boards.tz_of(settings)) < self._now() - timedelta(minutes=5):
            return {"ok": False, "message": f"{m['when']} has already passed; pick another time.", "meeting": m}
        tool = find_tool(self.hub, "create_event", settings)
        if not tool:
            return {"ok": False, "message": "Google Calendar isn't connected (Connections → Google), so I can't make the Meet link.", "meeting": m}
        emails = sorted({a["email"] for a in m["attendees"] if a.get("email")})
        args = {"summary": f"{m['title']} · {m['board_name']}"[:200] if m["board_name"] else m["title"],
                "start_time": begins.isoformat()[:16], "end_time": (begins + timedelta(minutes=m["minutes"])).isoformat()[:16],
                "description": f"Scheduled by Donna for the board \"{m['board_name']}\".", "add_meet": True}
        if emails:
            args["attendees"] = ",".join(emails)
        ok, out = await call_tool(self.hub, tool, args, None, self.store)
        out = out or ""
        if not ok:
            audit.record(self.store, actor, "board.meeting.book", str(m["id"]), outcome="failed", result=out[:300])
            return {"ok": False, "message": f"Couldn't book it: {re.sub(r'^Error:?\s*', '', out)[:300]}", "meeting": m}
        event_id = (re.search(r"ID: (\S+)", out) or [None, ""])[1]
        link = (re.search(r"https://meet\.google\.com/[\w-]+", out) or [""])[0]
        m = boards.update_meeting(self.store, m["id"], status="booked", event_id=event_id, meet_link=link)
        audit.record(self.store, actor, "board.meeting.book", str(m["id"]), when=m["when"], attendees=len(m["attendees"]))
        told, missed = [], []
        for a in m["attendees"]:
            if a.get("kind") != "team" or not a.get("contact_id"):
                continue
            sent = await self.channels.send_to_contact(a["contact_id"], self._booked_text(m, settings))
            (told if sent["ok"] else missed).append(a["name"])
        message = f"Booked {m['title']} for {m['when']}" + (f" · {link}" if link else " (no Meet link came back)") + "." \
            + (f" Told {', '.join(told)}." if told else "") + (f" Couldn't message {', '.join(missed)}." if missed else "") \
            + (f" Invites went to {len(emails)} email address{'es' if len(emails) != 1 else ''}." if emails else "")
        return {"ok": True, "message": message, "meeting": m}

    @staticmethod
    def _booked_text(m: dict, settings: dict) -> str:
        return text_of(settings, "booked", meeting=m["title"], board=m["board_name"], when=m["when"], minutes=m["minutes"],
                       link=f"\nJoin: {m['meet_link']}" if m["meet_link"] else "")

    async def cancel(self, meeting_id: int, tell: bool = True) -> dict:
        m = boards.meeting(self.store, meeting_id)
        if not m or m["status"] in ("done", "cancelled"):
            return {"ok": False, "message": "There's nothing to cancel.", "meeting": m}
        was_booked = m["status"] == "booked"
        if was_booked and m["event_id"]:
            tool = find_tool(self.hub, "delete_event", self._settings())
            if tool:
                await call_tool(self.hub, tool, {"event_id": m["event_id"]}, None, self.store)
        m = boards.update_meeting(self.store, m["id"], status="cancelled")
        if was_booked and tell:
            for a in m["attendees"]:
                if a.get("kind") == "team" and a.get("contact_id"):
                    await self.channels.send_to_contact(a["contact_id"], f"Cancelled: {m['title']} ({m['when']}).")
        return {"ok": True, "message": f"Cancelled {m['title']}.", "meeting": m}

    async def owner_command(self, verb: str, ref: str) -> str:
        """"approve plan", "approve M12", "decline M12" from the owner's own chat."""
        verb = verb.lower()
        if ref.lower() == "plan":
            day = (boards.today(self._settings()) + timedelta(days=1)).isoformat()
            waiting = boards.meetings(self.store, day=day, statuses=("suggested",)) or \
                boards.meetings(self.store, day=boards.today(self._settings()).isoformat(), statuses=("suggested",))
            if not waiting:
                return "No meetings are waiting for your OK."
            if verb in ("decline", "reject", "cancel"):
                for m in waiting:
                    await self.cancel(m["id"], tell=False)
                return f"Dropped {len(waiting)} meeting{'s' if len(waiting) != 1 else ''}."
            return "\n".join([(await self.book(m["id"]))["message"] for m in waiting])
        m = boards.meeting(self.store, int(ref[1:]))
        if not m:
            return f"There's no meeting {ref.upper()}."
        if verb in ("decline", "reject", "cancel"):
            return (await self.cancel(m["id"]))["message"]
        return (await self.book(m["id"]))["message"]

    # ================================================================== the morning brief
    def _brief_text(self, m: dict, todays: list[dict], settings: dict) -> str:
        lines = []
        for x in todays:
            lines.append(f"• {clock(minutes_of(x['start']))} · {x['title']}" + (f" ({x['board_name']})" if x["board_name"] else "") + f" · {x['minutes']} min")
            if x["meet_link"]:
                lines.append(f"  Join: {x['meet_link']}")
        return text_of(settings, "brief", name=first_name(m), meetings="\n".join(lines), owner=identity.owner_name(settings, self.store))

    async def brief(self, day: str | None = None) -> dict:
        """Send each member today's meetings (with the Meet link) and ask whether they can join."""
        settings = self._settings()
        day = day or boards.today(settings).isoformat()
        sent_to = []
        for m in boards.members(self.store):
            todays = boards.meetings_for(self.store, m["contact_id"], day)
            if not todays or not m["reachable"]:
                continue
            sent = await self.channels.send_to_contact(m["contact_id"], self._brief_text(m, todays, settings))
            conv = self.channels.conv_for_contact(m["contact_id"])
            if not sent["ok"] or not conv:
                continue
            await self._poll(conv, text_of(settings, "rsvp", name=first_name(m)) if len(todays) == 1 else "Can you join all of them?",
                             [r["label"] for r in RSVP])
            self._ask(m["contact_id"], "rsvp", day)
            sent_to.append(m["name"])
        audit.record(self.store, "donna", "team.brief", day, sent=sent_to)
        return {"day": day, "sent": sent_to}

    async def _rsvp(self, conv: dict, contact: dict, day: str, answer: str, heard: str, reason: str = "") -> str:
        settings = self._settings()
        todays = boards.meetings_for(self.store, contact["id"], day)
        if not todays:
            return ""
        if answer != "no":
            for m in todays:
                boards.set_rsvp(self.store, m["id"], contact["id"], answer)
            self._clear(contact["id"])
            await self._say(conv, "Great, see you there." if answer == "yes" else "Noted, I'll tell them you may be a little late.", heard=heard)
            if answer == "late":
                await self._tell_about(contact, todays, "will be a little late for", "")
            return f"{answer} to today's meetings"
        if len(todays) == 1 and len(reason) >= 6:
            return await self._decline(conv, contact, todays, reason, heard)
        if len(todays) == 1:
            boards.set_rsvp(self.store, todays[0]["id"], contact["id"], "no")
            question = text_of(settings, "reason", name=first_name(contact), owner=identity.owner_name(settings, self.store))
        else:
            listed = "\n".join(f"{i}. {clock(minutes_of(m['start']))} · {m['title']}" for i, m in enumerate(todays, 1))
            question = f"Which one can't you make, and why?\n{listed}\nReply like \"2 client call at that time\", or \"all …\"."
        self._ask(contact["id"], "reason", day)
        await self._say(conv, question, heard=heard)
        return "can't make it; asked for the reason"

    async def _decline(self, conv: dict, contact: dict, todays: list[dict], reason: str, heard: str) -> str:
        which = todays
        if len(todays) > 1 and (m := re.match(r"^\s*(all|both|\d(?:\s*(?:,|and|&)\s*\d)*)\b[\s,:.-]*(.*)$", reason, re.I | re.S)):
            if m.group(1).lower() not in ("all", "both"):
                picked = [int(n) - 1 for n in re.findall(r"\d", m.group(1))]
                which = [todays[i] for i in picked if 0 <= i < len(todays)] or todays
            reason = m.group(2).strip() or reason
        for x in todays:
            if x in which:
                boards.set_rsvp(self.store, x["id"], contact["id"], "no", reason)
            elif contact["id"] not in x["rsvps"]:
                boards.set_rsvp(self.store, x["id"], contact["id"], "yes")
        self._clear(contact["id"])
        owner = identity.owner_name(self._settings(), self.store)
        await self._say(conv, f"Thanks, I've told {owner}.", heard=heard)
        await self._tell_about(contact, which, "can't make", reason)
        return "declined with a reason"

    async def _tell_about(self, contact: dict, which: list[dict], verb: str, reason: str) -> None:
        """Tell the owner and each board's admin about a member who is late or can't come."""
        name = contact["display_name"]
        for m in which:
            line = f"{name} {verb} {m['title']} ({clock(minutes_of(m['start']))})" + (f": {reason}" if reason else ".")
            await self.channels.notify_owner(f"{name} {verb} {m['title']}", (f"{reason}\n" if reason else "") + f"{m['board_name']} · {m['when']}")
            if not m["board_id"]:
                continue
            for p in boards.people(self.store, m["board_id"]):
                if p["kind"] == "team" and p["role"] == "admin" and p["contact_id"] != contact["id"] and p.get("reachable"):
                    await self.channels.send_to_contact(p["contact_id"], line)

    # ================================================================== reminders, and after the meeting
    async def remind(self) -> list[str]:
        settings, now = self._settings(), self._now()
        ahead = int(settings.get("team_reminder_minutes") or 15)
        out = []
        for m in boards.meetings(self.store, day=now.date().isoformat(), statuses=("booked",)):
            if m["reminded_at"] or not m["start"]:
                continue
            left = minutes_of(m["start"]) - (now.hour * 60 + now.minute)
            if not 0 < left <= ahead:
                continue
            boards.update_meeting(self.store, m["id"], reminded_at=time.time())
            for a in m["attendees"]:
                cid = a.get("contact_id")
                if a.get("kind") == "team" and cid and (m["rsvps"].get(cid) or {}).get("answer") != "no":
                    await self.channels.send_to_contact(cid, text_of(settings, "reminder", meeting=m["title"], time=clock(minutes_of(m["start"])),
                                                                     minutes=left, link=f"\nJoin: {m['meet_link']}" if m["meet_link"] else ""))
            out.append(m["title"])
        return out

    async def close(self) -> list[str]:
        """Twenty minutes after a booked meeting ends: log it on the board and ask the board's admin how it went."""
        settings, now = self._settings(), self._now()
        out = []
        for m in boards.meetings(self.store, end_day=now.date().isoformat(), statuses=("booked",)):
            if not m["start"]:
                continue
            ended = datetime.fromisoformat(f"{m['day']}T{m['start']}").replace(tzinfo=now.tzinfo) + timedelta(minutes=m["minutes"] + 20)
            if now < ended:
                continue
            boards.update_meeting(self.store, m["id"], status="done")
            names = {a.get("contact_id"): a["name"] for a in m["attendees"]}
            absent = [f"{names.get(cid, 'someone')} ({r['reason'] or 'no reason given'})" for cid, r in m["rsvps"].items() if r["answer"] == "no"]
            if m["board_id"]:
                boards.add_entry(self.store, m["board_id"], f"Meeting held: {m['title']} ({m['when']}, {m['minutes']} min)."
                                 + (f" Couldn't join: {'; '.join(absent)}." if absent else ""), kind="meeting", author="Donna",
                                 source="donna", meeting_id=m["id"])
                admin = next((p for p in boards.people(self.store, m["board_id"]) if p["kind"] == "team" and p["role"] in ("admin", "lead")
                              and p.get("reachable") and (m["rsvps"].get(p["contact_id"]) or {}).get("answer") != "no"), None)
                if admin and (datetime.now(now.tzinfo) - ended) < timedelta(hours=3):
                    sent = await self.channels.send_to_contact(admin["contact_id"], text_of(settings, "debrief", meeting=m["title"], board=m["board_name"]))
                    if sent["ok"]:
                        self._ask(admin["contact_id"], "update", m["board_id"])
            out.append(m["title"])
        return out

    # ================================================================== Donna's suggestions
    async def suggest(self, board_id: str, use_model: bool = True) -> list[dict]:
        """Up to three next steps for a board: the ones anyone can check, then (one model call) what the log implies."""
        board = boards.need(self.store, board_id)
        found = boards.rule_suggestions(self.store, board)
        settings = self._settings()
        if use_model and len(found) < 3 and not llm.problem(settings):
            prompt = [
                {"role": "system", "content": "You help a freelancer run a client project. From the board below, propose at most "
                 "two concrete next steps. One per line, exactly: action | step | reason. action is meeting, item or note. The "
                 "reason must cite something in the board (a date, an entry, an open item). No other text. If nothing is needed, "
                 "reply NONE."},
                {"role": "user", "content": boards.digest(self.store, board, entries_limit=12, brief=tuple(boards.BRIEF))[:5000]},
            ]
            try:
                reply = await llm.complete_with(settings, prompt)
            except llm.LLMError as e:
                log.info("Suggestions skipped for %s: %s", board["name"], e)
                reply = ""
            for line in reply.splitlines():
                parts = [p.strip(" -•*") for p in line.split("|")]
                if len(parts) == 3 and parts[0].lower() in ("meeting", "item", "note") and parts[1]:
                    found.append({"action": parts[0].lower(), "text": parts[1], "reason": parts[2]})
        return boards.replace_suggestions(self.store, board_id, found)

    # ================================================================== a team member's message
    async def inbound(self, conv: dict, contact: dict, msg, text: str) -> str | None:
        """Called for every message from a contact before anything else. Returns what was done, or None when the
        message isn't for the team loop (it then goes on to Donna as usual)."""
        cid = contact["id"]
        if not self.store.row("SELECT 1 FROM team_members WHERE contact_id=?", (cid,)):
            return None
        settings = self._settings()
        vote = msg.message_type == "choice"
        selected = [str(s) for s in (msg.metadata or {}).get("selected") or ([msg.text] if vote else [])]
        raw = (msg.text or text or "").strip()
        today = boards.today(settings).isoformat()

        # 0. a slash command (Telegram's menu): answered in code
        if not vote and (m := _CMD.match(raw)):
            if done := await self._command(conv, contact, m.group(1).lower(), (m.group(2) or "").strip(), raw):
                return done

        # 1. the night check-in: ticked bands, typed times, or the numbers of the text menu
        asked = self._open_checkin(cid)
        if vote and (slots := boards.bands_from_votes(selected)) is not None:
            day = asked["day"] if asked else (boards.today(settings) + timedelta(days=1)).isoformat()
            return await self._availability_answer(conv, contact, day, slots, ", ".join(selected))
        prompt = self._prompt(cid)
        if asked and not vote and not prompt:
            slots = boards.parse_times(raw)
            if slots is None and re.fullmatch(r"\s*\d(?:\s*[, &]\s*\d)*\s*", raw):
                picked = [boards.BANDS[int(n) - 1] for n in re.findall(r"\d", raw) if 1 <= int(n) <= len(boards.BANDS)]
                slots = boards.merge([b["slot"] for b in picked if b["slot"]]) if picked else None
            if slots is not None and (not asked["answered_at"] or len(raw) <= 40):
                return await self._availability_answer(conv, contact, asked["day"], slots, raw)

        # 2. "can you join?": the poll, or yes / late / no in words
        if vote and (i := self._pick("", [r["label"] for r in RSVP], selected)) is not None:
            return await self._rsvp(conv, contact, today, RSVP[i]["id"], selected[0]) or None
        if prompt and prompt["kind"] == "rsvp" and not vote:
            if m := _NO.match(raw):
                return await self._rsvp(conv, contact, prompt["ref"], "no", raw, reason=raw[m.end():].strip()) or None
            if _YES.match(raw) or re.fullmatch(r"\s*[12]\s*", raw):
                late = bool(_LATE.search(raw)) or raw.strip() == "2"
                return await self._rsvp(conv, contact, prompt["ref"], "late" if late else "yes", raw) or None
            if re.fullmatch(r"\s*3\s*", raw):
                return await self._rsvp(conv, contact, prompt["ref"], "no", raw) or None
        if prompt and prompt["kind"] == "reason" and not vote and raw:
            todays = boards.meetings_for(self.store, cid, prompt["ref"])
            if todays:
                return await self._decline(conv, contact, todays, raw[:500], raw)

        # 3. the boards menu
        if not vote and _BOARDS.match(raw):
            return await self._boards_menu(conv, contact, raw)
        if prompt and prompt["kind"] in MENU_KINDS:
            return await self._menu_step(conv, contact, prompt, raw, selected, vote)
        if vote and any(s in [a["label"] for a in ACTIONS] for s in selected):
            await self._say(conv, "That menu has expired. Send *boards* for a new one.", heard=selected[0])
            return "an expired boards menu"
        return None

    # ------------------------------------------------------------------ joining, and the slash commands
    def _where(self, contact_id: str) -> str:
        """The name of the channel Donna writes to this person on ("Telegram")."""
        conv = self.channels.conv_for_contact(contact_id)
        return self.channels.label(conv["channel_id"]) if conv else "chat"

    def commands_for(self, contact_id: str) -> list[tuple[str, str]]:
        """The command menu for this teammate: only what their role allows."""
        mine = roles.rights(self.store, contact_id) or {}
        return [c for c in COMMANDS if not (c[0] == "team" and mine.get("free", "off") == "off")]

    def help_text(self, contact: dict) -> str:
        cid = contact["id"]
        lines = [f"👋 **You are {roles.article(roles.role_of(self.store, cid))} here.** You can {roles.words(self.store, cid)}.", "",
                 *[f"- /{c} · {text}" for c, text in self.commands_for(cid)], "",
                 "Or just write to me in your own words, for example \"not free after 4 tomorrow\"."]
        return "\n".join(lines)

    HELP_BUTTONS = ["🕒 /free", "✅ /tasks", "📅 /today", "📋 /boards"]

    async def welcome(self, conv: dict, contact: dict, kind: str = "member") -> None:
        """Someone joined with their link: say who Donna is and what they may do, and give them their command menu."""
        settings = self._settings()
        if kind == "owner":
            text = (f"👑 **You're the super admin here, {first_name(contact)}.**\n\nEverything you do in the web app works in this "
                    "chat too: boards, tasks, the team's free time, your connections. Nobody else gets that.\n\n"
                    "Tap **/** for your shortcuts, or send /help.")
        else:
            cid = contact["id"]
            text = text_of(settings, "joined", name=first_name(contact), agent=identity.agent_line(settings),
                           role=roles.article(roles.role_of(self.store, cid)), can=roles.words(self.store, cid),
                           owner=identity.owner_name(settings, self.store))
            try:
                await self.channels.adapter(conv["channel_id"]).set_commands(conv["external_chat_id"], self.commands_for(cid))
            except Exception as e:  # noqa: BLE001 - the menu is a convenience; the welcome still goes out
                log.info("Couldn't set the command menu: %s", e)
        self.store.add_message(conv["conversation_id"], "assistant", text)
        await self.channels.send_text(conv, text, author="donna")
        self.store.execute("UPDATE channel_conversations SET introduced_at=? WHERE id=?", (time.time(), conv["id"]))

    async def _command(self, conv: dict, contact: dict, cmd: str, rest: str, heard: str) -> str | None:
        cid, settings = contact["id"], self._settings()
        tomorrow = (boards.today(settings) + timedelta(days=1)).isoformat()
        if cmd in ("start", "help"):
            await self._say(conv, self.help_text(contact), heard=heard, options=self.HELP_BUTTONS)
            return "help"
        if cmd == "boards":
            return await self._boards_menu(conv, contact, heard)
        if cmd == "free":
            day = boards.parse_day(rest, settings) or tomorrow
            slots = boards.parse_times(rest) if rest else None
            if slots is not None:
                return await self._availability_answer(conv, contact, day, slots, heard, confirm=True)
            self.store.add_message(conv["conversation_id"], "user", heard)
            await self._poll(conv, f"When are you free on {day_label(day)}? Tick all that fit, or type times like 7 – 9 pm.",
                             [b["label"] for b in boards.BANDS], multi=True)
            boards.mark_asked(self.store, cid, day)
            return "asked when they are free"
        if cmd == "team":
            mine = roles.rights(self.store, cid)
            if mine["free"] == "off":
                await self._say(conv, "Your role doesn't include seeing when other people are free.", heard=heard)
                return "team: not allowed"
            day = boards.parse_day(rest, settings) or tomorrow
            rows = boards.team_day(self.store, day)
            if mine["free"] == "boards":
                on = {p["contact_id"] for b in roles.boards_of(self.store, cid) for p in boards.people(self.store, b["id"])} | {cid}
                rows = [t for t in rows if t["contact_id"] in on]
            await self._say(conv, f"👥 **Free on {day_label(day)}**\n" + "\n".join(f"- **{t['name']}**: {t['text']}" for t in rows), heard=heard)
            return f"team availability for {day}"
        if cmd == "tasks":
            lines = [f"- {i['text']} ({b['name']}" + (f" · due **{day_label(i['due'])}**" if i["due"] else "") + ")"
                     for b in roles.boards_of(self.store, cid) for i in boards.items(self.store, b["id"])
                     if not i["done"] and i["assignee"] == cid]
            await self._say(conv, "✅ **Your open tasks**\n" + "\n".join(lines[:25]) if lines else "You have no open tasks. 🎉", heard=heard)
            return "their tasks"
        if cmd == "today":
            today = boards.today(settings).isoformat()
            ms = boards.meetings_for(self.store, cid, today, statuses=("booked", "suggested"))
            await self._say(conv, "📅 **Today's meetings**\n" + "\n".join(
                f"- **{m['when']}** · {m['title']}" + (f"\n  Join: {m['meet_link']}" if m["meet_link"] else "" if m["status"] == "booked" else " (not confirmed)")
                for m in ms) if ms else "No meetings today.", heard=heard)
            return "today's meetings"
        return None

    # ------------------------------------------------------------------ boards in their chat
    async def _boards_menu(self, conv: dict, contact: dict, heard: str) -> str:
        mine = roles.boards_of(self.store, contact["id"])
        self.store.add_message(conv["conversation_id"], "user", heard)
        if not mine:
            await self._say(conv, f"You aren't on any client board yet. {identity.owner_name(self._settings(), self.store)} can add you.")
            return "boards menu: not on any board"
        if len(mine) == 1:
            return await self._actions_menu(conv, contact, mine[0])
        await self._poll(conv, "Which client board?", [b["name"][:100] for b in mine[:12]])
        self._ask(contact["id"], "board")
        return "boards menu"

    def _allowed(self, contact_id: str, role: str) -> list[dict]:
        """The menu for this person on a board where their board role is `role` (donna/roles.py decides)."""
        return [a for a in ACTIONS if roles.can(self.store, contact_id, role, a["can"])]

    def _books(self, contact_id: str, role: str) -> bool:
        """Whether this person's meeting is booked straight away instead of waiting for the owner."""
        return roles.can(self.store, contact_id, role, "book") and bool(self._settings().get("board_admins_book", True))

    async def _actions_menu(self, conv: dict, contact: dict, board: dict) -> str:
        role = roles.board_role(self.store, board["id"], contact["id"]) or "member"
        await self._poll(conv, f"{board['name']} · what do you need?"[:255], [a["label"] for a in self._allowed(contact["id"], role)])
        self._ask(contact["id"], "action", board["id"])
        return f"boards menu for {board['name']}"

    async def _menu_step(self, conv: dict, contact: dict, prompt: dict, raw: str, selected: list[str], vote: bool) -> str | None:
        cid, settings = contact["id"], self._settings()
        heard = selected[0] if vote and selected else raw
        owner = identity.owner_name(settings, self.store)
        if prompt["kind"] == "board":
            mine = roles.boards_of(self.store, cid)[:12]
            i = self._pick(raw, [b["name"][:100] for b in mine], selected)
            if i is None:
                return None
            self.store.add_message(conv["conversation_id"], "user", heard)
            return await self._actions_menu(conv, contact, mine[i])
        board = boards.get(self.store, prompt["ref"])
        role = roles.board_role(self.store, prompt["ref"], cid) if board else None
        if not board or not role:  # removed from the board, or the board is gone
            self._clear(cid)
            return None
        if prompt["kind"] == "update":
            if vote or len(raw) < 3:
                return None
            boards.add_entry(self.store, board["id"], raw, author=contact["display_name"], source="whatsapp")
            self._clear(cid)
            await self._say(conv, f"Added to {board['name']}'s progress.", heard=raw)
            await self.channels.notify_owner(f"{contact['display_name']} updated {board['name']}", raw[:400], chat=False)
            return f"logged an update on {board['name']}"
        if prompt["kind"] == "meet":
            if vote or len(raw) < 2:
                return None
            return await self._meeting_request(conv, contact, board, raw)
        if prompt["kind"] == "addmember":
            if "add_member" not in {a["id"] for a in self._allowed(cid, role)}:
                return None
            others = [m for m in boards.members(self.store) if board["id"] not in m["boards"]][:12]
            i = self._pick(raw, [m["name"][:100] for m in others], selected)
            if i is None:
                return None
            boards.add_team_person(self.store, board["id"], others[i]["contact_id"], by=contact["display_name"])
            self._clear(cid)
            invited = await self.invite(board["id"], others[i]["contact_id"], by=contact["display_name"])
            await self._say(conv, f"{others[i]['name']} is now on {board['name']} as a member. "
                                  + ("I've told them." if invited["ok"] else f"I couldn't tell them: {invited['message']}"), heard=heard)
            await self.channels.notify_owner(f"{contact['display_name']} added {others[i]['name']} to {board['name']}", "", chat=False)
            return f"added {others[i]['name']} to {board['name']}"
        if prompt["kind"] == "task":      # "Send the quote, for Sneha, by Friday"
            if vote or len(raw) < 3 or "add_task" not in {a["id"] for a in self._allowed(cid, role)}:
                return None
            # Only "for <name>" / "assign to <name>" and "by <day>" are read out of the sentence; the rest is the task.
            words, who, due = raw, None, ""
            for p in [p for p in boards.people(self.store, board["id"]) if p["kind"] == "team"]:
                name = "me" if p["contact_id"] == cid else re.escape(first_name(p))
                if m := re.search(rf"[,;]?\s*(?:\b(?:for|assign(?:ed)? to)\s+|@)(?:{name}|{re.escape(first_name(p))})\b(?!['’])", words, re.I):
                    who, words = p, words[:m.start()] + words[m.end():]
                    break
            if m := _DUE.search(words):
                due = boards.parse_day(m.group(1) or m.group(2), settings) or ""
                words = words[:m.start()] + words[m.end():] if due else words
            words = re.sub(r"\s{2,}", " ", words).strip(" ,;:.-")
            item = boards.add_item(self.store, board["id"], words or raw, who["contact_id"] if who else "", due)
            self._clear(cid)
            await self._say(conv, f"Added to {board['name']}: {item['text']}" + (f" · for {who['name']}" if who else "")
                                  + (f" · due {day_label(due)}" if due else ""), heard=raw)
            await self.channels.notify_owner(f"{contact['display_name']} added a task on {board['name']}", item["text"], chat=False)
            return f"added a task on {board['name']}"
        if prompt["kind"] == "taskdone":
            todo = [i for i in roles.visible_tasks(self.store, cid, {"my_role": role}, boards.items(self.store, board["id"])) if not i["done"]][:12]
            i = self._pick(raw, [t["text"][:100] for t in todo], selected)
            if i is None:
                return None
            boards.update_item(self.store, board["id"], todo[i]["id"], {"done": True})
            self._clear(cid)
            await self._say(conv, f"Done: {todo[i]['text']} ({board['name']}).", heard=heard)
            await self.channels.notify_owner(f"{contact['display_name']} finished a task on {board['name']}", todo[i]["text"], chat=False)
            return f"ticked off a task on {board['name']}"
        if prompt["kind"] == "asktime":   # "10 pm", "21:30" or "off"
            if vote or "daily_ask" not in {a["id"] for a in self._allowed(cid, role)}:
                return None
            at = evening_time(raw)
            if at is None:
                return None
            boards.update(self.store, board["id"], {"ask_time": at}, author=contact["display_name"])
            self._clear(cid)
            await self._say(conv, (f"From now on I'll ask everyone on {board['name']} at {clock(minutes_of(at))} when they are free the next "
                                   "day, and send you each answer." if at else f"I've stopped the evening ask for {board['name']}."), heard=raw)
            await self.channels.notify_owner(f"{contact['display_name']} " + (f"set {board['name']}'s evening ask to {clock(minutes_of(at))}" if at
                                             else f"switched off {board['name']}'s evening ask"),
                                             "Every evening I'll ask that board's team when they are free the next day. You can change it on "
                                             "the board, under People." if at else "")
            return f"evening ask for {board['name']}: {at or 'off'}"
        # kind == "action"
        allowed = self._allowed(cid, role)
        i = self._pick(raw, [a["label"] for a in allowed], selected)
        if i is None:
            return None
        action = allowed[i]["id"]
        self._clear(cid)
        today = boards.today(settings).isoformat()
        if action == "status":
            mine = roles.rights(self.store, cid, role)
            await self._say(conv, boards.digest(self.store, board, only_for="" if mine["tasks"] == "board" else cid), heard=heard)
        elif action == "recent":
            recent = boards.entries(self.store, board["id"], 6)
            await self._say(conv, f"*{board['name']}* · recent progress\n" + ("\n".join(
                f"• {datetime.fromtimestamp(e['at']).strftime('%d %b')} · {e['author'] or 'Donna'}: {e['text'][:220]}" for e in recent)
                or "Nothing logged yet."), heard=heard)
        elif action == "upcoming":
            ms = boards.meetings(self.store, board_id=board["id"], start_day=today, statuses=("booked", "suggested"))[:6]
            await self._say(conv, f"*{board['name']}* · upcoming\n" + ("\n".join(
                f"• {m['when']} · {m['title']}" + (f"\n  Join: {m['meet_link']}" if m["meet_link"] else "" if m["status"] == "booked" else " (not confirmed)")
                for m in ms) or "Nothing is planned."), heard=heard)
        elif action == "members":
            await self._say(conv, f"*{board['name']}* · people\n" + "\n".join(
                f"• {p['name']} · {p['role_label']}" for p in boards.people(self.store, board["id"])), heard=heard)
        elif action == "availability":
            day = (boards.today(settings) + timedelta(days=1)).isoformat()
            on_board = {p["contact_id"] for p in boards.people(self.store, board["id"]) if p["kind"] == "team"}
            rows = [t for t in boards.team_day(self.store, day) if t["contact_id"] in on_board]
            await self._say(conv, f"*{board['name']}* · free tomorrow ({day_label(day)})\n" + "\n".join(
                f"• {t['name']}: {t['text']}" for t in rows), heard=heard)
        elif action == "log":
            self._ask(cid, "update", board["id"])
            await self._say(conv, f"Send the update for {board['name']} in one message.", heard=heard)
        elif action == "add_task":
            self._ask(cid, "task", board["id"])
            await self._say(conv, f"Send the task for {board['name']} in one message. You can add who it's for and a day, "
                                  "for example: \"Send the quotation, for Sneha, by Friday\".", heard=heard)
        elif action == "task_done":
            todo = [i for i in roles.visible_tasks(self.store, cid, {"my_role": role}, boards.items(self.store, board["id"])) if not i["done"]][:12]
            if not todo:
                await self._say(conv, f"{board['name']} has no open tasks.", heard=heard)
            else:
                self.store.add_message(conv["conversation_id"], "user", heard)
                await self._poll(conv, f"Which task on {board['name']} is done?"[:255], [t["text"][:100] for t in todo])
                self._ask(cid, "taskdone", board["id"])
        elif action == "ask":
            res = await self.ask_board(board["id"], skip=cid)
            said = [f"Asked {', '.join(res['asked'])} when they're free tomorrow ({day_label(res['day'])}). I'll send you each answer."] if res["asked"] else []
            said += [f"Already answered: {', '.join(res['answered'])}."] if res["answered"] else []
            said += [f"Couldn't reach {', '.join(res['skipped'])}."] if res["skipped"] else []
            await self._say(conv, " ".join(said) or f"Nobody on {board['name']} to ask yet.", heard=heard)
        elif action == "daily_ask":
            self._ask(cid, "asktime", board["id"])
            now_at = f"It is set to {clock(minutes_of(board['ask_time']))} now. " if board.get("ask_time") else ""
            await self._say(conv, f"{now_at}At what time should I ask everyone on {board['name']} each evening when they are free the "
                                  "next day? For example \"10 pm\". Send \"off\" to stop.", heard=heard)
        elif action == "schedule":
            self._ask(cid, "meet", board["id"])
            ending = "book it." if self._books(cid, role) else f"ask {owner} to confirm."
            await self._say(conv, f"When, and what about? For example: \"tomorrow, 30 min, quote review\". I'll find a time when "
                                  f"everyone on {board['name']} is free and {ending}", heard=heard)
        elif action == "add_member":
            others = [m for m in boards.members(self.store) if board["id"] not in m["boards"]][:12]
            if not others:
                await self._say(conv, f"Everyone on the team is already on {board['name']}. {owner} can create a new team member.", heard=heard)
            else:
                self.store.add_message(conv["conversation_id"], "user", heard)
                await self._poll(conv, f"Add who to {board['name']}?"[:255], [m["name"][:100] for m in others])
                self._ask(cid, "addmember", board["id"])
        return f"{action} for {board['name']}"

    async def _meeting_request(self, conv: dict, contact: dict, board: dict, raw: str) -> str:
        settings = self._settings()
        owner = identity.owner_name(settings, self.store)
        day = boards.parse_day(raw, settings) or (boards.today(settings) + timedelta(days=1)).isoformat()
        minutes = 30
        if m := re.search(r"(\d{1,3})\s*(?:min|mins|minutes|m)\b", raw, re.I):
            minutes = int(m.group(1))
        elif m := re.search(r"(\d(?:\.\d)?)\s*(?:h|hr|hrs|hour|hours)\b", raw, re.I):
            minutes = int(float(m.group(1)) * 60)
        start = ""
        if m := re.search(r"\bat\s+(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?\b", raw, re.I):
            minute = boards._minute(m.group(1), m.group(2), m.group(3))
            start = boards.hhmm(minute) if minute is not None else ""
        title = re.sub(r"\b(today|tonight|tomorrow|tmrw|day after tomorrow|mon|tue|wed|thu|fri|sat|sun)[a-z]*\b|\bat\s+\d{1,2}([:.]\d{2})?\s*(am|pm)?\b|"
                       r"\d{1,3}\s*(min|mins|minutes|m|h|hr|hrs|hour|hours)\b|\b(for|about|on|re)\b", " ", raw, flags=re.I)
        title = re.sub(r"[\s,;:.-]+", " ", title).strip().capitalize()[:120]
        try:
            res = await self.request_meeting(contact, board, title, day, minutes, start)
        except BoardError as e:
            await self._say(conv, str(e), heard=raw)
            return "a meeting request that didn't parse"
        self._clear(contact["id"])
        m = res["meeting"]
        if res["booked"]:
            self.store.add_message(conv["conversation_id"], "user", raw)
            if not res["told"]:   # attendees already got the link
                await self._say(conv, self._booked_text(m, settings))
            return f"booked a meeting on {board['name']}"
        await self._say(conv, f"Requested: {m['title']} · {res['when']} · {m['minutes']} min. I've asked {owner} to confirm.", heard=raw)
        return f"asked for a meeting on {board['name']}"

    async def request_meeting(self, contact: dict, board: dict, title: str, day: str, minutes: int = 30, start: str = "") -> dict:
        """A team member asks for a meeting on their board (the menu and Donna's board tools both end here). It is
        placed when everyone is free; a board admin's is booked straight away, anyone else's waits for the owner.
        Returns {"meeting", "booked", "when", "told": the asker already got the link}. Raises BoardError."""
        m = boards.create_meeting(self.store, board["id"], title or f"{board['name']} sync", day, minutes, start,
                                  requested_by=contact["display_name"])
        m = await self.place(m["id"])
        role = roles.board_role(self.store, board["id"], contact["id"]) or "member"
        if m["start"] and self._books(contact["id"], role):   # a board admin's meeting doesn't wait for the owner
            res = await self.book(m["id"], actor=f"contact:{contact['id']}")
            if res["ok"]:
                m = res["meeting"]
                await self.channels.notify_owner(f"{contact['display_name']} booked a meeting on {board['name']}",
                                                 f"{m['title']} · {m['when']} · {m['minutes']} min" + (f"\n{m['meet_link']}" if m["meet_link"] else "")
                                                 + f"\nIt is on your calendar. Reply \"cancel M{m['id']}\" to cancel it.")
                return {"meeting": m, "booked": True, "when": m["when"],
                        "told": any(a.get("contact_id") == contact["id"] for a in m["attendees"])}
            m = boards.meeting(self.store, m["id"]) or m   # couldn't book (e.g. Calendar not connected): leave it for the owner
        when = m["when"] if m["start"] else f"{day_label(m['day'])} (no time fits everyone yet)"
        await self.channels.notify_owner(f"{contact['display_name']} asked for a meeting on {board['name']}",
                                         f"M{m['id']} {m['title']} · {when} · {m['minutes']} min\n{m['note']}\n"
                                         f"Reply \"approve M{m['id']}\" to book it, or open the board.")
        return {"meeting": m, "booked": False, "when": when, "told": False}

    # ================================================================== the clock
    def _ran(self, routine: str, day: str, detail: str = "") -> bool:
        """Claim today's run of a routine; False when it already ran."""
        cur = self.store.execute("INSERT OR IGNORE INTO team_runs (routine, day, at, detail) VALUES (?,?,?,?)",
                                 (routine, day, time.time(), detail[:300]))
        return cur.rowcount == 1

    async def run_due(self, now: datetime | None = None) -> list[str]:
        """Run whatever is due right now. Each routine runs once a day, only inside its window, and only while both
        the daily loop and Donna herself ("Donna on") are switched on."""
        settings = self._settings()
        if not settings.get("team_loop_enabled") or not settings.get("messaging_enabled", True):
            return []
        now = now or self._now()
        minute, today, weekday = now.hour * 60 + now.minute, now.date().isoformat(), now.weekday()
        tomorrow = (now.date() + timedelta(days=1)).isoformat()
        asks_tonight = weekday in set(settings.get("team_days") or range(7))
        ran = []

        def due(key: str, window: int) -> bool:
            t = minutes_of(settings.get(key) or "00:00")
            return t <= minute < t + window

        if asks_tonight and due("team_checkin_time", 120) and self._ran("checkin", today):
            await self.checkin(tomorrow); ran.append("checkin")
        if asks_tonight and due("team_nudge_time", 60) and self._ran("nudge", today):
            await self.nudge(tomorrow); ran.append("nudge")
        if asks_tonight and due("team_plan_time", 90) and self._ran("plan", today):
            await self.plan(tomorrow); ran.append("plan")
            if settings.get("board_ai_suggestions", True):
                for b in boards.list_all(self.store):
                    await self.suggest(b["id"], use_model=time.time() - b["updated_at"] < 14 * 86400)
        if due("team_brief_time", 120) and self._ran("brief", today):
            await self.brief(today); ran.append("brief")
        if await self.remind():
            ran.append("remind")
        if await self.close():
            ran.append("close")
        return ran

    async def run(self) -> None:
        while True:
            try:
                await self.run_due()
                await self.run_boards()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - one bad tick must not stop the loop
                log.exception("Team loop tick failed")
            await asyncio.sleep(TICK_SECONDS)

    def overview(self, day: str) -> dict:
        """What the Team page shows for a day."""
        settings = self._settings()
        return {"day": day, "label": day_label(day), "team": boards.team_day(self.store, day),
                "meetings": boards.meetings(self.store, day=day, statuses=("suggested", "booked", "done")),
                "runs": {r["routine"]: r["at"] for r in self.store.rows("SELECT * FROM team_runs WHERE day=?", (boards.today(settings).isoformat(),))},
                "bands": boards.BANDS, "window": [boards.DAY_START, boards.DAY_END]}


service: TeamLoop | None = None   # set by the app; the board tools (tools/board_tools.py) use it
