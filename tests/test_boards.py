"""Client boards and the team's daily loop (donna/boards.py, donna/team_loop.py, donna/boards_api.py).

The loop is code, not the model: the night check-in and its answers, the plan, booking with a Meet link, the
morning brief with "can you join?", reasons, reminders, and a board run from WhatsApp by role."""
import json
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from donna import boards, contacts, llm, team_loop
from test_channels import FakeChannel, contact, count_llm_calls, deliver, fake_llm, hub, incoming, mgr  # noqa: F401

pytestmark = pytest.mark.usefixtures("fake_llm")
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def texts(to):
    return [m.text for m in FakeChannel.sent if m.recipient_id == to]


@pytest.fixture
def team(mgr, store, monkeypatch):
    """Rohan (admin) and Sneha (member) on the board "Kaveri Clinics"; the owner is Yashraj on 999."""
    store.set_settings(timezone="Asia/Kolkata")
    me = contact(store, name="Yashraj", sender="999")
    contacts.set_owner(store, me["id"])
    rohan = contact(store, name="Rohan Kulkarni", sender="201")
    sneha = contact(store, name="Sneha Patil", sender="202")
    boards.create_member(store, rohan["id"], "rohan@example.com", "Backend", {"days": [0, 1, 2, 3, 4], "start": "10:00", "end": "19:00"})
    boards.create_member(store, sneha["id"], "sneha@example.com", "Design")
    b = boards.create(store, "Kaveri Clinics")
    boards.add_team_person(store, b["id"], rohan["id"], "admin")
    boards.add_team_person(store, b["id"], sneha["id"], "member")
    boards.add_client_person(store, b["id"], "Dr. Meera Joshi", "meera@example.com", "+91 98000 00007", "Client owner")
    loop = team_loop.TeamLoop(store, mgr, mgr.hub)
    loop.busy_fn = lambda day: []
    mgr.team = loop
    booked = []

    async def fake_call(hub, tool, args, ctx, store):
        booked.append(args)
        return True, (f"Event created: {args['start_time']}:00+05:30 → {args['end_time']}:00+05:30 | {args['summary']} | ID: ev{len(booked)}\n"
                      "Link: https://calendar.google.com/x\nGoogle Meet: https://meet.google.com/abc-defg-hij")
    monkeypatch.setattr(team_loop, "find_tool", lambda hub, name, settings: object())
    monkeypatch.setattr(team_loop, "call_tool", fake_call)
    loop.board, loop.rohan, loop.sneha, loop.booked = b, rohan["id"], sneha["id"], booked
    return loop


def tomorrow(store):
    return (boards.today(store.settings()) + timedelta(days=1)).isoformat()


def today(store):
    return boards.today(store.settings()).isoformat()


# ------------------------------------------------------------------------------ what people type
@pytest.mark.parametrize("said, slots", [
    ("after 7", [[1140, 1380]]), ("free after 7pm", [[1140, 1380]]), ("7 ke baad", [[1140, 1380]]),
    ("7:30-9 pm", [[1170, 1260]]), ("10-12 and 3-5", [[600, 720], [900, 1020]]), ("10am to 1pm", [[600, 780]]),
    ("11-1", [[660, 780]]), ("9 to 11 am", [[540, 660]]), ("evening", [[1020, 1260]]), ("morning and night", [[540, 720], [1260, 1380]]),
    ("free all day", [[540, 1320]]), ("before 11", [[480, 660]]), ("busy till 6", [[1080, 1380]]),
    ("not free", []), ("no", []), ("busy tomorrow", []), ("on leave", []),
])
def test_free_time_as_people_write_it(said, slots):
    assert boards.parse_times(said) == slots


@pytest.mark.parametrize("said", ["bro did you see the match", "ok", "", "send me the file", "what's the plan?", "x" * 300])
def test_other_messages_are_not_taken_as_availability(said):
    assert boards.parse_times(said) is None


def test_days_as_people_write_them(store):
    store.set_settings(timezone="Asia/Kolkata")
    now = datetime(2026, 12, 9, 21, 0, tzinfo=boards.tz_of(store.settings()))  # a Wednesday
    s = store.settings()
    assert boards.parse_day("tomorrow 30 min", s, now) == "2026-12-10"
    assert boards.parse_day("friday quote review", s, now) == "2026-12-11"
    assert boards.parse_day("next wed", s, now) == "2026-12-16"  # never today's weekday
    assert boards.parse_day("12 dec", s, now) == "2026-12-12" and boards.parse_day("2 jan", s, now) == "2027-01-02"
    assert boards.parse_day("2026-12-01", s, now) is None and boards.parse_day("some time", s, now) is None


# ------------------------------------------------------------------------------ boards, people, pictures
def test_a_board_starts_from_its_template(store):
    b = boards.create(store, "Kaveri Clinics", "freelance", "Clinic management app")
    assert b["stage"] == "Lead" and b["stages"][2] == "Quotation" and b["cover"].startswith("builtin:")
    assert [i["text"] for i in boards.items(store, b["id"])][0] == "Understand the requirement"
    moved = boards.update(store, b["id"], {"stage": "Quotation"})
    assert moved["stage"] == "Quotation" and boards.entries(store, b["id"])[0]["text"] == "Stage: Lead → Quotation"
    with pytest.raises(boards.BoardError):
        boards.update(store, b["id"], {"stage": "Nowhere"})
    with pytest.raises(boards.BoardError):
        boards.create(store, "  ")
    assert boards.find(store, "kaveri")["id"] == b["id"]
    boards.create(store, "Kaveri Labs")
    with pytest.raises(boards.BoardError, match="Several boards"):
        boards.find(store, "kaveri")


def test_only_team_members_join_a_board_and_creating_one_lets_donna_write_first(store):
    b = boards.create(store, "Kaveri Clinics")
    rohan = contacts.create(store, "Rohan")  # a disabled contact
    with pytest.raises(boards.BoardError, match="Create them as a team member first"):
        boards.add_team_person(store, b["id"], rohan["id"])
    m = boards.create_member(store, rohan["id"], "rohan@example.com", "Backend")
    assert m["mode"] == "auto" and contacts.policies(store, rohan["id"])[""]["initiate"] == "on"
    boards.add_team_person(store, b["id"], rohan["id"], "lead")
    with pytest.raises(boards.BoardError, match="already on this board"):
        boards.add_team_person(store, b["id"], rohan["id"])
    with pytest.raises(boards.BoardError, match="email"):
        boards.create_member(store, rohan["id"], "not-an-email")
    me = contacts.create(store, "Yashraj")
    contacts.set_owner(store, me["id"])
    with pytest.raises(boards.BoardError):
        boards.create_member(store, me["id"])
    boards.remove_member(store, rohan["id"])
    assert boards.people(store, b["id"]) == [] and contacts.get(store, rohan["id"])  # off the boards; still a contact


def test_pictures_are_checked_by_their_bytes(store, tmp_path, monkeypatch):
    monkeypatch.setattr(boards, "DIR", tmp_path / "boards")
    b = boards.create(store, "Kaveri Clinics")
    with pytest.raises(boards.BoardError, match="JPEG, PNG or WebP"):
        boards.set_image(store, b["id"], "cover", b"<svg onload=alert(1)>")
    with pytest.raises(boards.BoardError, match="under 6 MB"):
        boards.set_image(store, b["id"], "cover", PNG + b"0" * boards.MAX_IMAGE)
    first = boards.set_image(store, b["id"], "cover", PNG)["cover"]
    assert boards.image_path(first) and boards.image_path("../donna.db") is None and boards.image_path("b_zz.png") is None
    second = boards.set_image(store, b["id"], "cover", b"\xff\xd8\xff" + b"0" * 20)["cover"]
    assert second.endswith(".jpg") and boards.image_path(first) is None  # the old file is removed
    boards.delete(store, b["id"])
    assert boards.image_path(second) is None


def test_built_in_covers_and_pictures_are_kept_by_name(store):
    b = boards.create(store, "Kaveri Clinics")
    assert b["cover"][8:] in boards.ART_COVERS
    b = boards.update(store, b["id"], {"cover": "builtin:topo", "icon": "builtin:em:clinic"})
    assert (b["cover"], b["icon"]) == ("builtin:topo", "builtin:em:clinic")
    b = boards.update(store, b["id"], {"cover": "builtin:nope", "icon": "builtin:<svg onload=x>"})   # unknown names change nothing
    assert (b["cover"], b["icon"]) == ("builtin:topo", "builtin:em:clinic")
    assert boards.update(store, b["id"], {"icon": ""})["icon"] == ""


# ------------------------------------------------------------------------------ tasks on a board
def test_a_task_belongs_to_someone_and_has_a_day(team, store):
    bid = team.board["id"]
    t = boards.add_item(store, bid, "Send the agreement draft", team.sneha, tomorrow(store))
    mine = boards.add_item(store, bid, "Review the quotation", boards.OWNER, today(store))
    rows = {i["id"]: i for i in boards.items(store, bid)}
    assert rows[t["id"]]["assignee_name"] == "Sneha Patil" and rows[t["id"]]["due"] == tomorrow(store)
    assert rows[mine["id"]]["assignee_name"] == "You"
    assert [i["id"] for i in boards.items(store, bid)][:2] == [mine["id"], t["id"]]   # by the day they are due; no date last
    outsider = contact(store, name="Aditya Rane", sender="203")
    with pytest.raises(boards.BoardError, match="on this board"):
        boards.add_item(store, bid, "Doctor list screen", outsider["id"])
    with pytest.raises(boards.BoardError, match="YYYY-MM-DD"):
        boards.add_item(store, bid, "Doctor list screen", "", "next week")
    boards.update_item(store, bid, t["id"], {"assignee": team.rohan, "due": "", "done": True})
    row = next(i for i in boards.items(store, bid) if i["id"] == t["id"])
    assert (row["assignee_name"], row["due"], row["done"]) == ("Rohan Kulkarni", "", 1)
    with pytest.raises(boards.BoardError):
        boards.update_item(store, bid, 99999, {"done": True})
    assert "Review the quotation (You, due " in boards.digest(store, boards.get(store, bid))
    rohan_row = next(p for p in boards.people(store, bid) if p["contact_id"] == team.rohan)
    boards.remove_person(store, bid, rohan_row["id"])   # he leaves the board: the task stays, with nobody on it
    assert next(i for i in boards.items(store, bid) if i["id"] == t["id"])["assignee"] == ""


async def test_adding_a_board_task_from_chat(team, store, monkeypatch):
    from tools import board_tools
    monkeypatch.setattr(team_loop, "service", team)
    add = getattr(board_tools.add_board_task, "fn", board_tools.add_board_task)
    out = await add("kaveri", "Confirm clinic timings", "rohan", "tomorrow")
    assert out.startswith("Added to Kaveri Clinics: Confirm clinic timings · for Rohan Kulkarni · due ")
    item = boards.items(store, team.board["id"])[0]
    assert (item["assignee"], item["due"]) == (team.rohan, tomorrow(store))
    assert "for you" in await add("kaveri", "Plan the payment phase", "me")
    assert (await add("kaveri", "Doctor list screen", "Aditya")).startswith("Error: couldn't tell who")
    assert (await add("kaveri", "Doctor list screen", "", "someday")).startswith("Error: due must be")


# ------------------------------------------------------------------------------ finding a time
def test_the_time_comes_from_what_people_answered(team, store):
    day = tomorrow(store)
    boards.set_availability(store, team.rohan, day, [[1140, 1320]])            # 7 – 10 pm
    boards.set_availability(store, team.sneha, day, [[540, 720], [1200, 1320]])  # morning, 8 – 10 pm
    att = boards.default_attendees(store, team.board["id"])
    assert boards.find_slot(store, day, 30, att)["start"] == "20:00"
    assert boards.find_slot(store, day, 30, att, owner_busy=[[1200, 1260]])["start"] == "21:00"  # your calendar counts
    m = boards.create_meeting(store, team.board["id"], "Sprint review", day, 60, "21:00")
    assert boards.find_slot(store, day, 30, att, owner_busy=[[1200, 1260]])["start"] == ""       # the hour is taken
    assert boards.find_slot(store, day, 30, att, owner_busy=[[1200, 1260]], skip_meeting=m["id"])["start"] == "21:00"
    none = boards.find_slot(store, day, 180, att)
    assert none["start"] == "" and "Rohan Kulkarni: 7 pm – 10 pm" in none["note"]


def test_someone_who_did_not_answer_counts_by_job_hours_and_is_flagged(team, store):
    day = "2026-12-14"  # a Monday: Rohan works 10 – 7
    boards.set_availability(store, team.sneha, day, [[540, 1320]])
    slot = boards.find_slot(store, day, 30, boards.default_attendees(store, team.board["id"]))
    assert slot["start"] == "09:00" and slot["unconfirmed"] == ["Rohan Kulkarni"] and "hasn't answered" in slot["note"]
    boards.set_availability(store, team.rohan, day, [])  # he said: not free
    assert boards.find_slot(store, day, 30, boards.default_attendees(store, team.board["id"]))["start"] == ""


# ------------------------------------------------------------------------------ the night check-in
async def test_checkin_asks_each_member_once_and_introduces_donna_first(team, store, monkeypatch):
    calls = count_llm_calls(monkeypatch)
    day = tomorrow(store)
    out = await team.checkin()
    assert out["asked"] == ["Rohan Kulkarni", "Sneha Patil"] and out["skipped"] == []
    first, poll = texts("201")
    assert first.startswith("Hello Rohan Kulkarni! I'm Donna, the AI agent for Yashraj's team.\n\nHi Rohan, when are you free tomorrow")
    assert "🌆 Evening (5 – 9 pm)" in poll and "Reply with the numbers." in poll
    assert (await team.checkin())["asked"] == [] and len(texts("201")) == 2  # not asked twice
    assert boards.availability(store, team.rohan, day)["asked_at"] and calls == []  # no model call


async def test_checkin_skips_people_donna_cannot_reach(team, store):
    contacts.update(store, team.sneha, {"paused": True})
    nobody = contacts.create(store, "Arjun", mode="auto")  # no WhatsApp identity
    boards.create_member(store, nobody["id"])
    out = await team.checkin()
    assert out["asked"] == ["Rohan Kulkarni"] and len(out["skipped"]) == 2 and texts("202") == []
    boards.update_member(store, team.rohan, {"checkin": False})
    assert (await team.checkin(day="2026-12-20"))["asked"] == []  # switched off for him


async def test_typed_times_are_recorded_and_thanked_once(team, store, monkeypatch):
    calls = count_llm_calls(monkeypatch)
    day = tomorrow(store)
    await team.checkin()
    await deliver(mgr_of(team), incoming("after 7", sender="201", name="Rohan"))
    assert boards.availability(store, team.rohan, day)["slots"] == [[1140, 1380]]
    assert texts("201")[-1] == f"Thanks Rohan. Noted for {boards.day_label(day)}: 7 pm – 11 pm."
    await deliver(mgr_of(team), incoming("actually 8-10 pm", sender="201", name="Rohan"))
    assert boards.availability(store, team.rohan, day)["slots"] == [[1200, 1320]] and len(texts("201")) == 3  # updated, no second thanks
    assert calls == []
    await deliver(mgr_of(team), incoming("By the way, could you check tomorrow's weather in the evening for me please?", sender="201", name="Rohan"))
    assert boards.availability(store, team.rohan, day)["slots"] == [[1200, 1320]] and len(calls) >= 1  # a normal message: Donna answers


def mgr_of(team):
    return team.channels


async def test_poll_ticks_are_recorded_together(team, store):
    day = tomorrow(store)
    await team.checkin()
    vote = incoming("🌅 Morning (9 am – 12 pm)", sender="202", name="Sneha", mtype="choice")
    vote.metadata = {"selected": ["🌅 Morning (9 am – 12 pm)", "🌆 Evening (5 – 9 pm)"]}
    await deliver(mgr_of(team), vote)
    assert boards.availability(store, team.sneha, day)["slots"] == [[540, 720], [1020, 1260]]
    none = incoming("🚫 Not free tomorrow", sender="202", name="Sneha", mtype="choice")
    await deliver(mgr_of(team), none)
    a = boards.availability(store, team.sneha, day)
    assert a["slots"] == [] and a["answered_at"] and sum("Thanks Sneha" in t for t in texts("202")) == 1
    await deliver(mgr_of(team), incoming("1 3", sender="201", name="Rohan"))  # the numbered menu, where there are no polls
    assert boards.availability(store, team.rohan, day)["slots"] == [[540, 720], [1020, 1260]]


async def test_someone_outside_the_team_is_never_treated_as_answering(team, store, monkeypatch):
    calls = count_llm_calls(monkeypatch)
    contact(store, name="Rahul", sender="111")
    await team.checkin()
    await deliver(mgr_of(team), incoming("after 7", sender="111"))
    assert len(calls) == 1 and not store.rows("SELECT * FROM team_availability WHERE answered_at IS NOT NULL")


async def test_one_nudge_for_whoever_has_not_answered(team, store):
    day = tomorrow(store)
    await team.checkin()
    await deliver(mgr_of(team), incoming("not free", sender="202", name="Sneha"))
    assert (await team.nudge())["nudged"] == ["Rohan Kulkarni"]
    assert "a quick reminder" in texts("201")[-1] and (await team.nudge())["nudged"] == []
    assert boards.team_day(store, day)[1]["text"] == "not free" and not boards.team_day(store, day)[0]["answered"]


# ------------------------------------------------------------------------------ the plan and booking
async def test_the_plan_places_meetings_and_asks_the_owner(team, store):
    day = tomorrow(store)
    boards.set_availability(store, team.rohan, day, [[1140, 1320]])
    boards.set_availability(store, team.sneha, day, [[1200, 1320]])
    m = boards.create_meeting(store, team.board["id"], "Sprint review", day, 30)
    out = await team.plan()
    assert out["meetings"][0]["start"] == "20:00" and f"M{m['id']} Sprint review (Kaveri Clinics) · 8 pm, 30 min" in out["text"]
    assert "approve plan" in texts("999")[-1] and team.booked == []  # nothing is booked without the owner


async def test_approving_books_with_meet_and_tells_the_team(team, store):
    day = tomorrow(store)
    boards.set_availability(store, team.rohan, day, [[1140, 1320]])
    boards.set_availability(store, team.sneha, day, [[1200, 1320]])
    m = boards.create_meeting(store, team.board["id"], "Sprint review", day, 30,
                              attendees=boards.default_attendees(store, team.board["id"], with_client=True))
    await deliver(mgr_of(team), incoming("approve plan", sender="999", name="Yashraj"))
    args = team.booked[0]
    assert args["start_time"] == f"{day}T20:00" and args["end_time"] == f"{day}T20:30" and args["add_meet"] is True
    assert args["attendees"] == "meera@example.com,rohan@example.com,sneha@example.com"  # Google emails the invites
    got = boards.meeting(store, m["id"])
    assert got["status"] == "booked" and got["meet_link"] == "https://meet.google.com/abc-defg-hij" and got["event_id"] == "ev1"
    for who in ("201", "202"):
        assert "📅 Sprint review · Kaveri Clinics" in texts(who)[-1] and "Join: https://meet.google.com/abc-defg-hij" in texts(who)[-1]
    assert "Booked Sprint review" in texts("999")[-1]
    assert (await team.book(m["id"]))["message"].startswith("Sprint review is already booked") and len(team.booked) == 1


async def test_booking_fails_cleanly(team, store, monkeypatch):
    day = tomorrow(store)
    boards.set_availability(store, team.rohan, day, [])
    m = boards.create_meeting(store, team.board["id"], "Sprint review", day, 30)
    res = await team.book(m["id"])
    assert not res["ok"] and "No 30-minute slot" in res["message"] and team.booked == []
    past = boards.create_meeting(store, team.board["id"], "Old", (boards.today(store.settings()) - timedelta(days=1)).isoformat(), 30, "10:00")
    assert "already passed" in (await team.book(past["id"]))["message"]
    monkeypatch.setattr(team_loop, "find_tool", lambda hub, name, settings: None)
    ok = boards.create_meeting(store, team.board["id"], "Later", day, 30, "08:00", attendees=[{"kind": "owner", "name": "You"}])
    res = await team.book(ok["id"])
    assert not res["ok"] and "Google Calendar isn't connected" in res["message"] and boards.meeting(store, ok["id"])["status"] == "suggested"


# ------------------------------------------------------------------------------ the morning brief
async def booked_today(team, store, title="Sprint review", start=None, minutes=30):
    now = datetime.now(boards.tz_of(store.settings()))
    start = start or boards.hhmm(min(now.hour * 60 + now.minute + 120, 1430))
    m = boards.create_meeting(store, team.board["id"], title, today(store), minutes, start)
    return boards.update_meeting(store, m["id"], status="booked", meet_link="https://meet.google.com/abc-defg-hij", event_id="ev9")


async def test_brief_lists_the_meetings_with_the_meet_link_and_asks(team, store, monkeypatch):
    calls = count_llm_calls(monkeypatch)
    m = await booked_today(team, store)
    out = await team.brief()
    assert out["sent"] == ["Rohan Kulkarni", "Sneha Patil"]
    brief, poll = texts("202")[-2:]
    assert "Good morning Sneha. Today's meetings:" in brief and "Sprint review (Kaveri Clinics) · 30 min" in brief
    assert "  Join: https://meet.google.com/abc-defg-hij" in brief
    assert poll.startswith("Can you join?") and "❌ Can't make it" in poll
    await deliver(mgr_of(team), incoming("yes", sender="202", name="Sneha"))
    assert boards.meeting(store, m["id"])["rsvps"][team.sneha]["answer"] == "yes" and texts("202")[-1] == "Great, see you there."
    assert calls == []
    FakeChannel.sent.clear()
    assert (await team.brief(day="2026-12-25"))["sent"] == [] and FakeChannel.sent == []  # nothing that day: nobody is messaged


async def test_a_no_gets_the_reason_and_the_owner_and_admin_are_told(team, store):
    m = await booked_today(team, store)
    await team.brief()
    vote = incoming("❌ Can't make it", sender="202", name="Sneha", mtype="choice")
    await deliver(mgr_of(team), vote)
    assert "What's the reason?" in texts("202")[-1] and boards.meeting(store, m["id"])["rsvps"][team.sneha]["answer"] == "no"
    await deliver(mgr_of(team), incoming("Client workshop runs till 9", sender="202", name="Sneha"))
    r = boards.meeting(store, m["id"])["rsvps"][team.sneha]
    assert r == {"answer": "no", "reason": "Client workshop runs till 9"} and texts("202")[-1] == "Thanks, I've told Yashraj."
    assert "Sneha Patil can't make Sprint review" in texts("999")[-1] and "Client workshop runs till 9" in texts("999")[-1]
    assert "Sneha Patil can't make Sprint review" in texts("201")[-1]  # Rohan is the board's admin


async def test_no_with_the_reason_in_one_message_and_late(team, store):
    m = await booked_today(team, store)
    await team.brief()
    await deliver(mgr_of(team), incoming("No, I have a client call at that time", sender="201", name="Rohan"))
    assert boards.meeting(store, m["id"])["rsvps"][team.rohan] == {"answer": "no", "reason": "I have a client call at that time"}
    await deliver(mgr_of(team), incoming("yes but I'll be late", sender="202", name="Sneha"))
    assert boards.meeting(store, m["id"])["rsvps"][team.sneha]["answer"] == "late"


async def test_two_meetings_ask_which_one(team, store):
    a = await booked_today(team, store, "Standup", "23:10", 10)
    b = await booked_today(team, store, "Sprint review", "23:30", 20)
    await team.brief()
    assert texts("202")[-1].startswith("Can you join all of them?")
    await deliver(mgr_of(team), incoming("no", sender="202", name="Sneha"))
    assert "Which one can't you make" in texts("202")[-1]
    await deliver(mgr_of(team), incoming("2 doctor's appointment", sender="202", name="Sneha"))
    assert boards.meeting(store, b["id"])["rsvps"][team.sneha] == {"answer": "no", "reason": "doctor's appointment"}
    assert boards.meeting(store, a["id"])["rsvps"][team.sneha]["answer"] == "yes"


async def test_reminder_goes_once_and_not_to_someone_who_declined(team, store, monkeypatch):
    now = datetime.now(boards.tz_of(store.settings())).replace(hour=19, minute=20)
    monkeypatch.setattr(team, "_now", lambda: now)
    m = await booked_today(team, store, start="19:30")
    boards.set_rsvp(store, m["id"], team.sneha, "no", "away")
    assert await team.remind() == ["Sprint review"]
    assert "⏰ Sprint review starts at 7:30 pm, in 10 minutes.\nJoin: https://meet.google.com/abc-defg-hij" in texts("201")[-1]
    assert texts("202") == [] and await team.remind() == []


async def test_after_the_meeting_it_is_logged_and_the_admin_is_asked_how_it_went(team, store, monkeypatch):
    m = await booked_today(team, store, start="18:00")
    boards.set_rsvp(store, m["id"], team.sneha, "no", "client workshop")
    now = datetime.now(boards.tz_of(store.settings())).replace(hour=18, minute=55)
    monkeypatch.setattr(team, "_now", lambda: now)
    monkeypatch.setattr(team_loop, "datetime", type("D", (datetime,), {"now": classmethod(lambda cls, tz=None: now)}))
    assert await team.close() == ["Sprint review"] and boards.meeting(store, m["id"])["status"] == "done"
    entry = boards.entries(store, team.board["id"])[0]
    assert entry["kind"] == "meeting" and "Couldn't join: Sneha Patil (client workshop)" in entry["text"]
    assert 'How did "Sprint review" go?' in texts("201")[-1]
    await deliver(mgr_of(team), incoming("Client approved the dashboard; billing screens next week.", sender="201", name="Rohan"))
    latest = boards.entries(store, team.board["id"])[0]
    assert latest["text"].startswith("Client approved the dashboard") and latest["source"] == "whatsapp" and latest["author"] == "Rohan Kulkarni"
    assert await team.close() == []


# ------------------------------------------------------------------------------ a board from WhatsApp
async def test_the_boards_menu_shows_only_what_the_role_allows(team, store, monkeypatch):
    calls = count_llm_calls(monkeypatch)
    await deliver(mgr_of(team), incoming("boards", sender="202", name="Sneha"))
    menu = texts("202")[-1]
    assert menu.startswith("Kaveri Clinics · what do you need?") and "📝 Log an update" in menu
    # a Member (roles.DEFAULTS): sees who is free and may ask for a meeting (it waits for the owner); no tasks for others, no people
    assert "Schedule a meeting" in menu and "Team availability" in menu
    assert "Add a team member" not in menu and "Add a task" not in menu and "Ask the team" not in menu and "evening" not in menu.lower()
    await deliver(mgr_of(team), incoming("📊 Status", sender="202", name="Sneha", mtype="choice"))
    assert texts("202")[-1].startswith("*Kaveri Clinics* · stage: Lead")
    await deliver(mgr_of(team), incoming("@donna boards", sender="201", name="Rohan"))
    assert "📹 Schedule a meeting" in texts("201")[-1] and "➕ Add a team member" in texts("201")[-1]
    await deliver(mgr_of(team), incoming("5", sender="201", name="Rohan"))  # Members, by number
    assert "• Rohan Kulkarni · Board admin" in texts("201")[-1] and "• Dr. Meera Joshi · Client owner" in texts("201")[-1]
    assert calls == []


async def test_a_member_logs_an_update_and_the_owner_is_told(team, store):
    await deliver(mgr_of(team), incoming("boards", sender="202", name="Sneha"))
    await deliver(mgr_of(team), incoming("log an update", sender="202", name="Sneha"))
    assert texts("202")[-1] == "Send the update for Kaveri Clinics in one message."
    await deliver(mgr_of(team), incoming("Shared the v2 mockups with Dr. Joshi.", sender="202", name="Sneha"))
    e = boards.entries(store, team.board["id"])[0]
    assert e["text"] == "Shared the v2 mockups with Dr. Joshi." and e["author"] == "Sneha Patil" and e["source"] == "whatsapp"
    assert texts("202")[-1] == "Added to Kaveri Clinics's progress."


async def test_an_admin_adds_an_existing_team_member_and_picks_between_boards(team, store):
    jk = contact(store, name="Jyotiraditya Kale", sender="203")
    boards.create_member(store, jk["id"], "jk@example.com")
    other = boards.create(store, "Pulse Fitness")
    boards.add_team_person(store, other["id"], team.rohan, "member")
    await deliver(mgr_of(team), incoming("boards", sender="201", name="Rohan"))
    assert texts("201")[-1].startswith("Which client board?")
    await deliver(mgr_of(team), incoming("Kaveri Clinics", sender="201", name="Rohan", mtype="choice"))
    await deliver(mgr_of(team), incoming("➕ Add a team member", sender="201", name="Rohan", mtype="choice"))
    assert texts("201")[-1].startswith("Add who to Kaveri Clinics?") and "Jyotiraditya Kale" in texts("201")[-1]
    await deliver(mgr_of(team), incoming("Jyotiraditya Kale", sender="201", name="Rohan", mtype="choice"))
    assert boards.role_of(store, team.board["id"], jk["id"]) == "member"
    assert texts("201")[-1] == "Jyotiraditya Kale is now on Kaveri Clinics as a member. I've told them."
    welcome = texts("203")[-1]   # the new member hears about it from Donna, with what a member can do
    assert "Rohan Kulkarni added you to the client board *Kaveri Clinics* as member." in welcome and "Send *boards*" in welcome
    assert "log updates, tick off tasks" in welcome and "add team members" not in welcome
    # on Pulse Fitness he is only a member: no "add" there
    await deliver(mgr_of(team), incoming("boards", sender="201", name="Rohan"))
    await deliver(mgr_of(team), incoming("2", sender="201", name="Rohan"))
    assert texts("201")[-1].startswith("Pulse Fitness · what do you need?") and "Add a team member" not in texts("201")[-1]


async def test_an_admin_asks_for_a_meeting_and_the_owner_approves_from_the_phone(team, store):
    store.set_settings(board_admins_book=False)   # the owner wants to OK every meeting
    day = tomorrow(store)
    boards.set_availability(store, team.rohan, day, [[1140, 1320]])
    boards.set_availability(store, team.sneha, day, [[1200, 1320]])
    await deliver(mgr_of(team), incoming("boards", sender="201", name="Rohan"))
    await deliver(mgr_of(team), incoming("📹 Schedule a meeting", sender="201", name="Rohan", mtype="choice"))
    assert "When, and what about?" in texts("201")[-1]
    await deliver(mgr_of(team), incoming("tomorrow, 45 min, quote review", sender="201", name="Rohan"))
    m = boards.meetings(store, board_id=team.board["id"])[0]
    assert (m["title"], m["day"], m["minutes"], m["start"], m["status"]) == ("Quote review", day, 45, "20:00", "suggested")
    assert texts("201")[-1].startswith("Requested: Quote review") and "I've asked Yashraj to confirm." in texts("201")[-1]
    assert f"approve M{m['id']}" in texts("999")[-1] and team.booked == []
    await deliver(mgr_of(team), incoming(f"approve M{m['id']}", sender="999", name="Yashraj"))
    assert boards.meeting(store, m["id"])["status"] == "booked" and texts("999")[-1].startswith("Booked Quote review")
    await deliver(mgr_of(team), incoming("decline M99", sender="999", name="Yashraj"))
    assert texts("999")[-1] == "There's no meeting M99."


async def test_someone_on_no_board_is_told_so(team, store):
    jk = contact(store, name="Jyotiraditya Kale", sender="203")
    boards.create_member(store, jk["id"])
    await deliver(mgr_of(team), incoming("boards", sender="203", name="JK"))
    assert texts("203")[-1] == "You aren't on any client board yet. Yashraj can add you."


# ------------------------------------------------------------------------------ board admins on WhatsApp
def role(store, team, contact_id, to):
    p = next(p for p in boards.people(store, team.board["id"]) if p["contact_id"] == contact_id)
    boards.update_person(store, team.board["id"], p["id"], {"role": to})


async def test_an_admins_meeting_is_booked_right_away_and_the_owner_is_told(team, store):
    day = tomorrow(store)
    boards.set_availability(store, team.rohan, day, [[1140, 1320]])
    boards.set_availability(store, team.sneha, day, [[1200, 1320]])
    await deliver(mgr_of(team), incoming("boards", sender="201", name="Rohan"))
    await deliver(mgr_of(team), incoming("📹 Schedule a meeting", sender="201", name="Rohan", mtype="choice"))
    assert texts("201")[-1].endswith("everyone on Kaveri Clinics is free and book it.")
    await deliver(mgr_of(team), incoming("tomorrow, 45 min, quote review", sender="201", name="Rohan"))
    m = boards.meetings(store, board_id=team.board["id"])[0]
    assert (m["status"], m["start"], m["meet_link"]) == ("booked", "20:00", "https://meet.google.com/abc-defg-hij") and len(team.booked) == 1
    for number in ("201", "202"):   # everyone on the board gets the link, the admin once
        assert "Quote review · Kaveri Clinics" in texts(number)[-1] and "Join: https://meet.google.com/abc-defg-hij" in texts(number)[-1]
    assert sum("Join: https://meet.google.com" in t for t in texts("201")) == 1
    told = texts("999")[-1]
    assert "Rohan Kulkarni booked a meeting on Kaveri Clinics" in told and f'Reply "cancel M{m["id"]}" to cancel it.' in told


async def test_a_leads_meeting_still_waits_for_the_owner(team, store):
    role(store, team, team.sneha, "lead")
    day = tomorrow(store)
    boards.set_availability(store, team.rohan, day, [[1140, 1320]])
    boards.set_availability(store, team.sneha, day, [[1200, 1320]])
    await deliver(mgr_of(team), incoming("boards", sender="202", name="Sneha"))
    await deliver(mgr_of(team), incoming("📹 Schedule a meeting", sender="202", name="Sneha", mtype="choice"))
    assert texts("202")[-1].endswith("ask Yashraj to confirm.")
    await deliver(mgr_of(team), incoming("tomorrow, 30 min, design sync", sender="202", name="Sneha"))
    m = boards.meetings(store, board_id=team.board["id"])[0]
    assert m["status"] == "suggested" and team.booked == [] and f"approve M{m['id']}" in texts("999")[-1]


async def test_an_admin_adds_a_task_and_a_member_ticks_it_off(team, store, monkeypatch):
    calls = count_llm_calls(monkeypatch)
    await deliver(mgr_of(team), incoming("boards", sender="202", name="Sneha"))
    assert "Add a task" not in texts("202")[-1] and "☑️ Tick off a task" in texts("202")[-1]   # a member ticks off, an admin or lead adds
    await deliver(mgr_of(team), incoming("boards", sender="201", name="Rohan"))
    await deliver(mgr_of(team), incoming("🆕 Add a task", sender="201", name="Rohan", mtype="choice"))
    assert texts("201")[-1].startswith("Send the task for Kaveri Clinics in one message.")
    await deliver(mgr_of(team), incoming("Review Sneha's wireframes on Friday's call", sender="201", name="Rohan"))   # no "for X", no "by <day>"
    plain = next(i for i in boards.items(store, team.board["id"]) if i["text"].startswith("Review Sneha"))
    assert (plain["text"], plain["assignee"], plain["due"]) == ("Review Sneha's wireframes on Friday's call", "", "")
    await deliver(mgr_of(team), incoming("boards", sender="201", name="Rohan"))
    await deliver(mgr_of(team), incoming("🆕 Add a task", sender="201", name="Rohan", mtype="choice"))
    await deliver(mgr_of(team), incoming("Send the quotation to the client, for Sneha, by tomorrow", sender="201", name="Rohan"))
    item = next(i for i in boards.items(store, team.board["id"]) if i["text"] == "Send the quotation to the client")
    assert (item["assignee"], item["due"], item["done"]) == (team.sneha, tomorrow(store), 0)
    assert texts("201")[-1].startswith("Added to Kaveri Clinics: Send the quotation to the client · for Sneha Patil · due ")
    await deliver(mgr_of(team), incoming("boards", sender="202", name="Sneha"))
    await deliver(mgr_of(team), incoming("☑️ Tick off a task", sender="202", name="Sneha", mtype="choice"))
    assert texts("202")[-1].startswith("Which task on Kaveri Clinics is done?")
    await deliver(mgr_of(team), incoming("Send the quotation to the client", sender="202", name="Sneha", mtype="choice"))
    assert next(i for i in boards.items(store, team.board["id"]) if i["id"] == item["id"])["done"]
    assert texts("202")[-1] == "Done: Send the quotation to the client (Kaveri Clinics)." and calls == []


async def test_an_admin_asks_the_team_and_gets_each_answer(team, store, monkeypatch):
    calls = count_llm_calls(monkeypatch)
    day = tomorrow(store)
    await deliver(mgr_of(team), incoming("boards", sender="201", name="Rohan"))
    await deliver(mgr_of(team), incoming("📣 Ask the team when they're free", sender="201", name="Rohan", mtype="choice"))
    assert texts("201")[-1].startswith("Asked Sneha Patil when they're free tomorrow") and "I'll send you each answer." in texts("201")[-1]
    assert boards.availability(store, team.sneha, day)["asked_at"] and not boards.availability(store, team.rohan, day)  # not himself
    await deliver(mgr_of(team), incoming("7 to 9 pm", sender="202", name="Sneha"))
    assert await team.tell_admins() == []   # an answer rests a little first: a poll arrives one tick at a time
    monkeypatch.setattr(team_loop, "TOLD_AFTER", 0)
    assert await team.tell_admins() == ["Sneha Patil → Rohan Kulkarni"]
    assert texts("201")[-1].endswith(f"🕒 Sneha Patil is free on {boards.day_label(day)}: 7 pm – 9 pm (Kaveri Clinics)")
    assert await team.tell_admins() == []   # once
    await deliver(mgr_of(team), incoming("8 to 9 pm", sender="202", name="Sneha"))   # she changes it: he hears again
    assert await team.tell_admins() == ["Sneha Patil → Rohan Kulkarni"] and "8 pm – 9 pm" in texts("201")[-1]
    before = len(FakeChannel.sent)
    boards.set_availability(store, team.rohan, day, [[1140, 1320]])                  # the admin's own answer goes to nobody
    assert await team.tell_admins() == [] and len(FakeChannel.sent) == before
    await deliver(mgr_of(team), incoming("boards", sender="201", name="Rohan"))      # and a second ask doesn't bother her again
    await deliver(mgr_of(team), incoming("📣 Ask the team when they're free", sender="201", name="Rohan", mtype="choice"))
    assert texts("201")[-1] == "Already answered: Sneha Patil." and calls == []


async def test_an_admin_sets_the_boards_evening_ask(team, store):
    tz = boards.tz_of(store.settings())
    at = lambda h, m: datetime(2026, 12, 9, h, m, tzinfo=tz)  # noqa: E731
    await deliver(mgr_of(team), incoming("boards", sender="202", name="Sneha"))
    assert "Ask them every evening" not in texts("202")[-1] and "Ask the team" not in texts("202")[-1]   # only an admin
    await deliver(mgr_of(team), incoming("boards", sender="201", name="Rohan"))
    await deliver(mgr_of(team), incoming("🌙 Ask them every evening", sender="201", name="Rohan", mtype="choice"))
    assert "At what time should I ask everyone on Kaveri Clinics" in texts("201")[-1]
    await deliver(mgr_of(team), incoming("10 pm", sender="201", name="Rohan"))
    b = boards.get(store, team.board["id"])
    assert (b["ask_time"], b["ask_by"]) == ("22:00", "Rohan Kulkarni") and "at 10 pm" in texts("201")[-1]
    assert "Rohan Kulkarni set Kaveri Clinics's evening ask to 10 pm" in texts("999")[-1]       # the owner hears about it
    assert await team.run_boards(at(21, 59)) == []
    assert await team.run_boards(at(22, 3)) == ["asked Kaveri Clinics: Rohan Kulkarni, Sneha Patil"]   # the daily loop itself is off
    assert boards.availability(store, team.sneha, "2026-12-10")["asked_at"]
    assert await team.run_boards(at(22, 4)) == []                                               # once an evening
    store.set_settings(messaging_enabled=False)                                                 # "Donna off": nothing goes out
    before = len(FakeChannel.sent)
    assert await team.run_boards(datetime(2026, 12, 10, 22, 3, tzinfo=tz)) == [] and len(FakeChannel.sent) == before
    store.set_settings(messaging_enabled=True)
    await deliver(mgr_of(team), incoming("boards", sender="201", name="Rohan"))
    await deliver(mgr_of(team), incoming("🌙 Ask them every evening", sender="201", name="Rohan", mtype="choice"))
    assert "It is set to 10 pm now." in texts("201")[-1]
    await deliver(mgr_of(team), incoming("off", sender="201", name="Rohan"))
    assert boards.get(store, team.board["id"])["ask_time"] == "" and texts("201")[-1] == "I've stopped the evening ask for Kaveri Clinics."
    with pytest.raises(boards.BoardError):
        boards.update(store, team.board["id"], {"ask_time": "25:00"})


async def test_the_owner_adds_someone_and_donna_welcomes_them(team, store):
    jk = contact(store, name="Jyotiraditya Kale", sender="203")
    boards.create_member(store, jk["id"], "jk@example.com")
    assert (await team.invite(team.board["id"], jk["id"]))["message"] == "They aren't on this board."
    boards.add_team_person(store, team.board["id"], jk["id"], "admin")
    assert next(p for p in boards.people(store, team.board["id"]) if p["contact_id"] == jk["id"])["invited_at"] is None
    assert await team.invite(team.board["id"], jk["id"]) == {"ok": True, "message": "Told Jyotiraditya Kale on FakeChat."}
    said = texts("203")[-1]
    assert said.startswith("Hello Jyotiraditya Kale! I'm Donna, the AI agent for Yashraj's team.")   # her first message to him
    assert "Hi Jyotiraditya, Yashraj added you to the client board *Kaveri Clinics* as board admin. Send *boards* here any time" in said
    assert "ask them for their schedule, ask for a meeting and add team members." in said
    assert next(p for p in boards.people(store, team.board["id"]) if p["contact_id"] == jk["id"])["invited_at"]
    contacts.update(store, jk["id"], {"paused": True})
    res = await team.invite(team.board["id"], jk["id"])
    assert not res["ok"] and "can't be messaged" in res["message"]
    # from chat: adding with invite=true tells them, and the evening ask is one field of the board
    from tools import board_tools
    monkeypatch_service = team_loop.service
    team_loop.service = team
    try:
        out = await board_tools.add_board_person("kaveri", "sneha", kind="team", role="lead", invite=True)
        assert out == "Sneha Patil is now team lead on Kaveri Clinics. Told Sneha Patil on FakeChat."
        assert "added you to the client board *Kaveri Clinics* as team lead" in texts("202")[-1]
        assert (await board_tools.update_board("kaveri", daily_ask="21:30")).startswith("Updated Kaveri Clinics: daily ask.")
        assert boards.get(store, team.board["id"])["ask_time"] == "21:30"
        await board_tools.update_board("kaveri", daily_ask="off")
        assert boards.get(store, team.board["id"])["ask_time"] == ""
    finally:
        team_loop.service = monkeypatch_service


# ------------------------------------------------------------------------------ a team member talks to Donna about their board
@pytest.fixture
def chat(team, store, monkeypatch):
    """Send a team member's message with the model scripted to call these tools; returns what the model saw."""
    from donna import runtime_tools
    monkeypatch.setattr(runtime_tools.services, "store", store)
    monkeypatch.setattr(runtime_tools.services, "channels", mgr_of(team))

    async def say(sender, name, text, *tool_calls):
        seen, queue = {"tools": [], "prompt": "", "results": []}, list(tool_calls)

        async def model(api_key, model, messages, tools, effort="medium"):
            seen["tools"], seen["prompt"] = [t["function"]["name"] for t in tools], messages[0]["content"]
            if messages[-1]["role"] == "tool":
                seen["results"].append(messages[-1]["content"])
            if queue:
                tool, args = queue.pop(0)
                yield "tool_calls", [{"id": f"c{len(queue)}", "name": tool, "arguments": json.dumps(args)}]
                return
            yield "delta", "Okay."
        monkeypatch.setattr(llm, "stream_turn", model)
        await deliver(mgr_of(team), incoming(text, sender=sender, name=name))
        return seen
    return say


async def test_a_team_member_works_on_their_own_board_with_donna(team, store, chat):
    other = boards.create(store, "Pulse Fitness")                       # a board neither of them is on
    boards.add_entry(store, other["id"], "Secret pricing call with Pulse")
    boards.update(store, team.board["id"], {"about": "A chain of six clinics.", "offer": "A booking app.", "context": "Owner is price sensitive."})
    task = boards.add_item(store, team.board["id"], "Booking flow wireframes", team.sneha)
    # "what can I do here?": her role and what it allows, from her boards only; no message is taken for the owner
    seen = await chat("202", "Sneha", "what all can I do on the client board?", ("my_boards", {}))
    assert {"my_boards", "board_info", "log_board_progress", "board_task", "request_board_meeting", "my_availability", "team_free"} <= set(seen["tools"])
    assert not {"board_admin", "board_status", "create_board", "update_board", "delete_board"} & set(seen["tools"])
    assert "Sneha Patil is on Yashraj's team (workspace role: Member)" in seen["prompt"] and "- Kaveri Clinics: member. Can see the status and progress" in seen["prompt"]
    assert "Never record a request" in seen["prompt"] and "Pulse" not in seen["prompt"]
    assert "Kaveri Clinics" in seen["results"][0] and "their role: member. Can see the status and progress, log updates, tick off tasks, see when the team is free and ask for a meeting." in seen["results"][0]
    assert "Pulse" not in seen["results"][0]
    # the board itself: who the client is and what is offered, never the owner's private context
    seen = await chat("202", "Sneha", "where does kaveri stand?", ("board_info", {"about": "status"}))
    assert "About the client: A chain of six clinics." in seen["results"][0] and "price sensitive" not in seen["results"][0]
    # another board cannot be read, whatever name the model passes
    seen = await chat("202", "Sneha", "show me pulse fitness", ("board_info", {"board": "Pulse Fitness"}), ("board_info", {"board": other["id"]}))
    assert all("aren't on a board called" in r and "Secret" not in r for r in seen["results"]) and len(seen["results"]) == 2
    # what her role allows, she does: an update and ticking off her task
    seen = await chat("202", "Sneha", "note that v2 mockups are shared, and my wireframes task is done",
                      ("log_board_progress", {"text": "Shared the v2 mockups."}), ("board_task", {"action": "done", "task": f"#{task['id']}"}))
    assert seen["results"] == ["Added to Kaveri Clinics's progress.", f"Done: #{task['id']} Booking flow wireframes (Kaveri Clinics)."]
    entry = boards.entries(store, team.board["id"])[0]
    assert (entry["text"], entry["author"], entry["source"]) == ("Shared the v2 mockups.", "Sneha Patil", "whatsapp")
    # what it doesn't allow is refused in code: adding a task (admin or lead), and the admin tool she was never offered
    before = len(boards.items(store, team.board["id"]))
    seen = await chat("202", "Sneha", "add a task for rohan and move the stage",
                      ("board_task", {"action": "add", "text": "Fix the server", "assign_to": "Rohan"}), ("board_admin", {"action": "stage", "value": "next"}))
    assert "Their role (Member, member on Kaveri Clinics) doesn't allow this" in seen["results"][0]
    assert len(boards.items(store, team.board["id"])) == before and boards.get(store, team.board["id"])["stage"] == team.board["stage"]
    assert store.row("SELECT target FROM audit_log WHERE action='tool.denied' ORDER BY id DESC")["target"] == "board_admin"


async def test_a_board_admin_runs_the_board_through_donna(team, store, chat):
    jk = contact(store, name="Jyotiraditya Kale", sender="203")
    boards.create_member(store, jk["id"], "jk@example.com")
    day = tomorrow(store)
    boards.set_availability(store, team.rohan, day, [[1140, 1320]])
    boards.set_availability(store, team.sneha, day, [[1200, 1320]])
    seen = await chat("201", "Rohan", "add jyotiraditya, give sneha the quotation task for tomorrow and move us to the next stage",
                      ("board_admin", {"action": "add_member", "value": "jyotiraditya"}),
                      ("board_task", {"action": "add", "text": "Send the quotation", "assign_to": "sneha", "due": "tomorrow"}),
                      ("board_admin", {"action": "stage", "value": "next"}))
    assert {"board_admin", "request_board_meeting"} <= set(seen["tools"]) and "- Kaveri Clinics: board admin." in seen["prompt"]
    assert seen["results"][0] == "Jyotiraditya Kale is now on Kaveri Clinics as a member. They were told."
    assert "Rohan Kulkarni added you to the client board *Kaveri Clinics* as member" in texts("203")[-1]
    item = next(i for i in boards.items(store, team.board["id"]) if i["text"] == "Send the quotation")
    assert (item["assignee"], item["due"]) == (team.sneha, day) and seen["results"][1].startswith(f"Added to Kaveri Clinics: #{item['id']} Send the quotation · for Sneha Patil")
    stages = team.board["stages"]
    assert boards.get(store, team.board["id"])["stage"] == stages[1] and seen["results"][2] == f"Kaveri Clinics is now at the stage {stages[1]}."
    # the evening ask, asking now, and a meeting that is booked at once because he is the admin
    seen = await chat("201", "Rohan", "ask everyone at 10 pm daily, ask them now too, and book a quote review tomorrow",
                      ("board_admin", {"action": "evening_ask", "value": "10 pm"}), ("board_admin", {"action": "ask_team"}),
                      ("request_board_meeting", {"title": "Quote review", "day": "tomorrow", "minutes": 45}))
    assert boards.get(store, team.board["id"])["ask_time"] == "22:00" and seen["results"][0].startswith("Set: every evening at 10 pm")
    assert seen["results"][1].startswith("Asked Jyotiraditya Kale when they are free") and "Already answered: Sneha Patil." in seen["results"][1]
    m = boards.meetings(store, board_id=team.board["id"])[0]
    assert (m["title"], m["status"], m["start"]) == ("Quote review", "booked", "20:00") and seen["results"][2].startswith("Booked: Quote review")
    assert "don't repeat it" in seen["results"][2] and "Rohan Kulkarni booked a meeting on Kaveri Clinics" in texts("999")[-1]
    # a lead's meeting waits for the owner, and the result tells Donna not to call it booked
    role(store, team, team.sneha, "lead")
    seen = await chat("202", "Sneha", "set up a design sync day after tomorrow", ("request_board_meeting", {"title": "Design sync", "day": "day after tomorrow"}))
    # (a lead has board_admin for "ask the team now"; moving the stage or adding people with it is refused)
    assert "board_admin" in seen["tools"] and "It is NOT booked yet: it waits for Yashraj to confirm" in seen["results"][0]
    seen = await chat("202", "Sneha", "move us on", ("board_admin", {"action": "stage", "value": "next"}))
    assert "doesn't allow this" in seen["results"][0]
    assert boards.meetings(store, board_id=team.board["id"], statuses=("suggested",))[0]["title"] == "Design sync"


async def test_board_tools_are_only_for_people_on_a_board(team, store, chat):
    from donna import permissions, runtime_tools, team_tools
    rahul = contact(store, name="Rahul", sender="301")                               # a contact who isn't on the team
    seen = await chat("301", "Rahul", "what boards do you have?", ("my_boards", {}))
    assert not permissions.TEAM_TOOLS & set(seen["tools"]) and "Kaveri" not in seen["prompt"] and "Kaveri" not in str(seen["results"])
    assert team_tools.allowed(store, rahul["id"]) == set()
    seen = await chat("999", "Yashraj", "what is on kaveri?")                        # the owner's phone keeps the owner's tools
    assert not permissions.TEAM_TOOLS & set(seen["tools"])
    assert all(permissions.decide(None, runtime_tools.find(n)) == "deny" for n in permissions.TEAM_TOOLS)   # nor the web chat
    assert permissions.TEAM_TOOLS == team_tools.NAMES == set(team_tools.NEEDS) | {"my_availability", "team_free", "remind", "group_history", "poll"}
    p = next(p for p in boards.people(store, team.board["id"]) if p["contact_id"] == team.sneha)       # taken off the board: nothing left
    boards.remove_person(store, team.board["id"], p["id"])
    seen = await chat("202", "Sneha", "what is the status?", ("board_info", {"about": "status"}))
    # still on the team: her own free time and the team's, a reminder for herself, and no board
    assert permissions.TEAM_TOOLS & set(seen["tools"]) == {"my_availability", "team_free", "remind"} and "Kaveri" not in str(seen["results"])


# ------------------------------------------------------------------------------ the clock
async def test_routines_run_once_inside_their_window_and_only_while_switched_on(team, store):
    tz = boards.tz_of(store.settings())
    at = lambda h, m: datetime(2026, 12, 9, h, m, tzinfo=tz)  # noqa: E731
    assert await team.run_due(at(21, 5)) == [] and FakeChannel.sent == []      # the loop is off by default
    store.set_settings(team_loop_enabled=True)
    assert await team.run_due(at(20, 59)) == []
    assert await team.run_due(at(21, 5)) == ["checkin"] and len(texts("201")) == 2
    assert await team.run_due(at(21, 6)) == []                                 # once a day
    assert boards.availability(store, team.rohan, "2026-12-10")["asked_at"]    # asked about tomorrow
    assert await team.run_due(at(22, 1)) == ["nudge"]
    store.set_settings(messaging_enabled=False)                                 # "Donna off": nothing goes out
    before = len(FakeChannel.sent)
    assert await team.run_due(at(22, 31)) == [] and len(FakeChannel.sent) == before
    store.set_settings(messaging_enabled=True, team_days=[0, 1])                # Wednesday isn't a check-in day
    assert await team.run_due(at(22, 40)) == []


async def test_donna_off_also_stops_check_in_answers(team, store):
    await team.checkin()
    store.set_settings(messaging_enabled=False)
    await deliver(mgr_of(team), incoming("after 7", sender="201", name="Rohan"))
    assert not boards.availability(store, team.rohan, tomorrow(store))["answered_at"]


# ------------------------------------------------------------------------------ suggestions
async def test_suggestions_come_with_a_reason_that_can_be_checked(team, store):
    old = time.time() - 9 * 86400
    store.execute("UPDATE board_entries SET at=?", (old,))
    store.execute("UPDATE boards SET created_at=?, stage_since=?", (old, old))
    found = await team.suggest(team.board["id"])
    assert found and {s["text"] for s in found} >= {"Schedule the next sync", "Log where things stand"}
    assert any("9 days" in s["reason"] for s in found)
    boards.set_suggestion(store, team.board["id"], found[0]["id"], "dismissed")
    assert len(boards.suggestions(store, team.board["id"])) == len(found) - 1


# ------------------------------------------------------------------------------ the API
def test_boards_and_team_api(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "FAKE", True)
    monkeypatch.setattr(boards, "DIR", tmp_path / "boards")
    from donna.app import app
    app.state.db_path = tmp_path / "api.db"
    with TestClient(app) as c:
        assert c.post("/api/v1/team/members", json={"name": " "}).status_code == 400  # needs a name
        assert c.post("/api/v1/team/members", json={"name": "Rohan", "phone": "12", "role": "boss"}).status_code == 400
        r = c.post("/api/v1/team/members", json={"name": "Rohan Kulkarni", "phone": "+91 98000 00005", "email": "rohan@example.com",
                                                 "title": "Backend", "job_hours": {"days": [0, 1, 2, 3, 4], "start": "10:00", "end": "19:00"}})
        assert r.status_code == 200, r.text
        rohan = r.json()
        assert rohan["phone"] == "919800000005" and rohan["reachable"] is False or rohan["mode"] == "auto"
        again = c.post("/api/v1/team/members", json={"name": "Rohan K", "phone": "919800000005"}).json()
        assert again["contact_id"] == rohan["contact_id"]  # the same number is the same person
        assert c.post("/api/v1/team/members", json={"name": "X", "phone": "+91 98000 00006", "email": "nope"}).status_code == 400
        assert len(c.get("/api/v1/contacts").json()) == 1  # the failed one left no contact behind

        b = c.post("/api/v1/boards", json={"name": "Kaveri Clinics", "template": "freelance", "tagline": "Clinic app"}).json()
        assert c.post("/api/v1/boards", json={"name": "X", "template": "nope"}).status_code == 400
        bid = b["id"]
        up = c.post(f"/api/v1/boards/{bid}/image/cover", files={"file": ("c.png", PNG, "image/png")})
        assert up.status_code == 200 and c.get(f"/api/v1/board-images/{up.json()['cover']}").status_code == 200
        assert c.post(f"/api/v1/boards/{bid}/image/icon", files={"file": ("c.png", b"hello", "image/png")}).status_code == 400
        assert c.get("/api/v1/board-images/api.db").status_code == 404 and c.get("/api/v1/board-images/b_0000000000000000.png").status_code == 404

        people = c.post(f"/api/v1/boards/{bid}/people", json={"contact_id": rohan["contact_id"], "role": "admin"}).json()
        assert people[0]["role_label"] == "Board admin"
        # no WhatsApp is connected here: adding with "tell them" still adds, and the welcome reports why it didn't go
        assert people[0]["invited_at"] is None and c.post(f"/api/v1/boards/{bid}/people/{people[0]['id']}/invite").status_code == 400
        assert c.post(f"/api/v1/boards/{bid}/people/999/invite").status_code == 404
        asked = c.patch(f"/api/v1/boards/{bid}", json={"ask_time": "22:00"}).json()
        assert (asked["ask_time"], asked["ask_by"]) == ("22:00", "You")
        assert c.patch(f"/api/v1/boards/{bid}", json={"ask_time": "10 pm"}).status_code == 400
        now = c.post(f"/api/v1/boards/{bid}/ask").json()
        assert now["asked"] == [] and len(now["skipped"]) == 1 and c.post("/api/v1/boards/nope/ask").status_code == 400
        assert c.patch(f"/api/v1/boards/{bid}", json={"ask_time": ""}).json()["ask_time"] == ""
        assert c.post(f"/api/v1/boards/{bid}/people", json={"contact_id": rohan["contact_id"]}).status_code == 400
        people = c.post(f"/api/v1/boards/{bid}/people", json={"name": "Dr. Meera Joshi", "email": "meera@example.com", "role": "Client owner"}).json()
        assert [p["kind"] for p in people] == ["team", "client"]
        meera = c.patch(f"/api/v1/boards/{bid}/people/{people[1]['id']}", json={"email": "dr.meera@example.com"}).json()[1]
        assert meera["email"] == "dr.meera@example.com" and meera["role_label"] == "Client owner" and meera["name"] == "Dr. Meera Joshi"
        assert c.patch(f"/api/v1/boards/{bid}/people/{people[0]['id']}", json={"role": "boss"}).status_code == 400
        assert c.patch(f"/api/v1/boards/{bid}", json={"stage": "Discussion", "summary": "Requirements agreed."}).json()["stage"] == "Discussion"
        assert c.post(f"/api/v1/boards/{bid}/entries", json={"text": "Kick-off call done"}).status_code == 200
        item = c.post(f"/api/v1/boards/{bid}/items", json={"text": "Send quote v2", "assignee": rohan["contact_id"], "due": "2027-01-15"}).json()
        assert (item["assignee"], item["due"]) == (rohan["contact_id"], "2027-01-15")
        assert c.post(f"/api/v1/boards/{bid}/items", json={"text": "X", "assignee": "nobody-here"}).status_code == 400
        assert c.post(f"/api/v1/boards/{bid}/items", json={"text": "X", "due": "15 Jan"}).status_code == 400
        rows = c.patch(f"/api/v1/boards/{bid}/items/{item['id']}", json={"done": True, "assignee": "owner"}).json()
        assert next(i for i in rows if i["id"] == item["id"])["assignee_name"] == "You"
        assert c.patch(f"/api/v1/boards/{bid}", json={"icon": "builtin:mo:3"}).json()["icon"] == "builtin:mo:3"
        brief = c.patch(f"/api/v1/boards/{bid}", json={"about": "A chain of clinics", "offer": "A booking app", "context": "Calls after 8 pm"}).json()
        assert (brief["about"], brief["offer"], brief["context"]) == ("A chain of clinics", "A booking app", "Calls after 8 pm")
        assert c.get(f"/api/v1/boards/{bid}").json()["offer"] == "A booking app"

        day = c.get("/api/v1/team").json()["day"]
        assert c.post("/api/v1/team/availability", json={"contact_id": rohan["contact_id"], "day": day, "text": "sometime"}).status_code == 400
        assert c.post("/api/v1/team/availability", json={"contact_id": rohan["contact_id"], "day": day, "text": "8-10 pm"}).json()["slots"] == [[1200, 1320]]
        made = c.post(f"/api/v1/boards/{bid}/meetings", json={"title": "Quote review", "day": day, "minutes": 30}).json()
        assert made["meeting"]["start"] == "20:00" and made["meeting"]["status"] == "suggested"
        book = c.post(f"/api/v1/meetings/{made['meeting']['id']}/book", json={}).json()
        assert not book["ok"] and book["message"].startswith("Couldn't book it: Google isn't connected")  # no Google in this test

        full = c.get(f"/api/v1/boards/{bid}").json()
        assert full["stage"] == "Discussion" and len(full["people"]) == 2 and full["meetings"][0]["title"] == "Quote review"
        team = c.get("/api/v1/team").json()
        assert team["team"][0]["text"] == "8 pm – 10 pm" and team["waiting"][0]["title"] == "Quote review"
        assert team["settings"]["team_loop_enabled"] is False and "checkin" in team["messages"]
        assert c.put("/api/v1/settings", json={"team_checkin_time": "25:00"}).status_code == 400
        assert c.put("/api/v1/settings", json={"team_checkin_time": "20:30", "team_loop_enabled": True}).json()["team_checkin_time"] == "20:30"
        assert c.put("/api/v1/team/messages", json={"messages": {"nope": "x"}}).status_code == 400
        assert c.put("/api/v1/team/messages", json={"messages": {"rsvp": "Joining today?"}}).json()["messages"] == {"rsvp": "Joining today?"}
        assert c.delete(f"/api/v1/team/members/{rohan['contact_id']}").status_code == 200
        assert len(c.get(f"/api/v1/boards/{bid}").json()["people"]) == 1  # he left the board; the client person stays
        assert c.delete(f"/api/v1/boards/{bid}").status_code == 200 and c.get(f"/api/v1/boards/{bid}").status_code == 400


def test_the_client_brief_is_kept_and_donna_reads_it(store):
    from tools import board_tools
    b = boards.create(store, "Kaveri Clinics", "freelance")
    assert (b["about"], b["offer"], b["context"]) == ("", "", "")
    b = boards.update(store, b["id"], {"about": "A chain of four clinics in Pune.", "offer": "A booking app and a front-desk dashboard.",
                                       "context": "Dr. Meera decides; she prefers calls after 8 pm.", "props": {"industry": "Healthcare", "website": "kaveri.example"}})
    assert b["about"].startswith("A chain") and b["props"]["industry"] == "Healthcare"
    b = boards.add_to_brief(store, b["id"], "about", "They open a fifth branch in March.")
    assert b["about"] == "A chain of four clinics in Pune.\nThey open a fifth branch in March."
    with pytest.raises(boards.BoardError):
        boards.add_to_brief(store, b["id"], "secrets", "x")

    plain = boards.digest(store, b)  # what "Status" sends to the team on WhatsApp
    assert "four clinics" not in plain and "prefers calls" not in plain and "Healthcare" not in plain
    everything = boards.digest(store, b, brief=tuple(boards.BRIEF))
    assert "About the client: A chain of four clinics" in everything and "booking app" in everything and "prefers calls" in everything
    assert "industry: Healthcare" in everything
    for_others = boards.digest(store, b, brief=("about", "offer"))
    assert "booking app" in for_others and "prefers calls" not in for_others
    assert set(boards.BRIEF) <= set(boards.get(store, b["id"]))
    assert "note_about_client" in __import__("donna.hub", fromlist=["x"]).WRITES and hasattr(board_tools, "note_about_client")


async def test_donna_runs_a_board_from_chat(team, store, monkeypatch):
    """Everything the board page can do, through the chat tools: make a board, fill it, tasks, people, and delete."""
    from donna import hub
    from tools import board_tools
    monkeypatch.setattr(team_loop, "service", team)
    tool = lambda name: getattr(getattr(board_tools, name), "fn", getattr(board_tools, name))  # noqa: E731

    out = await tool("create_board")("Brewline  Coffee", "retainer", "Cafe chain", about="Six cafes in Pune.", website="brewline.example",
                                     industry="Food")
    assert out.startswith("Created the board Brewline Coffee (stage Onboarding, with 2 starter tasks). Filled in: tagline, about, industry, website.")
    assert "Still empty: offer, context, location, value." in out
    b = boards.find(store, "brewline")
    assert (b["about"], b["props"]) == ("Six cafes in Pune.", {"industry": "Food", "website": "brewline.example"})
    assert (await tool("create_board")("brewline coffee")).startswith("Error: there is already a board")
    assert (await tool("create_board")("Other", "nonsense")).startswith("Error: Unknown template")

    out = await tool("update_board")("brewline", offer="A loyalty app.", stage="next", location="Pune", value="₹1.2 L", industry="-")
    assert out == "Updated Brewline Coffee: offer, stage, industry, location, value. Stage is now Active."
    b = boards.find(store, "brewline")
    assert (b["offer"], b["stage"], b["about"]) == ("A loyalty app.", "Active", "Six cafes in Pune.")   # what wasn't passed stays
    assert b["props"] == {"website": "brewline.example", "location": "Pune", "value": "₹1.2 L"}
    assert (await tool("update_board")("brewline", stage="review")).endswith("Stage is now Review.")
    assert (await tool("update_board")("brewline", stage="Shipped")).startswith("Error: Stage must be one of")
    assert await tool("update_board")("brewline") == "Error: say what to change."
    assert (await tool("update_board")("brewline", name="Brewline")).startswith("Updated Brewline: name.")

    status = await tool("board_status")("brewline")
    task_id = next(i["id"] for i in boards.items(store, b["id"]) if i["text"] == "Set the review date")
    assert f"- #{task_id} Set the review date" in status and "Stages: Onboarding → Active → Review → Renewal" in status
    assert "Proposed value: ₹1.2 L" in status and "What we are offering: A loyalty app." in status

    # people: a client person, then someone from the team (by name), a role change, and off again
    assert await tool("add_board_person")("brewline", "Asha Rao", role="Founder", email="asha@example.com") == \
        "Added Asha Rao (Founder) to Brewline as a client contact."
    assert await tool("add_board_person")("brewline", "asha rao", role="CEO") == "Updated Asha Rao on Brewline."
    assert (await tool("add_board_person")("brewline", "Nobody Here", kind="team")).startswith("Error: no team member")
    assert await tool("add_board_person")("brewline", "rohan", kind="team", role="lead") == \
        "Added Rohan Kulkarni to Brewline as team lead. They haven't been told on WhatsApp (invite=true does that)."
    assert await tool("add_board_person")("brewline", "rohan", kind="team", role="admin") == "Rohan Kulkarni is now board admin on Brewline."
    assert (await tool("add_board_person")("brewline", "rohan", kind="team", role="boss")).startswith("Error: Role must be")
    people = {p["name"]: p for p in boards.people(store, b["id"])}
    assert (people["Asha Rao"]["role"], people["Asha Rao"]["email"], people["Rohan Kulkarni"]["role"]) == ("CEO", "asha@example.com", "admin")

    # tasks: by number or by words; assign, date, done, reopen, remove
    change = tool("update_board_task")
    assert (await change("brewline", f"#{task_id}", assign_to="rohan", due="tomorrow")).startswith(
        f"Brewline: open #{task_id} Set the review date (Rohan Kulkarni, due ")
    assert (await change("brewline", "review date", status="done")).startswith("Brewline: done ")
    assert (await change("brewline", "review date", status="open", assign_to="nobody", due="none")) == f"Brewline: open #{task_id} Set the review date"
    assert (await change("brewline", "monthly scope", text="Agree the scope for January")).endswith("Agree the scope for January")
    assert (await change("brewline", "zzz", status="done")).startswith("Error: no task on Brewline")
    assert (await change("brewline", "the", status="done")).startswith("Error: several task")
    assert await change("brewline", "review date", status="maybe") == "Error: status must be done or open."
    assert await change("brewline", "review date", remove=True) == "Removed from Brewline: Set the review date"
    assert [i["text"] for i in boards.items(store, b["id"])] == ["Agree the scope for January"]

    assert await tool("remove_board_person")("brewline", "asha") == "Removed Asha Rao from Brewline."
    assert await tool("delete_board")("brewline") == "Deleted the board Brewline."
    assert boards.get(store, b["id"]) is None and (await tool("board_status")("brewline")).startswith("Error: No board matches")

    # every board tool is registered; the ones that can't be undone, or that message people, wait for approval
    assert set(hub.TOOL_GROUP) >= {"create_board", "update_board", "delete_board", "update_board_task", "add_board_person",
                                   "remove_board_person", "cancel_board_meeting", "read_webpage"}
    assert {"delete_board", "cancel_board_meeting", "schedule_board_meeting"} <= hub.CONFIRM
    assert {"create_board", "update_board", "update_board_task", "add_board_person", "remove_board_person"} <= hub.WRITES - hub.CONFIRM
    assert "read_webpage" not in hub.WRITES


async def test_cancelling_a_board_meeting_from_chat(team, store, monkeypatch):
    from tools import board_tools
    monkeypatch.setattr(team_loop, "service", team)
    cancel = getattr(board_tools.cancel_board_meeting, "fn", board_tools.cancel_board_meeting)
    assert await cancel("kaveri") == "Error: Kaveri Clinics has no meeting ahead."
    day = tomorrow(store)
    boards.create_meeting(store, team.board["id"], "Sprint review", day, 30, "21:00")
    boards.create_meeting(store, team.board["id"], "Design walkthrough", day, 30, "19:00")
    assert (await cancel("kaveri")).startswith("Error: no meeting on Kaveri Clinics")       # two ahead: say which
    assert (await cancel("kaveri", "sprint")).startswith("Cancelled Sprint review (")
    left = boards.meetings(store, board_id=team.board["id"], statuses=("booked", "suggested"))
    assert [m["title"] for m in left] == ["Design walkthrough"]
    assert (await cancel("kaveri")).startswith("Cancelled Design walkthrough (")                # the only one left
