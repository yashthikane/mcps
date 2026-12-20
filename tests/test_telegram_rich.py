"""Telegram as Donna uses it: formatted text, choices and approvals as buttons, taps, typing, polls, shortcuts.
The formatter is donna/channels/tg_format.py; the pipeline is ChannelManager (send_text, _owner_turn, _group)."""
import json

import httpx
import pytest

from donna import approvals, boards, contacts, groups, identity, llm, permissions, roles, vault
from donna.channels import tg_format
from donna.channels.base import OutgoingMessage
from test_boards import mgr_of, team, texts  # noqa: F401
from test_channels import FakeChannel, contact, count_llm_calls, deliver, fake_llm, hub, incoming, mgr  # noqa: F401
from test_groups import GROUP, added, gmsg, room  # noqa: F401
from test_telegram import TOKEN, FakeBotAPI, channel

pytestmark = pytest.mark.usefixtures("fake_llm")


# ---------------------------------------------------------------- Markdown → what Telegram shows

def test_markdown_becomes_telegram_html():
    html = tg_format.to_html("📋 **Grace Plastofab**\n\nStage: *Discussion*, see `#12`\n- Move to the **next stage**\n  - nested a_b_c 2*3*4\n"
                             "> Sneha: by **Friday**\n> ok\n\n## Next <steps> & more\n[board](https://x.test/a_b?c=1&d=2) ~~old~~\n```\nx <b>\n```")
    assert "📋 <b>Grace Plastofab</b>" in html and "<i>Discussion</i>" in html and "<code>#12</code>" in html
    assert "• Move to the <b>next stage</b>" in html and "    ◦ nested a_b_c 2*3*4" in html           # nothing eaten inside words
    assert "<blockquote>Sneha: by <b>Friday</b>\nok</blockquote>" in html
    assert "<b>Next &lt;steps&gt; &amp; more</b>" in html                                           # a heading is a bold line; text is escaped
    assert '<a href="https://x.test/a_b?c=1&amp;d=2">board</a> <s>old</s>' in html and "<pre>x &lt;b&gt;</pre>" in html
    plain = tg_format.to_plain("**Title**\n\n- one *two*\n## Head\n`code` [a](https://x.test)")
    assert plain == "Title\n\n• one two\nHead\ncode a (https://x.test)"


def test_choices_and_commands_are_read_out_of_the_text():
    text, options = identity.split_options("Which one?\n\n[[Add a task]]\n- [[Move to next stage]]\n[[add a task]] [[Book a meeting]]")
    assert text == "Which one?" and options == ["Add a task", "Move to next stage", "Book a meeting"]
    assert identity.split_options("Nothing to pick [here].") == ("Nothing to pick [here].", [])
    asked = 'Needs your OK (K7Q2): Send the mail\nReply "approve K7Q2" or "reject K7Q2".'
    assert identity.command_options(asked) == ["✅ Approve K7Q2", "✖️ Reject K7Q2"]
    assert identity.command_options('Reply "approve plan" to book them. Or “decline M12”.') == ["✅ Approve plan", "✖️ Decline M12"]
    assert identity.command_options("I approve of this plan") == []
    assert tg_format.keyboard(["A", "B", "C"])["inline_keyboard"] == [[{"text": "A", "callback_data": "r:0"}, {"text": "B", "callback_data": "r:1"}],
                                                                       [{"text": "C", "callback_data": "r:2"}]]
    assert len(tg_format.keyboard(["A rather long choice to make", "B"])["inline_keyboard"]) == 2


# ---------------------------------------------------------------- the adapter

class Api(FakeBotAPI):
    """Also answers the methods the richer adapter uses; `refuse_html` makes Telegram reject formatted text."""
    refuse_html = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content or b"{}")
        if method == "sendMessage" and self.refuse_html and body.get("parse_mode"):
            self.requests.append((method, body))
            return httpx.Response(400, json={"ok": False, "error_code": 400, "description": "Bad Request: can't parse entities: unclosed tag"})
        if method in ("sendChatAction", "setMessageReaction", "answerCallbackQuery", "editMessageReplyMarkup", "setMyCommands",
                      "setMyDescription", "setMyShortDescription"):
            self.requests.append((method, body))
            return httpx.Response(200, json={"ok": True, "result": True})
        if method == "sendPoll":
            self.requests.append((method, body))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 77}})
        return super().__call__(request)


@pytest.fixture
def tg():
    api = Api([])
    ch, saved = channel(api, config={"username": "donna_bot", "bot_id": 7})
    vault.set("telegram_bot_token", TOKEN)
    yield ch, api, saved
    vault.delete("telegram_bot_token")


async def test_telegram_sends_formatted_text_with_buttons_and_falls_back_to_plain(tg):
    ch, api, _ = tg
    assert ch.buttons and "CHOICES ARE BUTTONS" in ch.style and ch.format_text(" **x** ") == "**x**" and ch.plain("**x**\n- y") == "x\n• y"
    res = await ch.send(OutgoingMessage(channel_id="telegram", recipient_id="42", text="✅ **Done**\n- one", metadata={"options": ["Add a task", "Next stage"]}))
    sent = api.requests[-1][1]
    assert res.ok and sent["text"] == "✅ <b>Done</b>\n• one" and sent["parse_mode"] == "HTML"
    assert sent["reply_markup"] == {"inline_keyboard": [[{"text": "Add a task", "callback_data": "r:0"}], [{"text": "Next stage", "callback_data": "r:1"}]]}
    api.refuse_html = True
    res = await ch.send(OutgoingMessage(channel_id="telegram", recipient_id="42", text="**Done** <3", metadata={"options": ["Ok"]}))
    again = api.requests[-1][1]
    assert res.ok and again["text"] == "Done <3" and "parse_mode" not in again and again["reply_markup"]   # the words still arrive


async def test_a_tapped_choice_is_their_message_and_the_buttons_go(tg):
    ch, api, _ = tg
    def tap(index, chat_type="private", chat_id=42):
        return {"update_id": 1, "callback_query": {"id": "q1", "data": f"r:{index}", "from": {"id": 42, "first_name": "Asha"}, "message": {
            "message_id": 50, "chat": {"id": chat_id, "type": chat_type, "title": "Kaveri team"},
            "reply_markup": tg_format.keyboard(["✅ Approve K7Q2", "✖️ Reject K7Q2", "Add a task"])}}}
    m = await ch._event(tap(0))
    assert (m.message_type, m.text, m.sender_id, m.chat_id, m.metadata) == ("text", "Approve K7Q2", "42", "42", {"tapped": True})
    methods = [name for name, _ in api.requests]
    assert methods == ["answerCallbackQuery", "editMessageReplyMarkup"]
    assert api.requests[-1][1]["reply_markup"] == {"inline_keyboard": [[{"text": "✅ ✅ Approve K7Q2", "callback_data": "x"}]]}
    in_group = await ch._event(tap(2, "supergroup", -500))                     # in a group: the tapper is the one asking
    assert in_group.text == "Add a task" and in_group.chat_id == "-500" and in_group.sender_id == "42"
    assert in_group.metadata["group"] and in_group.metadata["addressed"] and in_group.metadata["tapped"]
    assert await ch._event(tap(9)) is None                                     # not one of the buttons
    dead = tap(0)
    dead["callback_query"]["data"] = "x"                                       # the ticked button left behind: answered, nothing else
    assert await ch._event(dead) is None


async def test_typing_reaction_poll_and_the_bots_profile(tg):
    ch, api, saved = tg
    await ch.typing("42")
    await ch.react("-500", "40", "👀")
    await ch.react("-500", "tap:q1", "👀")                                     # not a real message: nothing sent
    res = await ch.send_poll("-500", "Lunch on Friday?", ["Yes", "No"], multi=False)
    assert res.ok and api.requests == [
        ("sendChatAction", {"chat_id": "42", "action": "typing"}),
        ("setMessageReaction", {"chat_id": "-500", "message_id": 40, "reaction": [{"type": "emoji", "emoji": "👀"}]}),
        ("sendPoll", {"chat_id": "-500", "question": "Lunch on Friday?", "is_anonymous": False, "options": [{"text": "Yes"}, {"text": "No"}],
                      "allows_multiple_answers": False})]
    api.requests.clear()
    await ch._set_profile()
    assert [m for m, _ in api.requests] == ["setMyShortDescription", "setMyDescription", "setMyCommands", "setMyCommands"]
    assert api.requests[2][1]["scope"] == {"type": "default"} and api.requests[3][1]["scope"] == {"type": "all_group_chats"}
    assert saved["profile"] == 1 and "Yashraj" not in json.dumps(api.requests)   # a bot's profile is public: no names


# ---------------------------------------------------------------- the pipeline

@pytest.fixture
def buttons(monkeypatch):
    """The test channel behaves like Telegram: buttons and its own reply style."""
    monkeypatch.setattr(FakeChannel, "buttons", True)
    monkeypatch.setattr(FakeChannel, "style", tg_format.STYLE)
    typed = []

    async def typing(self, chat_id):
        typed.append(chat_id)
    monkeypatch.setattr(FakeChannel, "typing", typing)
    return typed


def model_says(monkeypatch, reply):
    seen = {}

    async def model(api_key, model, messages, tools, effort="medium"):
        seen["prompt"] = messages[0]["content"]
        seen["asked"] = next(m["content"] for m in reversed(messages) if m["role"] == "user")
        yield "delta", reply
    monkeypatch.setattr(llm, "stream_turn", model)
    return seen


async def test_donnas_choices_become_buttons_and_a_list_where_there_are_none(team, store, monkeypatch, buttons):
    seen = model_says(monkeypatch, "📋 **Kaveri Clinics**\n\nWhat would you like to update?\n\n[[Add a task]]\n[[Move to next stage]]")
    await deliver(mgr_of(team), incoming("update the board", sender="202", name="Sneha"))
    sent = [m for m in FakeChannel.sent if m.recipient_id == "202"][-1]
    assert sent.metadata == {"options": ["Add a task", "Move to next stage"]} and "[[" not in sent.text and "What would you like to update?" in sent.text
    assert buttons == ["202"]                                                    # "typing…" while she worked
    assert "FORMAT FOR TELEGRAM" in seen["prompt"] and "One or two sentences" not in seen["prompt"]   # a teammate gets the channel's style
    tapped = incoming("Add a task", sender="202", name="Sneha")
    tapped.metadata = {"tapped": True}
    await deliver(mgr_of(team), tapped)
    assert seen["asked"] == "Add a task"                                         # the tap is simply what she said
    monkeypatch.setattr(FakeChannel, "buttons", False)                           # a channel without buttons: the same choices, as a list
    await deliver(mgr_of(team), incoming("update the board", sender="202", name="Sneha"))
    sent = [m for m in FakeChannel.sent if m.recipient_id == "202"][-1]
    assert not sent.metadata.get("options") and sent.text.endswith("- Add a task\n- Move to next stage")


async def test_people_outside_the_team_keep_the_plain_short_style(team, store, monkeypatch, buttons):
    contact(store, name="Meera", sender="401")
    seen = model_says(monkeypatch, "Sure.")
    await deliver(mgr_of(team), incoming("hello", sender="401", name="Meera"))
    assert "FORMAT FOR TELEGRAM" not in seen["prompt"] and "One or two sentences" in seen["prompt"]


async def test_the_owner_approves_with_a_tap(team, store, monkeypatch, buttons):
    await mgr_of(team).notify_owner("Suggested reply to Meera", 'Meera: hi\nDonna: Hello!\n\nReply "approve K7Q2" to send it, or "reject K7Q2".')
    sent = [m for m in FakeChannel.sent if m.recipient_id == "999"][-1]
    assert sent.metadata == {"options": ["✅ Approve K7Q2", "✖️ Reject K7Q2"]} and '"approve K7Q2"' in sent.text
    calls = count_llm_calls(monkeypatch)
    tapped = incoming("Approve K7Q2", sender="999", name="Yashraj")              # what the adapter makes of the tap
    tapped.metadata = {"tapped": True}
    await deliver(mgr_of(team), tapped)
    assert not calls and "K7Q2" in texts("999")[-1]                              # parsed in code as "approve K7Q2" (here: no such request)


async def test_the_owners_shortcuts(team, store, monkeypatch, buttons):
    menus = []

    async def set_commands(self, chat_id, commands):
        menus.append((chat_id, [c for c, _ in commands]))
    monkeypatch.setattr(FakeChannel, "set_commands", set_commands)
    calls = count_llm_calls(monkeypatch)
    await deliver(mgr_of(team), incoming("/help", sender="999", name="Yashraj"))
    sent = [m for m in FakeChannel.sent if m.recipient_id == "999"][-1]
    assert "You're the super admin here, Yashraj" in sent.text and "/boards · Your client boards" in sent.text
    assert sent.metadata["options"] == ["📅 /today", "📋 /boards", "👥 /team", "⏰ /tasks"]
    assert menus == [("999", ["today", "boards", "team", "tasks", "status", "help"])]        # his "/" list, set once
    boards.set_availability(store, team.sneha, (boards.today(store.settings()) + __import__("datetime").timedelta(days=1)).isoformat(), [[1140, 1260]], "7 to 9")
    await deliver(mgr_of(team), incoming("/team", sender="999", name="Yashraj"))
    assert "Free on" in texts("999")[-1] and "Sneha Patil: 7" in texts("999")[-1] and "Rohan Kulkarni" in texts("999")[-1]
    await deliver(mgr_of(team), incoming("/status", sender="999", name="Yashraj"))
    sent = [m for m in FakeChannel.sent if m.recipient_id == "999"][-1]
    assert "Your status: 🟢 Available" in sent.text and "🔕 status dnd" in sent.metadata["options"]
    await deliver(mgr_of(team), incoming("status dnd", sender="999", name="Yashraj"))          # what tapping that button sends
    assert texts("999")[-1].startswith("Status set: 🔕") and not calls and len(menus) == 1
    seen = model_says(monkeypatch, "Here they are.")
    await deliver(mgr_of(team), incoming("/boards", sender="999", name="Yashraj"))             # a shortcut for a question
    assert seen["asked"].startswith("Show my client boards") and "FORMAT FOR TELEGRAM" in seen["prompt"]


async def test_an_unlinked_account_is_told_once_to_use_its_invite_link(mgr, store, monkeypatch, buttons):
    calls = count_llm_calls(monkeypatch)

    def tg_message(text):
        m = incoming(text, sender="808", name="Someone")
        m.channel_type = "telegram"
        return m
    await deliver(mgr, tg_message("/start"), tg_message("/start"), tg_message("hi"), tg_message("/help"))
    said = [m.text for m in FakeChannel.sent if m.recipient_id == "808"]
    assert len(said) == 1 and "isn't linked" in said[0] and "invite link" in said[0] and not calls
    known = contact(store, mode="disabled", sender="809", name="Switched off")   # a saved contact the owner switched off: silence
    m = incoming("/start", sender="809", name="Switched off")
    m.channel_type = "telegram"
    await deliver(mgr, m)
    assert not [x for x in FakeChannel.sent if x.recipient_id == "809"] and known


async def test_a_poll_in_a_group_needs_the_right(team, store, room, monkeypatch):
    polls = []

    async def send_poll(self, chat_id, question, options, multi=False):
        polls.append((chat_id, question, options, multi))
        from donna.channels.base import SendResult
        return SendResult(ok=True, external_id="p1")
    monkeypatch.setattr(FakeChannel, "send_poll", send_poll)
    await added(team)
    seen = await room(gmsg("poll: lunch on Friday?"), ("poll", {"question": "Lunch on Friday?", "options": ["Yes", "No", "Yes"]}))
    assert polls == [(GROUP, "Lunch on Friday?", ["Yes", "No"], False)] and "posted" in seen["results"][0]
    assert "Donna: Poll: Lunch on Friday? (Yes / No)" in groups.lines(store, groups.get(store, "fake", GROUP), 0, 5000)
    seen = await room(gmsg("poll"), ("poll", {"question": "x", "options": ["only one"]}))
    assert seen["results"][0].startswith("Error") and len(polls) == 1
    roles.set_member(store, team.sneha, switches={"polls": False})
    seen = await room(gmsg("status?"))
    assert "poll" not in seen["tools"] and "poll" in permissions.TEAM_TOOLS
    assert roles.DEFAULTS["intern"]["polls"] is False and roles.BY_KEY["polls"]["kind"] == "switch"


async def test_a_long_answer_is_cut_between_paragraphs(mgr):
    ch = mgr.adapter("fake")
    para = "word " * 150
    pieces = ch.chunks("\n\n".join([para.strip()] * 12))
    assert len(pieces) > 1 and all(len(p) <= ch.max_text for p in pieces) and all(p.startswith("word") and p.endswith("word") for p in pieces)
    assert ch.chunks("short") == ["short"] and ch.chunks("") == [""]
    assert "".join(ch.chunks("x" * 9000)) == "x" * 9000                          # no place to cut: nothing is lost
