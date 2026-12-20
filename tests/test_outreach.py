"""Messages Donna starts herself: when the owner says "ask Rahul …" in chat, and when a scheduled task
messages a contact.

What must hold (each was wrong in the 8 Dec 2026 run that messaged Jyotiraditya and Sanket):
- Donna writes in her own voice. "Message from <owner>:" appears only when the owner explicitly asked
  to pass on their own words (`from_owner`).
- She says who she is once per chat, in one line, without "How can I help you?".
- A scheduled task's report ("I've sent …") goes to the owner, never to the contact; the contact gets
  exactly one message.
"""
import json
import time
import uuid
from datetime import datetime, timezone

import pytest

from donna import agent, contacts, identity, llm, runtime_tools, tasks
from test_channels import FakeChannel, Notes, contact, deliver, fake_llm, hub, incoming, mgr  # noqa: F401
from test_tasks import FakeNotifier, RowPg, row, service

pytestmark = pytest.mark.usefixtures("fake_llm")
ASK = "Hi JK, could you share your schedule and availability for tomorrow?"


def script(monkeypatch, *steps):
    """The model's turns, in order: a string is a reply, a (tool, args) pair is a tool call."""
    calls, it = [], iter(steps)

    async def turn(settings, messages, tools):
        calls.append({"messages": list(messages), "tools": [t["function"]["name"] for t in tools]})
        step = next(it)
        if isinstance(step, tuple):
            yield "tool_calls", [{"id": f"c{len(calls)}", "name": step[0], "arguments": json.dumps(step[1])}]
        else:
            yield "delta", step
    monkeypatch.setattr(llm, "turn", turn)
    return calls


@pytest.fixture
def tools(mgr, store):
    runtime_tools.services.store, runtime_tools.services.channels = store, mgr
    yield
    runtime_tools.services.store = runtime_tools.services.channels = None


async def send(store, **args):
    return await runtime_tools.call(runtime_tools.find("send_message"), args, None, store)


def texts(to="111"):
    return [m.text for m in FakeChannel.sent if m.recipient_id == to]


def jk(store, **extra):
    c = contact(store, name="Jyotiraditya", initiate="on")
    return contacts.update(store, c["id"], {"address_as": "JK", **extra})


def ai_task(c, prompt="Send a WhatsApp message to Jyotiraditya asking for his complete schedule and availability for tomorrow.",
            mode="auto", **payload):
    return row(type="ai_task", title="Ask Jyotiraditya for tomorrow's schedule",
               payload={"prompt": prompt, "permission_mode": mode, **({"deliver_contact_id": c["id"]} if c else {}), **payload})


async def run(store, hub, mgr, r, notifier=None):
    svc = service(store, pg=RowPg(r), hub=hub, notifier=notifier or FakeNotifier())
    svc.channels = mgr
    return await svc.execute(str(r["id"]), str(uuid.uuid4()), datetime.now(timezone.utc), "run")


# ------------------------------------------------------------------------------ "ask Rahul …" from chat
async def test_donna_asks_in_her_own_voice(tools, store):
    jk(store)
    ok, out = await send(store, contact="Jyotiraditya", text=ASK)
    assert ok and "Sent to Jyotiraditya" in out
    assert texts() == [f"Hello JK! I'm Donna, an AI agent working with Yashraj.\n\n{ASK}"]
    assert "Message from" not in texts()[0] and "How can I help" not in texts()[0]


async def test_the_owners_own_words_are_attributed_only_when_asked(tools, store):
    jk(store)
    aai = contact(store, name="Aai", sender="222")
    contacts.update(store, aai["id"], {"language": "Marathi", "script": "latin"})
    await send(store, contact="Jyotiraditya", text="Running 10 minutes late", from_owner=True)
    assert texts()[0].endswith("Message from Yashraj: Running 10 minutes late")
    await send(store, contact="Aai", text="Jevlis ka?", from_owner="true")  # however the model writes the flag
    assert texts("222")[0].endswith("Yashraj cha message: Jevlis ka?")
    await send(store, contact="Aai", text="Yashraj will call you at 6.", from_owner=True)
    assert texts("222")[1] == "Yashraj will call you at 6."  # already names him: no second attribution
    for off in (False, "false", None, "", 0):
        FakeChannel.sent.clear()
        await send(store, contact="Jyotiraditya", text="Are you free for a call?", from_owner=off)
        assert texts() == ["Are you free for a call?"]


async def test_she_introduces_herself_once_per_chat(tools, store):
    c = jk(store)
    await send(store, contact="Jyotiraditya", text=ASK)
    await send(store, contact="Jyotiraditya", text="Also, are you free for a call in 15 minutes?")
    assert texts()[1] == "Also, are you free for a call in 15 minutes?"
    conv = store.row("SELECT * FROM channel_conversations WHERE contact_id=?", (c["id"],))

    def age(days):
        t = time.time() - days * 86400
        store.execute("UPDATE channel_conversations SET introduced_at=? WHERE id=?", (t, conv["id"]))
        store.execute("UPDATE channel_messages SET created_at=? WHERE channel_conversation_id=?", (t, conv["id"]))
    age(5)  # the next evening, next week: still no second introduction
    await send(store, contact="Jyotiraditya", text="Good evening JK, what's your schedule tomorrow?")
    assert texts()[2] == "Good evening JK, what's your schedule tomorrow?"
    age(31)  # only after a month of silence
    await send(store, contact="Jyotiraditya", text="Hi JK, are you around this week?")
    assert texts()[3].startswith("Hello JK! I'm Donna") and texts()[3].count("Donna") == 1


async def test_a_custom_introduction_loses_its_question_when_donna_writes_first(tools, store):
    c = jk(store, intro_message="Hello JK 👋\nI am Donna, Yashraj's personal AI assitant.\nHow can I help you.")
    assert identity.opening(c, store.settings(), store) == "Hello JK 👋 I am Donna, Yashraj's personal AI assitant."
    await send(store, contact="Jyotiraditya", text=ASK)
    assert texts() == [f"Hello JK 👋 I am Donna, Yashraj's personal AI assitant.\n\n{ASK}"]
    await send(store, contact="Jyotiraditya", text="Thanks!")
    assert texts()[1] == "Thanks!"  # the misspelt custom introduction still counts as introduced


def test_openings_in_each_language(store):
    s = {"owner_name": "Yashraj"}
    aai = contacts.create(store, "Aai", language="Marathi", script="latin", relationship="family", address_as="Aai")
    assert identity.opening(aai, s) == "Namaskar Aai! Mi Donna, Yashraj sobat kaam karnari AI agent boltey."
    deva = contacts.create(store, "Baba", language="Hindi", script="devanagari")
    assert identity.opening(deva, s) == "नमस्ते Baba! मैं Donna, Yashraj के साथ काम करने वाली AI एजेंट हूँ।"
    client = contacts.create(store, "Rahul", relationship="client")
    assert identity.opening(client, s) == "Hello Rahul! This is Donna, an AI agent working with Yashraj."
    plain = contacts.create(store, "Meera", intro_message="Good evening from Yashraj's office.")
    assert identity.opening(plain, s) == "Good evening from Yashraj's office."  # never names Donna: sent as written
    for c in (aai, deva, client):
        assert identity.introduces_herself(identity.opening(c, s) + "\n\nA question", identity.introduction(c, s))


async def test_their_answer_is_not_met_with_another_introduction(tools, mgr, store):
    jk(store)
    await send(store, contact="Jyotiraditya", text=ASK)
    await deliver(mgr, incoming("Free after 7 pm", name="Jyotiraditya"))
    assert len(texts()) == 2 and "I'm Donna" not in texts()[1]


async def test_nothing_is_sent_while_donna_is_off(tools, store):
    jk(store)
    store.set_settings(messaging_enabled=False)
    ok, out = await send(store, contact="Jyotiraditya", text=ASK)
    assert not ok and "switched off" in out and texts() == []


async def test_unknown_or_unreachable_people_are_reported_not_guessed(tools, store):
    assert (await send(store, contact="Nobody", text="Hi")) == (False, "Error: no contact matches that name.")
    contacts.create(store, "Offline", mode="auto")  # no WhatsApp/Telegram identity
    ok, out = await send(store, contact="Offline", text="Hi")
    assert not ok and "no identity" in out
    jk(store)
    assert not (await send(store, contact="Jyotiraditya", text="  "))[0] and texts() == []


def test_the_owner_prompt_and_tool_say_how_to_write_to_people(store):
    store.set_settings(owner_name="Yashraj")
    prompt = agent.system_prompt(store.settings())
    assert "as Donna, the AI agent working with Yashraj, in your own voice" in prompt and "from_owner" in prompt
    assert "never put send_message in it" in prompt
    tool = runtime_tools.find("send_message")
    assert tool.confirm and "from_owner" in tool.schema["properties"] and "own voice" in tool.description
    assert tool.schema["required"] == ["contact", "text"]


# ------------------------------------------------------------------------------ scheduled tasks that message a contact
async def test_a_scheduled_question_reaches_the_contact_once_and_the_report_stays_with_the_owner(store, hub, mgr, monkeypatch):
    c = jk(store)
    calls = script(monkeypatch, ASK)
    notifier = FakeNotifier()
    out = await run(store, hub, mgr, ai_task(c), notifier)
    assert out["success"] and out["status"] == "succeeded"
    assert texts() == [f"Hello JK! I'm Donna, an AI agent working with Yashraj.\n\n{ASK}"]
    asked = calls[0]["messages"][-1]["content"]
    assert "Your reply to this is sent, exactly as you write it" in asked and 'address them as "JK"' in asked
    assert "send_message" not in calls[0]["tools"]  # the reply is the message; it can't send a second one
    note = notifier.sent[0][0]
    assert note.full_text == f"Sent to Jyotiraditya:\n{ASK}" and out["result"].startswith("Sent to Jyotiraditya:")
    assert not any("Sent to Jyotiraditya" in t or "I've sent" in t for t in texts())


async def test_the_next_nights_run_does_not_introduce_her_again(store, hub, mgr, monkeypatch):
    c = jk(store)
    script(monkeypatch, ASK, "Good evening JK, what does tomorrow look like for you?")
    r = ai_task(c)
    await run(store, hub, mgr, r)
    await run(store, hub, mgr, r)
    assert texts()[1] == "Good evening JK, what does tomorrow look like for you?"


async def test_a_run_that_still_tries_send_message_cannot_double_send(store, hub, mgr, monkeypatch):
    c = jk(store)
    script(monkeypatch, ("send_message", {"contact": "Jyotiraditya", "text": "Could you share your schedule?"}), ASK)
    out = await run(store, hub, mgr, ai_task(c))
    assert out["success"] and texts() == [f"Hello JK! I'm Donna, an AI agent working with Yashraj.\n\n{ASK}"]
    ev = store.messages(out["conversation_id"])[-1]["tool_events"][0]
    assert ev["name"] == "send_message" and ev["status"] == "error" and "unknown or disabled" in ev["preview"]


async def test_nothing_to_send_goes_to_the_owner_only(store, hub, mgr, monkeypatch):
    c = jk(store)
    script(monkeypatch, f"{tasks.NOTHING_TO_SEND}: the calendar isn't connected, so I can't list tomorrow's meetings.")
    notifier = FakeNotifier()
    out = await run(store, hub, mgr, ai_task(c), notifier)
    assert not out["success"] and not out["retryable"] and texts() == []
    note = notifier.sent[0][0]
    assert "not sent to Jyotiraditya" in note.title and "calendar isn't connected" in note.full_text
    script(monkeypatch, "   ")  # an empty reply is not a message either
    assert not (await run(store, hub, mgr, ai_task(c)))["success"] and texts() == []


async def test_a_step_that_needs_approval_sends_the_contact_nothing(store, hub, mgr, monkeypatch):
    c = jk(store)
    script(monkeypatch, ("create_event", {"summary": "Prep", "start_time": "2026-10-01T09:00", "end_time": "2026-10-01T09:30"}),
           "I couldn't create the event without approval.")
    notifier = FakeNotifier()
    out = await run(store, hub, mgr, ai_task(c, mode="manual"), notifier)
    assert out["status"] == "approval_required" and texts() == []
    assert "needs your approval" in notifier.sent[0][0].title


async def test_a_task_without_a_delivery_contact_reports_to_the_owner_only(store, hub, mgr, monkeypatch, tools):
    jk(store)
    report = "I've sent Jyotiraditya a WhatsApp message asking for his schedule. He hasn't replied yet."
    calls = script(monkeypatch, ("send_message", {"contact": "Jyotiraditya", "text": ASK}), report)
    notifier = FakeNotifier()
    out = await run(store, hub, mgr, ai_task(None), notifier)
    assert out["success"] and "send_message" in calls[0]["tools"]
    assert texts() == [f"Hello JK! I'm Donna, an AI agent working with Yashraj.\n\n{ASK}"]  # once, in her voice
    assert notifier.sent[0][0].full_text == report  # the report: Donna's notifications, not his WhatsApp


async def test_a_fixed_reminder_to_a_contact_is_sent_as_written(store, hub, mgr):
    c = jk(store)
    r = row(payload={"message": "JK, standup in 10 minutes.", "deliver_contact_id": c["id"]})
    out = await run(store, hub, mgr, r)
    assert out["success"] and texts() == ["Hello JK! I'm Donna, an AI agent working with Yashraj.\n\nJK, standup in 10 minutes."]
    await run(store, hub, mgr, r)
    assert texts()[1] == "JK, standup in 10 minutes."


async def test_a_task_cannot_message_someone_who_does_not_allow_it(store, hub, mgr, monkeypatch):
    c = contact(store, name="Jyotiraditya")  # "Message them first" is off
    calls = script(monkeypatch, ASK)
    out = await run(store, hub, mgr, ai_task(c))
    assert not out["success"] and "doesn't allow Donna to message them first" in out["result"]
    assert texts() == [] and calls == []  # refused before the model is called


async def test_a_task_delivered_to_the_owner_is_not_treated_as_a_message_to_a_contact(store, hub, mgr, monkeypatch):
    me = contact(store, name="Yashraj", sender="999")
    contacts.set_owner(store, me["id"])
    calls = script(monkeypatch, "Tomorrow: two meetings, both after 8 pm.")
    out = await run(store, hub, mgr, ai_task(me, prompt="Summarise tomorrow's meetings."))
    assert out["success"] and texts("999") == ["Tomorrow: two meetings, both after 8 pm."]
    assert "Your reply to this is sent" not in calls[0]["messages"][-1]["content"]


async def test_scheduling_a_reminder_for_a_contact_needs_the_words_to_send(store, monkeypatch):
    from tools import schedule_tools
    made = []

    class Svc:
        def __init__(self):
            self.store = store

        async def create(self, data):
            made.append(data)
            return {"id": "t1", "title": data["title"], "type": data["type"], "recurrence_type": "once",
                    "recurrence_rule": None, "status": "scheduled", "next_run_at": None, "timezone": "UTC"}
    monkeypatch.setattr(tasks, "service", Svc())
    c = jk(store)
    fn = getattr(schedule_tools.schedule_task, "fn", schedule_tools.schedule_task)
    out = await fn(title="Ask JK for his schedule", when="in 30 minutes", deliver_to="Jyotiraditya")
    assert out.startswith("Error: A reminder sent to a contact needs `message`") and made == []
    out = await fn(title="Ask JK for his schedule", when="in 30 minutes", deliver_to="Jyotiraditya", message=ASK)
    assert out.startswith("Scheduled:") and made[0]["message"] == ASK and made[0]["deliver_contact_id"] == c["id"]
    out = await fn(title="Ask JK for his schedule", when="in 30 minutes", kind="ai_task", deliver_to="Jyotiraditya",
                   prompt="Ask JK for his schedule and availability for tomorrow")
    assert out.startswith("Scheduled:") and made[1]["message"] == "" and made[1]["type"] == "ai_task"
    out = await fn(title="Stretch", when="in 30 minutes")  # a reminder for the owner still uses its title
    assert made[2]["message"] == "Stretch" and "deliver_contact_id" not in made[2]
