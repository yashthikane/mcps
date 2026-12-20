"""Donna as the team's agent (donna/roles.py): workspace roles and the rights table the super admin edits, joining
with a one-time link, the daily limit, the slash commands and a teammate's own free time, and Telegram's buttons.

Everything here is decided in code: the tests script the model, or make sure it is never called."""
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from donna import boards, contacts, llm, permissions, roles, team_tools, vault
from donna.channels.telegram import TelegramChannel
from test_boards import chat, mgr_of, role, team, texts, tomorrow  # noqa: F401
from test_channels import FakeChannel, contact, count_llm_calls, deliver, fake_llm, hub, incoming, mgr  # noqa: F401

pytestmark = pytest.mark.usefixtures("fake_llm")


# ------------------------------------------------------------------------------ the rights table
def test_each_role_has_every_right_and_the_super_admin_can_change_the_table(store):
    assert all(set(roles.DEFAULTS[r]) == set(roles.BY_KEY) for r in roles.ROLES)
    for r in roles.ROLES:
        roles.clean(roles.DEFAULTS[r])   # the defaults are valid values
    table = roles.set_table(store, {"lead": {"meetings": "on", "limit": 90}, "intern": {"free": "boards"}})   # the last one is the default
    assert table["lead"]["meetings"] == "on" and table["lead"]["limit"] == 90 and table["member"] == roles.DEFAULTS["member"]
    assert store.settings()["role_rights"] == {"lead": {"meetings": "on", "limit": 90}}   # only what differs is stored
    assert roles.set_table(store, {"lead": {"meetings": "approval"}})["lead"]["meetings"] == "approval"
    assert store.settings()["role_rights"] == {"lead": {"limit": 90}}
    for bad in ({"boss": {}}, {"lead": {"meetings": "maybe"}}, {"lead": {"private": "yes"}}, {"lead": {"limit": -1}},
                {"lead": {"limit": True}}, {"lead": {"fly": True}}):
        with pytest.raises(roles.RoleError):
            roles.set_table(store, bad)
    store.set_settings(role_rights={"lead": {"gone": 1, "meetings": "nonsense", "limit": 70}})   # stale values never break a turn
    assert roles.table(store.settings())["lead"] == {**roles.DEFAULTS["lead"], "limit": 70}


def test_a_person_has_their_roles_rights_their_own_switches_and_a_lift_on_their_board(team, store):
    assert roles.role_of(store, team.sneha) == "member" and roles.role_of(store, "nobody") is None and roles.rights(store, "nobody") is None
    sneha = roles.rights(store, team.sneha, "member")
    assert (sneha["assign"], sneha["meetings"], sneha["boards"], sneha["limit"]) == (False, "approval", "own", 50)
    # Rohan is a Member too, but the admin of this board: there he has the Admin role's rights, nowhere else
    assert roles.can(store, team.rohan, "admin", "add_member") and roles.can(store, team.rohan, "admin", "book")
    assert not roles.can(store, team.rohan, "member", "add_member") and roles.rights(store, team.rohan, "admin")["boards"] == "own"
    # the role, then one person's own switch on top of it (Sanket: a Lead without meetings)
    roles.set_member(store, team.sneha, role="lead", switches={"meetings": "off"})
    assert roles.can(store, team.sneha, "member", "add_task") and roles.can(store, team.sneha, "member", "ask")
    assert not roles.can(store, team.sneha, "member", "schedule") and not roles.can(store, team.sneha, "admin", "schedule")
    roles.set_member(store, team.sneha, switches={})
    assert roles.can(store, team.sneha, "member", "schedule") and not roles.can(store, team.sneha, "member", "book")
    with pytest.raises(roles.RoleError):
        roles.set_member(store, team.sneha, role="owner")
    with pytest.raises(roles.RoleError):
        roles.set_member(store, team.sneha, switches={"meetings": "always"})
    # the table is read at the time of the action: one change by the super admin and every Lead has it
    roles.set_table(store, {"lead": {"manage": True}})
    assert roles.can(store, team.sneha, "member", "stage")


def test_an_admin_works_on_every_board_and_a_member_only_on_theirs(team, store):
    other = boards.create(store, "Pulse Fitness")
    assert [b["name"] for b in roles.boards_of(store, team.sneha)] == ["Kaveri Clinics"] and roles.board_role(store, other["id"], team.sneha) is None
    roles.set_member(store, team.sneha, role="admin")
    mine = roles.boards_of(store, team.sneha)
    assert [(b["name"], b["my_role"]) for b in mine] == [("Kaveri Clinics", "member"), ("Pulse Fitness", "admin")]
    assert roles.can(store, team.sneha, "member", "add_member")   # an Admin is an admin on a board whatever role it gave them
    assert team.sneha in roles.board_admins(store, other["id"]) and team.rohan in roles.board_admins(store, team.board["id"])
    assert team_tools.allowed(store, team.sneha) == permissions.TEAM_TOOLS - {"group_history", "poll"}   # those only inside a group


async def test_the_menu_and_the_tools_follow_the_table_at_once(team, store, chat, monkeypatch):
    roles.set_member(store, team.sneha, role="intern")
    await deliver(mgr_of(team), incoming("boards", sender="202", name="Sneha"))
    menu = texts("202")[-1]
    assert "Log an update" in menu and "Schedule a meeting" not in menu and "Team availability" in menu   # an intern sees her boards' people
    seen = await chat("202", "Sneha", "set up a sync", ("request_board_meeting", {"title": "Sync"}))
    assert "request_board_meeting" not in seen["tools"] and seen["results"][0].startswith("Not permitted")
    roles.set_table(store, {"intern": {"meetings": "approval", "update": False}})   # the super admin changes the Intern column
    await deliver(mgr_of(team), incoming("boards", sender="202", name="Sneha"))
    menu = texts("202")[-1]
    assert "Schedule a meeting" in menu and "Log an update" not in menu and "Tick off a task" not in menu
    seen = await chat("202", "Sneha", "note it", ("log_board_progress", {"text": "Shared the mockups."}))
    assert "log_board_progress" not in seen["tools"] and seen["results"][0].startswith("Not permitted")


async def test_the_price_and_private_notes_only_with_that_right_and_tasks_of_others_only_with_theirs(team, store, chat):
    b = team.board["id"]
    boards.update(store, b, {"about": "A chain of six clinics.", "context": "Owner is price sensitive.", "props": {"value": "₹1.2 L"}})
    boards.add_item(store, b, "Fix the server", team.rohan)
    boards.add_item(store, b, "Booking wireframes", team.sneha)
    boards.add_item(store, b, "Collect logos")   # nobody's yet
    seen = await chat("202", "Sneha", "where do we stand, and what is open?", ("board_info", {"about": "status"}), ("board_info", {"about": "tasks"}))
    status, tasks = seen["results"]
    assert "A chain of six clinics." in status and "price sensitive" not in status and "1.2 L" not in status
    assert "Booking wireframes" in tasks and "Collect logos" in tasks and "Fix the server" not in tasks and "Fix the server" not in status
    seen = await chat("202", "Sneha", "tick off the server task", ("board_task", {"action": "done", "task": "Fix the server"}))
    assert seen["results"][0].startswith("Error: No open task")   # she can't finish a task she can't see
    seen = await chat("201", "Rohan", "where do we stand?", ("board_info", {"about": "status"}))   # the board's admin: the Admin role's rights here
    assert "Context to remember: Owner is price sensitive." in seen["results"][0] and "Proposed value: ₹1.2 L" in seen["results"][0]
    assert "Fix the server" in seen["results"][0]
    roles.set_table(store, {"admin": {"private": False}})
    seen = await chat("201", "Rohan", "and now?", ("board_info", {"about": "status"}))
    assert "price sensitive" not in seen["results"][0] and "1.2 L" not in seen["results"][0]


async def test_an_admin_reads_a_board_nobody_added_them_to_and_a_member_never_does(team, store, chat):
    other = boards.create(store, "Pulse Fitness")
    boards.add_entry(store, other["id"], "Pricing call went well")
    seen = await chat("202", "Sneha", "what is new on pulse?", ("board_info", {"board": "Pulse Fitness", "about": "progress"}))
    assert "aren't on a board called" in seen["results"][0] and "Pulse" not in seen["prompt"]
    roles.set_member(store, team.sneha, role="admin")
    seen = await chat("202", "Sneha", "what is new on pulse?", ("board_info", {"board": "Pulse Fitness", "about": "progress"}),
                      ("board_task", {"board": "pulse", "action": "add", "text": "Send the deck", "assign_to": "me"}))
    assert "Pricing call went well" in seen["results"][0] and "- Pulse Fitness: board admin." in seen["prompt"]
    assert "can't be theirs" in seen["results"][1]   # a task goes to someone on that board's team


# ------------------------------------------------------------------------------ their own free time, any time
async def test_a_teammate_changes_their_free_time_in_words_and_others_ask_who_is_free(team, store, chat):
    day = tomorrow(store)
    boards.set_availability(store, team.rohan, day, [[1140, 1320]], "7 to 10 pm")
    m = boards.create_meeting(store, team.board["id"], "Quote review", day, 30, "20:00")
    boards.update_meeting(store, m["id"], status="booked")
    seen = await chat("202", "Sneha", "I'm not free after 4 tomorrow", ("my_availability", {"day": "tomorrow", "free": "before 4 pm"}),
                      ("team_free", {"day": "tomorrow", "at": "8 pm"}), ("team_free", {}))
    saved, at, everyone = seen["results"]
    assert boards.availability(store, team.sneha, day)["slots"] == [[480, 960]] and saved.startswith(f"Saved for {boards.day_label(day)}: 8 am – 4 pm.")
    assert "\"Quote review\" at 8 pm" in saved and "Sneha Patil may miss a meeting" in [n.title for n in mgr_of(team).notifier.sent][-1]
    assert at.startswith("Free at 8 pm") and "Rohan Kulkarni" in at and "Sneha" not in at
    assert "- Rohan Kulkarni: 7 pm – 10 pm" in everyone and "- Sneha Patil: 8 am – 4 pm" in everyone
    assert "save it with my_availability" in seen["prompt"]
    seen = await chat("202", "Sneha", "hmm", ("my_availability", {"free": "whenever, you know"}))
    assert seen["results"][0].startswith("Error: Ask them for times")
    # an intern only sees the people on her own boards; with the right switched off, nobody
    jk = contact(store, name="Jyotiraditya Kale", sender="203")
    boards.create_member(store, jk["id"])
    roles.set_member(store, team.sneha, role="intern")
    seen = await chat("202", "Sneha", "who is free?", ("team_free", {}))
    assert "Rohan Kulkarni" in seen["results"][0] and "Jyotiraditya" not in seen["results"][0]
    roles.set_member(store, team.sneha, switches={"free": "off"})
    seen = await chat("202", "Sneha", "who is free?", ("team_free", {}))
    assert "team_free" not in seen["tools"] and seen["results"][0].startswith("Not permitted")


async def test_the_slash_commands_are_answered_in_code(team, store, monkeypatch):
    calls = count_llm_calls(monkeypatch)
    day = tomorrow(store)
    boards.add_item(store, team.board["id"], "Booking wireframes", team.sneha, day)
    await deliver(mgr_of(team), incoming("/help", sender="202", name="Sneha"))
    assert texts("202")[-1].startswith("👋 You are a Member here. You can see the status and progress") and "/free · Say when you are free" in texts("202")[-1]
    await deliver(mgr_of(team), incoming("/free tomorrow 7-9 pm", sender="202", name="Sneha"))
    assert boards.availability(store, team.sneha, day)["slots"] == [[1140, 1260]] and "7 pm – 9 pm" in texts("202")[-1]
    await deliver(mgr_of(team), incoming("/free@donna_bot after 6", sender="202", name="Sneha"))   # changed: confirmed again
    assert boards.availability(store, team.sneha, day)["slots"] == [[1080, 1380]] and "6 pm – 11 pm" in texts("202")[-1]
    await deliver(mgr_of(team), incoming("/free", sender="202", name="Sneha"))                      # no times: the buttons
    assert "When are you free on" in texts("202")[-1] and "🌆 Evening (5 – 9 pm)" in texts("202")[-1]
    await deliver(mgr_of(team), incoming("🌅 Morning (9 am – 12 pm)", sender="202", name="Sneha", mtype="choice"))
    assert boards.availability(store, team.sneha, day)["slots"] == [[540, 720]]
    await deliver(mgr_of(team), incoming("/team", sender="202", name="Sneha"))
    assert "- Sneha Patil: 9 am – 12 pm" in texts("202")[-1] and "- Rohan Kulkarni: not answered" in texts("202")[-1]
    await deliver(mgr_of(team), incoming("/tasks", sender="202", name="Sneha"))
    assert "- Booking wireframes (Kaveri Clinics · due" in texts("202")[-1]
    await deliver(mgr_of(team), incoming("/today", sender="202", name="Sneha"))
    assert texts("202")[-1] == "No meetings today."
    await deliver(mgr_of(team), incoming("/boards", sender="202", name="Sneha"))
    assert texts("202")[-1].startswith("Kaveri Clinics · what do you need?")
    roles.set_member(store, team.sneha, switches={"free": "off"})
    await deliver(mgr_of(team), incoming("/team", sender="202", name="Sneha"))
    assert "doesn't include" in texts("202")[-1] and ("team", "Who is free tomorrow") not in team.commands_for(team.sneha)
    assert calls == []


# ------------------------------------------------------------------------------ the daily limit
async def test_a_teammates_daily_limit_is_enforced_before_the_model(team, store, monkeypatch):
    roles.set_table(store, {"member": {"limit": 2}})
    calls = count_llm_calls(monkeypatch)
    for n in range(4):
        await deliver(mgr_of(team), incoming(f"tell me something {n}", sender="202", name="Sneha"))
    assert len(calls) == 2 and roles.used_today(store, team.sneha) == 2
    said = [t for t in texts("202") if "today's 2 answers" in t]
    assert len(said) == 1 and "/free" in said[0]                                     # told once, in code
    await deliver(mgr_of(team), incoming("/free 7-9 pm", sender="202", name="Sneha"))   # menus and commands still work
    assert boards.availability(store, team.sneha, tomorrow(store))["slots"] == [[1140, 1260]]
    await deliver(mgr_of(team), incoming("hello", sender="201", name="Rohan"))       # someone else's limit is their own
    assert len(calls) == 3
    store.execute("UPDATE audit_log SET at=at-90000 WHERE action IN ('team.turn', 'team.limit')")   # the next day
    await deliver(mgr_of(team), incoming("good morning", sender="202", name="Sneha"))
    assert len(calls) == 4
    rahul = contact(store, name="Rahul", sender="301")                               # not on the team: no team limit
    assert roles.over_limit(store, rahul["id"]) is None


# ------------------------------------------------------------------------------ joining with a one-time link
def test_an_invite_works_once_for_the_person_it_was_made_for(team, store):
    jk = contacts.create(store, "Jyotiraditya Kale", mode="auto")
    with pytest.raises(roles.RoleError):
        roles.new_invite(store, jk["id"])                       # not a teammate yet
    boards.create_member(store, jk["id"])
    first = roles.new_invite(store, jk["id"], channel_id="fake")["code"]
    code = roles.new_invite(store, jk["id"], channel_id="fake")["code"]   # a new link: the old one stops working
    assert roles.pending_invite(store, jk["id"], "fake") and 20 <= len(code) <= 64 and code not in json.dumps(store.rows("SELECT * FROM team_invites"))
    assert roles.claim(store, first, "fake", "777", "JK") == {"ok": False, "why": "expired"}
    assert roles.claim(store, code, "telegram", "777", "JK")["ok"] is False             # made for another channel
    assert roles.claim(store, code, "fake", "201", "Rohan") == {"ok": False, "why": "taken", "name": "Rohan Kulkarni"}   # a known person's account
    done = roles.claim(store, code, "fake", "777", "JK")
    assert done["ok"] and done["contact"]["id"] == jk["id"] and done["kind"] == "member"
    assert contacts.resolve(store, "fake", "777")[0]["id"] == jk["id"]
    assert roles.claim(store, code, "fake", "888", "Someone else") == {"ok": False, "why": "expired"} and not roles.pending_invite(store, jk["id"], "fake")
    late = roles.new_invite(store, jk["id"], channel_id="fake", days=-1)["code"]
    assert roles.claim(store, late, "fake", "888", "x") == {"ok": False, "why": "expired"}


async def test_a_teammate_joins_from_their_link_and_is_told_what_they_can_do(team, store, monkeypatch):
    calls = count_llm_calls(monkeypatch)
    await deliver(mgr_of(team), incoming("hi", sender="777", name="JK"))            # before the link: an unknown sender, no answer
    stranger = contacts.resolve(store, "fake", "777")[0]
    assert stranger["discovered"] and texts("777") == []
    jk = contacts.create(store, "Jyotiraditya Kale", mode="auto")
    boards.create_member(store, jk["id"], "jk@example.com")
    roles.set_member(store, jk["id"], role="admin")
    code = roles.new_invite(store, jk["id"], channel_id="fake")["code"]
    await deliver(mgr_of(team), incoming("/start wrong-code-123", sender="777", name="JK"),
                  incoming("/start another-wrong-1", sender="777", name="JK"))
    assert texts("777") == ["That link has expired or was already used. Ask your admin for a new one."]   # answered once, not per guess
    await deliver(mgr_of(team), incoming(f"/start {code}", sender="777", name="JK"))
    welcome = texts("777")[-1]
    assert welcome.startswith("Hi Jyotiraditya, you're in. I'm Donna, the AI agent for Yashraj's team. You are an Admin here: you can")
    assert "add team members" in welcome and contacts.resolve(store, "fake", "777")[0]["id"] == jk["id"]
    assert contacts.get(store, stranger["id"]) is None and calls == []             # the unknown record is gone; no model call so far
    assert any(n.title == "Jyotiraditya Kale joined on FakeChat" for n in mgr_of(team).notifier.sent)
    await deliver(mgr_of(team), incoming("what can you do?", sender="777", name="JK"))
    assert len(calls) == 1 and "workspace role: Admin" in calls[0]["messages"][0]["content"] and "board_admin" in calls[0]["tools"]
    assert not texts("777")[-1].startswith("Hello")                                # the welcome was her introduction
    await deliver(mgr_of(team), incoming(f"/start {code}", sender="777", name="JK"))   # the old link again: where they stand, no error
    assert texts("777")[-1].startswith("👋 You are an Admin here.")
    await deliver(mgr_of(team), incoming(f"/start {code}", sender="888", name="Mallory"))   # someone else with the used link
    assert texts("888") == ["That link has expired or was already used. Ask your admin for a new one."]
    assert contacts.resolve(store, "fake", "888")[0]["discovered"]


async def test_the_owner_claims_super_admin_with_their_own_link(team, store, monkeypatch):
    me = contacts.owner(store)
    code = roles.new_invite(store, me["id"], kind="owner", channel_id="fake")["code"]
    await deliver(mgr_of(team), incoming(f"/start {code}", sender="555", name="Y"))
    assert texts("555")[-1].startswith("👑 You're the super admin here, Yashraj.") and contacts.resolve(store, "fake", "555")[0]["is_owner"]
    calls = count_llm_calls(monkeypatch)
    await deliver(mgr_of(team), incoming("what is on kaveri?", sender="555", name="Y"))   # an owner turn: the owner's tools
    assert len(calls) == 1 and "board_status" in calls[0]["tools"] and not permissions.TEAM_TOOLS & set(calls[0]["tools"])


# ------------------------------------------------------------------------------ Telegram: buttons and the command menu
TOKEN = "123456789:" + "A" * 35


class BotAPI:
    def __init__(self):
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        method, body = request.url.path.rsplit("/", 1)[-1], json.loads(request.content or b"{}")
        self.requests.append((method, body))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 99} if method == "sendMessage" else True})


def tap(data, keyboard, chat_type="private"):
    return {"update_id": 1, "callback_query": {"id": "cb1", "data": data, "from": {"id": 42, "first_name": "Asha"},
                                               "message": {"message_id": 99, "chat": {"id": 42, "type": chat_type},
                                                           "reply_markup": {"inline_keyboard": [[{"text": t, "callback_data": f"m:{n}"}] for n, t in enumerate(keyboard)]}}}}


async def test_telegram_menus_are_buttons_and_a_tap_is_a_choice():
    vault.set(vault.TELEGRAM_TOKEN, TOKEN)
    api = BotAPI()
    ch = TelegramChannel("telegram", {}, lambda: {}, None, lambda **kw: None, transport=httpx.MockTransport(api))
    labels = [b["label"] for b in boards.BANDS]
    sent = await ch.send_menu("42", "When are you free tomorrow?", labels, "fallback", multi=True)
    method, body = api.requests[-1]
    assert sent.ok and sent.external_id == "42:99" and method == "sendMessage" and body["text"] == "When are you free tomorrow?"
    assert body["reply_markup"]["inline_keyboard"][2] == [{"text": labels[2], "callback_data": "m:2"}]
    # several answers: each tap ticks or unticks its button, and the choice carries everything ticked now
    msg = await ch._event(tap("m:2", labels))
    assert (msg.message_type, msg.sender_id, msg.chat_id, msg.event_id) == ("choice", "42", "42", "tap:cb1") and msg.metadata["selected"] == [labels[2]]
    assert [m for m, _ in api.requests[-2:]] == ["answerCallbackQuery", "editMessageReplyMarkup"]
    assert api.requests[-1][1]["reply_markup"]["inline_keyboard"][2][0]["text"] == "✅ " + labels[2]
    ticked = [labels[0], labels[1], "✅ " + labels[2], labels[3], labels[4]]
    assert (await ch._event(tap("m:0", ticked))).metadata["selected"] == [labels[0], labels[2]]
    assert boards.bands_from_votes([labels[0], labels[2]]) == [[540, 720], [1020, 1260]]
    assert await ch._event(tap("m:2", ticked)) is None                     # unticked again, nothing left: no answer
    # one answer: the tapped label, and only that button is marked
    msg = await ch._event(tap("s:1", ["📊 Status", "✅ 🗂 Recent progress"]))
    assert msg.text == "🗂 Recent progress" and msg.metadata["selected"] == ["🗂 Recent progress"]
    # taps that aren't ours are answered (the button stops spinning) and dropped
    assert await ch._event(tap("m:9", labels)) is None and await ch._event(tap("x", labels)) is None
    assert await ch._event(tap("m:1", labels, chat_type="group")) is None and api.requests[-1][0] == "answerCallbackQuery"
    await ch.set_commands("42", [("free", "Say when you are free")])
    assert api.requests[-1] == ("setMyCommands", {"commands": [{"command": "free", "description": "Say when you are free"}],
                                                  "scope": {"type": "chat", "chat_id": 42}})


# ------------------------------------------------------------------------------ the Team API
def test_the_team_api_gives_and_takes_roles_rights_and_links(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "FAKE", True)
    from donna.app import app
    app.state.db_path = tmp_path / "api.db"
    with TestClient(app) as c:
        r = c.post("/api/v1/team/members", json={"name": "Sanket", "title": "Brand", "role": "lead"})   # no number: joins by link
        assert r.status_code == 200 and r.json()["role"] == "lead" and r.json()["reachable"] is False
        sanket = r.json()["contact_id"]
        t = c.get("/api/v1/team").json()
        assert [x["id"] for x in t["roles"]] == ["admin", "lead", "member", "intern"] and t["role_rights"]["lead"]["meetings"] == "approval"
        assert {x["key"] for x in t["rights"]} == set(roles.BY_KEY) and t["telegram"] == {"connected": False, "username": "", "owner_linked": False}
        me = t["team"][0]
        assert (me["role_label"], me["limit"], me["used_today"], me["invite_expires"]) == ("Lead", 80, 0, None)
        assert c.patch(f"/api/v1/team/members/{sanket}", json={"switches": {"meetings": "off"}}).json()["switches"] == {"meetings": "off"}
        assert c.patch(f"/api/v1/team/members/{sanket}", json={"role": "captain"}).status_code == 400
        assert c.patch(f"/api/v1/team/members/{sanket}", json={"switches": {"meetings": 5}}).status_code == 400
        r = c.put("/api/v1/team/roles", json={"roles": {"lead": {"limit": 60, "private": True}}})
        assert r.status_code == 200 and r.json()["role_rights"]["lead"]["limit"] == 60
        assert c.put("/api/v1/team/roles", json={"roles": {"lead": {"limit": 5000}}}).status_code == 400
        assert c.get("/api/v1/team").json()["team"][0]["limit"] == 60
        # links need the bot: without it the page says what to do
        assert c.post(f"/api/v1/team/members/{sanket}/invite").status_code == 400
        store = app.state.store
        store.execute("INSERT INTO channels (id, type, display_name, enabled, status, config, created_at, updated_at) VALUES "
                      "('telegram','telegram','Telegram',1,'connected',?,?,?)", (json.dumps({"username": "donna_team_bot"}), time.time(), time.time()))
        link = c.post(f"/api/v1/team/members/{sanket}/invite").json()
        assert link["link"].startswith("https://t.me/donna_team_bot?start=") and link["expires_at"] > time.time() + 6 * 86400
        code = link["link"].split("start=")[1]
        assert roles.claim(store, code, "telegram", "4242", "Sanket")["contact"]["id"] == sanket
        assert c.get("/api/v1/team").json()["team"][0]["channels"] == ["telegram"]
        mine = c.post("/api/v1/team/owner-link").json()["link"].split("start=")[1]     # there was no owner contact yet: one is made
        assert roles.claim(store, mine, "telegram", "1", "Me")["kind"] == "owner" and c.get("/api/v1/team").json()["telegram"]["owner_linked"]
        assert c.put("/api/v1/team/workspace", json={"name": "Acme Studio"}).json()["agent_line"] == "the AI agent at Acme Studio"
