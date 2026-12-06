"""Pakka (shared expenses) through its Splitwise-style API: split maths, names, and what roommates can reach."""
import asyncio
import json

import httpx
import pytest

import test_channels as tc
from donna import agent, approvals, contacts, expense_drafts, llm, pakka, permissions, vault
from test_channels import fake_llm, hub, mgr  # noqa: F401 - fixtures

REAL_CLIENT = httpx.AsyncClient
URL, KEY = "http://127.0.0.1:8770", "k" * 32


def _user(pid, first, last=None, **extra):
    return {"id": pid, "first_name": first, "last_name": last, **extra}


class FakePakka:
    """Just enough of Pakka's /api/v3.0 to check what Donna sends."""

    def __init__(self):
        self.sent: list[tuple[str, str, dict, dict]] = []
        self.expenses: dict[str, dict] = {}
        self.friends = [_user("c-rahul", "Rahul", "Sharma", balance=[{"currency_code": "INR", "amount": "450.00"}]),
                        _user("c-priya", "Priya", balance=[])]
        flat = [_user("me", "Yashraj", "Thikane", balance=[{"currency_code": "INR", "amount": "450.00"}]),
                _user("c-rahul", "Rahul", "Sharma", balance=[{"currency_code": "INR", "amount": "-450.00"}])]
        self.groups = [
            {"id": "g-flat", "name": "Flat 402", "simplify_by_default": True, "members": flat,
             "simplified_debts": [{"from": "c-rahul", "to": "me", "amount": "450.00"}], "original_debts": []},
            {"id": "g-goa", "name": "Goa trip", "simplify_by_default": True, "members": [_user("me", "Yashraj", "Thikane"), _user("c-priya", "Priya")],
             "simplified_debts": [], "original_debts": []},
        ]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {KEY}"
        path = request.url.path.removeprefix("/api/v3.0")
        body = json.loads(request.content) if request.content else {}
        self.sent.append((request.method, path, body, dict(request.headers)))
        if path == "/get_current_user":
            return httpx.Response(200, json={"user": _user("me", "Yashraj", "Thikane")})
        if path == "/get_friends":
            return httpx.Response(200, json={"friends": self.friends})
        if path == "/get_groups":
            return httpx.Response(200, json={"groups": self.groups})
        if path == "/get_categories":
            return httpx.Response(200, json={"categories": [{"id": "cat-food", "name": "Food", "subcategories": [{"id": "cat-groc", "name": "Groceries"}]}]})
        if path == "/get_expenses":
            return httpx.Response(200, json={"expenses": list(self.expenses.values())})
        if path.startswith("/get_expense/"):
            e = self.expenses.get(path.rsplit("/", 1)[1])
            return httpx.Response(200, json={"expense": e}) if e else httpx.Response(404, json={"errors": {"base": ["not found"]}})
        if path == "/create_expense":
            if body["description"] == "refuse me":
                return httpx.Response(200, json={"expenses": [], "errors": {"base": ["Paid shares must add up to the cost."]}})
            e = {"id": f"e{len(self.expenses) + 1}", "date": body.get("date", "2026-12-06T12:00:00+05:30"), "repeats": False,
                 "payment": body.get("payment") == "true", **{k: body[k] for k in ("description", "cost", "group_id")}, "users": body["users"]}
            self.expenses[e["id"]] = e
            return httpx.Response(200, json={"expenses": [e], "errors": {}})
        if path.startswith("/update_expense/"):
            e = self.expenses[path.rsplit("/", 1)[1]]
            e.update(body)
            return httpx.Response(200, json={"expenses": [e], "errors": {}})
        if path.startswith("/delete_expense/"):
            self.expenses.pop(path.rsplit("/", 1)[1])
            return httpx.Response(200, json={"success": True, "errors": {}})
        if path == "/create_friend":
            return httpx.Response(200, json={"friend": _user("c-new", body["user_first_name"])})
        return httpx.Response(404, json={"errors": {"base": ["not found"]}})

    def last(self, path):
        return next(b for m, p, b, h in reversed(self.sent) if p == path)


@pytest.fixture
def pakka_api(monkeypatch):
    api = FakePakka()
    monkeypatch.setattr(pakka.httpx, "AsyncClient", lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(api), **kw))
    vault.set(vault.PAKKA_URL, URL)
    vault.set(vault.PAKKA_KEY, KEY)
    yield api
    vault.delete(vault.PAKKA_URL)
    vault.delete(vault.PAKKA_KEY)


async def _call(store, hub, ctx, name, args):
    conv = store.create_conversation()
    run = agent.Run(conv["id"], ctx=ctx, mode="auto")
    events = []
    out = [e async for e in agent._run_tool(store, hub, run, store.settings(), "c1", {"name": name, "arguments": json.dumps(args)}, events)]
    return events[-1], out[-1]["text"]


def _roommate(store, name="Rahul Sharma", **caps):
    c = contacts.create(store, name, mode="auto")
    contacts.set_policy(store, c["id"], "", caps)
    return permissions.TurnContext(audience="contact", channel_id="whatsapp", contact=contacts.get(store, c["id"]),
                                   capabilities=contacts.effective_capabilities(store, c["id"], "whatsapp"))


# ------------------------------------------------------------------------------ pure helpers
def test_addresses_amounts_and_equal_splits():
    assert pakka.normalize_url("127.0.0.1:8770") == "http://127.0.0.1:8770"
    assert pakka.normalize_url("donna.tail1.ts.net:8444/") == "https://donna.tail1.ts.net:8444"
    assert pakka.normalize_url("http://100.101.1.2:8770") == "http://100.101.1.2:8770"  # Tailscale IP
    for bad in ("http://example.com", "https://x.ts.net/api/v3.0", ""):
        with pytest.raises(pakka.PakkaError):
            pakka.normalize_url(bad)
    assert pakka.paise("₹1,250.50") == 125050 and pakka.paise(" 99 rs") == 9900
    for bad in ("abc", "0", "-5", "2e9"):
        with pytest.raises(pakka.PakkaError):
            pakka.paise(bad)
    assert pakka.split_equally(100000, 3) == [33334, 33333, 33333]
    assert pakka.rupees(45000) == "₹450" and pakka.rupees(-1050) == "-₹10.50"


async def test_names_groups_and_shares(pakka_api):
    book = await pakka.Book.load()
    assert book.person("rahul") == "c-rahul" and book.person("Me") == "me" and book.person("yashraj") == "me"
    with pytest.raises(pakka.PakkaError, match="No one called 'Amit'"):
        book.person("Amit")
    flat = book.group("flat")
    users = pakka.shares(book, 100000, who="me", group=flat, paid_by="me", split_between="", exact_shares="")
    assert users == [{"user_id": "me", "paid_share": "1000.00", "owed_share": "500.00"},
                     {"user_id": "c-rahul", "paid_share": "0.00", "owed_share": "500.00"}]
    users = pakka.shares(book, 120000, who="me", group=None, paid_by="me=700, Rahul=500", split_between="",
                         exact_shares="me=800, rahul=400")
    assert {u["user_id"]: (u["paid_share"], u["owed_share"]) for u in users} == {"me": ("700.00", "800.00"), "c-rahul": ("500.00", "400.00")}
    with pytest.raises(pakka.PakkaError, match="add up to ₹1,100"):
        pakka.shares(book, 120000, who="me", group=None, paid_by="me", split_between="", exact_shares="me=700, rahul=400")
    with pytest.raises(pakka.PakkaError, match="No one called 'Priya'"):  # not in that group
        pakka.shares(book, 1000, who="me", group=flat, paid_by="me", split_between="me, Priya", exact_shares="")
    with pytest.raises(pakka.PakkaError, match="at least two"):
        pakka.shares(book, 1000, who="me", group=None, paid_by="me", split_between="me", exact_shares="")


# ------------------------------------------------------------------------------ drafts: nothing saved until confirmed
def _posts(api, path="/create_expense"):
    return [(b, h) for m, p, b, h in api.sent if p == path]


async def test_owner_drafts_a_bill_and_saves_it_once(store, hub, pakka_api):
    record, text = await _call(store, hub, None, "add_shared_expense",
                               {"description": "Groceries", "amount": "1200", "group": "Flat 402", "category": "groceries"})
    assert record["status"] == "done", text
    assert "Draft B1 (NOT saved yet)" in text and not _posts(pakka_api)  # nothing in Pakka yet
    d = expense_drafts.get(store, "B1")
    assert d["status"] == "draft" and d["cost"] == 120000 and d["group"]["name"] == "Flat 402"
    assert [(u["name"], u["owed"]) for u in d["users"]] == [("Yashraj Thikane", 60000), ("Rahul Sharma", 60000)]
    assert d["effect"] == ["Rahul Sharma owes you ₹600", "your spending +₹600"]

    saved = await expense_drafts.save(store, "B1", actor="owner:web")
    again = await expense_drafts.save(store, "B1", actor="owner:web")  # a double tap
    posts = _posts(pakka_api)
    assert len(posts) == 1 and posts[0][1]["idempotency-key"].startswith("draft-B1-")
    assert posts[0][0]["category_id"] == "cat-groc" and posts[0][0]["group_id"] == "g-flat"
    assert saved["status"] == again["status"] == "saved" and saved["expense_id"] == "e1"
    assert saved["after"] == ["Flat 402 now: Rahul Sharma owes you ₹450"] and saved["can_undo"]

    undone = await expense_drafts.undo(store, "B1", "owner:web")
    assert undone["status"] == "undone" and _posts(pakka_api, "/delete_expense/e1")


async def test_a_new_draft_replaces_the_open_one_and_cancel_saves_nothing(store, hub, pakka_api):
    conv = store.create_conversation()
    ctx = None
    a = await expense_drafts.make(store, ctx, "bill", {"description": "Milk", "amount": "60", "split_between": "me, Rahul"}, conv["id"])
    b = await expense_drafts.make(store, ctx, "bill", {"description": "Milk", "amount": "80", "split_between": "me, Rahul"}, conv["id"])
    assert expense_drafts.get(store, a["id"])["status"] == "superseded" and b["status"] == "draft"
    with pytest.raises(expense_drafts.DraftError, match="superseded"):
        await expense_drafts.save(store, a["id"], actor="owner:web")
    assert expense_drafts.cancel(store, b["id"], "owner:web")["status"] == "cancelled" and not _posts(pakka_api)


async def test_card_edits_are_checked_before_saving(store, hub, pakka_api):
    d = await expense_drafts.make(store, None, "bill", {"description": "Dinner", "amount": "900", "group": "Flat 402"})
    bad = [({"cost": 90000, "paid": {"me": 90000}, "owed": {"me": 50000, "c-rahul": 30000}}, "shares add up to ₹800"),
           ({"cost": 90000, "paid": {"me": 80000}, "owed": {"me": 45000, "c-rahul": 45000}}, "paid adds up to ₹800"),
           ({"cost": 90000, "paid": {"me": 90000}, "owed": {"me": 45000, "c-priya": 45000}}, "isn't in this group"),
           ({"cost": 90000, "paid": {"me": 90000}, "owed": {"me": 90000}}, "at least two")]
    for edits, why in bad:
        with pytest.raises(expense_drafts.DraftError, match=why):
            await expense_drafts.save(store, d["id"], actor="owner:web", edits=edits)
    assert not _posts(pakka_api)
    saved = await expense_drafts.save(store, d["id"], actor="owner:web", edits={
        "description": "Dinner at Bikanervala", "cost": 90000, "paid": {"me": 90000}, "owed": {"me": 60000, "c-rahul": 30000}, "mode": "exact"})
    body = _posts(pakka_api)[0][0]
    assert body["description"] == "Dinner at Bikanervala"
    assert [(u["user_id"], u["owed_share"]) for u in body["users"]] == [("me", "600.00"), ("c-rahul", "300.00")]
    assert saved["mode"] == "exact"


async def test_payments_and_reads(store, hub, pakka_api):
    record, text = await _call(store, hub, None, "settle_up", {"paid_by": "Rahul", "paid_to": "me", "amount": "450"})
    d = expense_drafts.get(store, expense_drafts.DRAFT_ID.search(text).group(1))
    assert d["kind"] == "payment" and d["effect"] == ["Rahul Sharma paid you ₹450"]
    await expense_drafts.save(store, d["id"], actor="owner:web")
    body = _posts(pakka_api)[0][0]
    assert body["payment"] == "true" and body["users"][0] == {"user_id": "c-rahul", "paid_share": "450.00", "owed_share": "0.00"}
    record, text = await _call(store, hub, None, "expense_balances", {})
    assert "You'll get back ₹450" in text and "Rahul Sharma owes you ₹450" in text and "Rahul Sharma pays Yashraj Thikane ₹450" in text
    b = await pakka.balances()
    assert b["get_back"] == 45000 and b["groups"][0]["debts"][0] == {"from": "c-rahul", "to": "me", "from_name": "Rahul Sharma",
                                                                     "to_name": "Yashraj Thikane", "amount": 45000}


async def test_update_and_delete_wait_for_approval(store, hub, pakka_api):
    from donna.hub import CONFIRM, WRITES
    assert {"update_shared_expense", "delete_shared_expense"} <= CONFIRM and "add_expense_person" in WRITES - CONFIRM
    d = await expense_drafts.make(store, None, "bill", {"description": "Wifi", "amount": "999", "group": "Flat 402"})
    await expense_drafts.save(store, d["id"], actor="owner:web")
    record, text = await _call(store, hub, None, "update_shared_expense", {"expense_id": "e1", "amount": "1000"})
    assert record["status"] == "done", text  # auto mode in this test
    assert [u["owed_share"] for u in pakka_api.last("/update_expense/e1")["users"]] == ["500.00", "500.00"]
    record, text = await _call(store, hub, None, "delete_shared_expense", {"expense_id": "e1"})
    assert "Deleted from Pakka: Wifi ₹1,000" in text and not pakka_api.expenses


# ------------------------------------------------------------------------------ roommates (enforced in code)
async def test_roommate_only_drafts_in_their_own_groups(store, hub, pakka_api):
    ctx = _roommate(store, **{"expenses.read": "on", "expenses.add": "on"})
    record, text = await _call(store, hub, ctx, "expense_balances", {"as_person": ""})
    assert record["args"]["as_person"] == "Rahul Sharma"  # set in code, whatever the model wrote
    assert "Rahul Sharma owes Yashraj Thikane ₹450" in text and "Flat 402" in text and "Goa trip" not in text

    record, text = await _call(store, hub, ctx, "add_shared_expense", {"description": "Milk", "amount": "60", "group": "Flat 402"})
    d = expense_drafts.get(store, expense_drafts.DRAFT_ID.search(text).group(1))
    assert d["who"] == "c-rahul" and d["users"][0] == {"id": "c-rahul", "name": "Rahul Sharma", "paid": 6000, "owed": 3000}
    assert d["effect"] == ["Yashraj Thikane owes you ₹30"] and "added by Donna for Rahul Sharma" in d["notes"]
    for args, why in (({"description": "x", "amount": "60", "split_between": "me, Yashraj"}, "which group"),
                      ({"description": "x", "amount": "60", "group": "Goa trip"}, "aren't in that group"),
                      ({"description": "x", "amount": "60", "group": "Flat 402", "paid_by": "Yashraj", "split_between": "Yashraj"},
                       "at least two|bills they share in")):
        record, text = await _call(store, hub, ctx, "add_shared_expense", args)
        assert record["status"] == "error", args
        assert any(w in text for w in why.split("|")), text
    record, text = await _call(store, hub, ctx, "settle_up", {"paid_by": "Priya", "paid_to": "Yashraj", "amount": "10"})
    assert record["status"] == "error"
    for name, args in (("delete_shared_expense", {"expense_id": "e1"}), ("add_expense_person", {"name": "Amit"}),
                       ("save_expense_draft", {"draft_id": d["id"]})):
        record, _ = await _call(store, hub, ctx, name, args)
        assert record["status"] in ("rejected", "error")
    assert not _posts(pakka_api)


async def test_roommate_bill_on_approval_waits_for_the_owner(store, hub, pakka_api):
    ctx = _roommate(store, **{"expenses.add": "approval"})
    record, text = await _call(store, hub, ctx, "add_shared_expense", {"description": "Wifi", "amount": "999", "group": "Flat 402"})
    assert record["status"] == "done", text  # drafting itself is never gated
    did = expense_drafts.DRAFT_ID.search(text).group(1)
    waiting = await expense_drafts.save(store, did, actor="contact:x")
    assert waiting["status"] == "waiting" and not _posts(pakka_api)
    a = approvals.get(store, waiting["approval_id"])
    assert a["tool"] == "save_expense_draft" and "Wifi ₹999 · Flat 402 · paid by Rahul Sharma ₹999" in a["description"]
    with pytest.raises(expense_drafts.DraftError, match="waiting"):
        await expense_drafts.save(store, did, actor="contact:x")
    from donna import runtime_tools
    ok, out = await runtime_tools.call(runtime_tools.find("save_expense_draft"), {"draft_id": did}, None, store)
    assert ok and out.startswith("Saved in Pakka: Wifi ₹999") and len(_posts(pakka_api)) == 1


async def test_unlinked_contact_and_capability_off(store, hub, pakka_api):
    ctx = _roommate(store, name="Stranger", **{"expenses.read": "on"})
    record, text = await _call(store, hub, ctx, "expense_balances", {})
    assert record["status"] == "error" and "isn't linked to anyone in Pakka" in text
    ctx = _roommate(store, name="Rahul Sharma")  # no expense permissions
    record, _ = await _call(store, hub, ctx, "list_shared_expenses", {})
    assert record["status"] == "rejected"


def test_draft_tools_appear_only_while_pakka_is_connected(pakka_api):
    from donna import runtime_tools
    names = {t.name for t in runtime_tools.available({})}
    assert {"add_shared_expense", "settle_up"} <= names and "save_expense_draft" not in names
    assert not {"add_shared_expense"} & {t.name for t in runtime_tools.available({"disabled_connections": ["pakka"]})}
    vault.delete(vault.PAKKA_KEY)
    assert "settle_up" not in {t.name for t in runtime_tools.available({})}


def test_owner_web_routes(tmp_path, pakka_api):
    from fastapi.testclient import TestClient
    from donna.app import app
    app.state.db_path = tmp_path / "api.db"
    with TestClient(app) as c:
        d = asyncio.run(expense_drafts.make(app.state.store, None, "bill", {"description": "Gas", "amount": "1100", "group": "Flat 402"}))
        assert c.get(f"/api/v1/expense-drafts/{d['id']}").json()["status"] == "draft"
        assert c.get("/api/v1/expense-drafts/B999").status_code == 404
        bad = c.post(f"/api/v1/expense-drafts/{d['id']}/save", json={"edits": {"cost": 110000, "paid": {"me": 110000}, "owed": {"me": 1}}})
        assert bad.status_code == 400
        saved = c.post(f"/api/v1/expense-drafts/{d['id']}/save", json={"edits": None}).json()
        assert saved["status"] == "saved" and saved["can_undo"]
        assert c.post(f"/api/v1/expense-drafts/{d['id']}/undo").json()["status"] == "undone"
        assert c.get("/api/v1/pakka/balances").json()["groups"][0]["name"] == "Flat 402"


# ------------------------------------------------------------------------------ WhatsApp: the poll, answered in code
def _script(monkeypatch, tool_name, args, reply="Here's the bill, please check it."):
    calls = []

    async def turn(api_key, model, messages, tools, effort="medium"):
        calls.append([t["function"]["name"] for t in tools])
        if messages[-1]["role"] == "tool":
            yield "delta", reply
            return
        yield "tool_calls", [{"id": f"c{len(calls)}", "name": tool_name, "arguments": json.dumps(args)}]
    monkeypatch.setattr(llm, "stream_turn", turn)
    return calls


async def test_roommate_on_whatsapp_votes_save_then_undoes(mgr, store, pakka_api, monkeypatch):
    store.set_settings(require_trigger=True)
    tc.contact(store, name="Rahul Sharma", expenses__add="on", expenses__read="on")
    calls = _script(monkeypatch, "add_shared_expense", {"description": "Milk and eggs", "amount": "180", "group": "Flat 402"})
    await tc.deliver(mgr, tc.incoming("@donna milk and eggs 180, I paid, split in the flat", name="Rahul Sharma"))
    assert "add_shared_expense" in calls[0]
    texts = [m.text for m in tc.FakeChannel.sent]
    assert texts[0].endswith("Here's the bill, please check it.")  # after Donna's one-time introduction
    assert texts[1].startswith("🧾 *Milk and eggs · ₹180*") and "Paid by *You* ₹180" in texts[1] and "```" in texts[1]
    assert "Yashraj Thikane owes you ₹90" in texts[1]
    assert texts[2] == "Reply 1 to save, 2 to change something, 3 to cancel."  # the fake channel has no polls
    assert not _posts(pakka_api)

    # A vote (or "1") is handled in code: no model call, saved once.
    n = len(calls)
    await tc.deliver(mgr, tc.incoming(expense_drafts.POLL_SAVE, name="Rahul Sharma", mtype="choice"))
    assert len(calls) == n and len(_posts(pakka_api)) == 1
    assert tc.FakeChannel.sent[-1].text.startswith("✅ Saved *Milk and eggs ₹180* in Flat 402 (added by Donna for you).")
    await tc.deliver(mgr, tc.incoming(expense_drafts.POLL_SAVE, name="Rahul Sharma", mtype="choice"))  # a second vote
    assert len(_posts(pakka_api)) == 1 and "isn't open any more" in tc.FakeChannel.sent[-1].text

    await tc.deliver(mgr, tc.incoming("undo", name="Rahul Sharma"))
    assert _posts(pakka_api, "/delete_expense/e1") and tc.FakeChannel.sent[-1].text.startswith("↩️ Undone")


async def test_change_reaches_donna_without_the_trigger_and_cancel_saves_nothing(mgr, store, pakka_api, monkeypatch):
    store.set_settings(require_trigger=True)
    tc.contact(store, name="Rahul Sharma", expenses__add="on")
    calls = _script(monkeypatch, "add_shared_expense", {"description": "Milk", "amount": "60", "group": "Flat 402"})
    await tc.deliver(mgr, tc.incoming("@donna milk 60 in the flat", name="Rahul Sharma"))
    await tc.deliver(mgr, tc.incoming("2", name="Rahul Sharma"))
    assert "what should change" in tc.FakeChannel.sent[-1].text
    n = len(calls)
    await tc.deliver(mgr, tc.incoming("actually it was 80", name="Rahul Sharma"))  # no @donna: the bill is still open
    assert len(calls) > n
    assert expense_drafts.get(store, "B1")["status"] == "superseded" and expense_drafts.get(store, "B2")["status"] == "draft"
    await tc.deliver(mgr, tc.incoming("cancel", name="Rahul Sharma"))
    assert tc.FakeChannel.sent[-1].text == "Cancelled · nothing was saved." and not _posts(pakka_api)
    n = len(calls)
    await tc.deliver(mgr, tc.incoming("thanks", name="Rahul Sharma"))  # closed: back to needing the trigger
    assert len(calls) == n


async def test_owner_answers_with_numbers_and_roommate_approvals_reach_the_phone(mgr, store, pakka_api, monkeypatch):
    owner = tc.contact(store, sender="555", name="Me")
    contacts.set_owner(store, owner["id"])
    _script(monkeypatch, "add_shared_expense", {"description": "Rent", "amount": "30000", "group": "Flat 402", "paid_by": "Rahul",
                                                "exact_shares": "me=16000, Rahul=14000"})
    await tc.deliver(mgr, tc.incoming("rent 30000 paid by Rahul, my share 16000", sender="555", name="Me"))
    draft_msg = tc.FakeChannel.sent[-1].text
    assert "Exact shares" in draft_msg and "You owe Rahul Sharma ₹16,000" in draft_msg and draft_msg.endswith("*3* cancel")
    await tc.deliver(mgr, tc.incoming("1", sender="555", name="Me"))
    assert len(_posts(pakka_api)) == 1 and tc.FakeChannel.sent[-1].text.startswith("✅ Saved *Rent ₹30,000*")

    # Rahul's bills need the owner's OK: his Save becomes an approval the owner answers from the phone.
    tc.contact(store, name="Rahul Sharma", expenses__add="approval")
    _script(monkeypatch, "add_shared_expense", {"description": "Wifi", "amount": "999", "group": "Flat 402"})
    await tc.deliver(mgr, tc.incoming("wifi 999 flat", name="Rahul Sharma"))
    await tc.deliver(mgr, tc.incoming("yes", name="Rahul Sharma"))
    to_rahul = [m.text for m in tc.FakeChannel.sent if m.recipient_id == "111"]
    to_owner = [m.text for m in tc.FakeChannel.sent if m.recipient_id == "555"]
    assert "needs to OK this one" in to_rahul[-1] and len(_posts(pakka_api)) == 1
    assert "Rahul Sharma's bill (B2): Wifi ₹999 · Flat 402 · paid by Rahul Sharma ₹999" in to_owner[-1]
    code = store.row("SELECT approval_id FROM expense_drafts WHERE status='waiting'")["approval_id"]
    await tc.deliver(mgr, tc.incoming(f"approve {code}", sender="555", name="Me"))
    assert len(_posts(pakka_api)) == 2 and approvals.get(store, code)["status"] == "executed"


def test_pakka_connection_routes(tmp_path, pakka_api):
    from fastapi.testclient import TestClient
    from donna.app import app
    app.state.db_path = tmp_path / "api.db"
    vault.delete(vault.PAKKA_URL)
    vault.delete(vault.PAKKA_KEY)
    with TestClient(app) as c:
        assert c.post("/api/v1/connections/pakka", json={"url": "http://example.com", "key": KEY}).status_code == 400
        assert c.post("/api/v1/connections/pakka", json={"url": URL, "key": "short"}).status_code == 400
        assert not pakka.connected()
        ok = c.post("/api/v1/connections/pakka", json={"url": "127.0.0.1:8770", "key": KEY}).json()
        assert ok == {"ok": True, "url": URL, "name": "Yashraj Thikane"} and pakka.connected()
        conn = {x["id"]: x for x in c.get("/api/v1/connections").json()}["pakka"]
        assert conn["state"] == "connected" and conn["setup"] == "pakka"
        c.delete("/api/v1/connections/pakka")
        assert not pakka.connected()


# ------------------------------------------------------------------------------ roommates on WhatsApp: link, menu, answers in code
from donna import expense_menu  # noqa: E402


def _linked(store, name="Mayrya", person="c-rahul", **caps):
    """A contact whose WhatsApp name differs from their Pakka name, linked explicitly."""
    c = tc.contact(store, name=name, **({"expenses__add": "on", "expenses__read": "on"} | caps))
    return contacts.update(store, c["id"], {"pakka_person_id": person})


async def test_a_linked_roommate_with_a_different_name_adds_a_bill_and_saves_it_himself(mgr, store, pakka_api, monkeypatch):
    store.set_settings(require_trigger=True)
    _linked(store)
    _script(monkeypatch, "add_shared_expense", {"description": "Milk", "amount": "180", "group": "Flat 402"})
    await tc.deliver(mgr, tc.incoming("@donna milk 180", name="Mayrya"))
    d = expense_drafts.get(store, "B1")
    assert d["status"] == "draft" and not _posts(pakka_api)
    await tc.deliver(mgr, tc.incoming("1", name="Mayrya"))  # an open bill: "1" is Save
    assert expense_drafts.get(store, "B1")["status"] == "saved"
    sent = pakka_api.last("/create_expense")
    assert sent["users"][0]["user_id"] == "c-rahul" and sent["users"][0]["paid_share"] == "180.00"  # Mayrya is Rahul in Pakka
    assert not store.rows("SELECT * FROM approvals WHERE tool='save_expense_draft'")  # no approval needed
    assert "Reply *balance* any time" in tc.FakeChannel.sent[-1].text


async def test_expenses_menu_then_add_a_bill_without_the_trigger(mgr, store, pakka_api, monkeypatch):
    store.set_settings(require_trigger=True)
    _linked(store)
    calls = _script(monkeypatch, "add_shared_expense", {"description": "Gas", "amount": "450", "group": "Flat 402"})
    await tc.deliver(mgr, tc.incoming("@donna expenses", name="Mayrya"))
    assert tc.FakeChannel.sent[-1].text == expense_menu.fallback() and not calls  # the menu: no model call
    await tc.deliver(mgr, tc.incoming("➕ Add a bill", name="Mayrya", mtype="choice"))  # a poll vote
    assert "*450 gas*" in tc.FakeChannel.sent[-1].text and "Yashraj Thikane" in tc.FakeChannel.sent[-1].text and not calls
    await tc.deliver(mgr, tc.incoming("450 gas", name="Mayrya"))  # no @donna: the flow is open
    assert calls and expense_drafts.get(store, "B1")["status"] == "draft"
    conv = store.row("SELECT * FROM channel_conversations")
    assert conv["menu_flow"] == ""  # the flow ended once the bill was drafted; the open bill takes over
    await tc.deliver(mgr, tc.incoming("save", name="Mayrya"))
    assert len(_posts(pakka_api)) == 1


async def test_typed_numbers_answer_the_menu_and_balance_and_recent_need_no_model(mgr, store, pakka_api, monkeypatch):
    store.set_settings(require_trigger=True)
    _linked(store)
    calls = _script(monkeypatch, "add_shared_expense", {})
    await tc.deliver(mgr, tc.incoming("@donna hisab kitab?", name="Mayrya"))
    balance = tc.FakeChannel.sent[-1].text
    assert balance.startswith("📊 *Your balance*") and "*Flat 402*: you owe Yashraj Thikane ₹450" in balance
    assert "Goa trip" not in balance  # only their own groups
    await tc.deliver(mgr, tc.incoming("@donna expenses", name="Mayrya"))
    await tc.deliver(mgr, tc.incoming("4", name="Mayrya"))  # "4" right after the menu = Recent bills
    assert tc.FakeChannel.sent[-1].text.startswith("🧾")
    await tc.deliver(mgr, tc.incoming("@donna how much do i owe yashraj", name="Mayrya"))
    assert tc.FakeChannel.sent[-1].text.startswith("📊")
    assert not calls


async def test_a_contact_without_expenses_gets_told_and_the_owner_once_no_request(mgr, store, pakka_api, monkeypatch):
    store.set_settings(require_trigger=True, owner_name="Yashraj")
    tc.contact(store, name="Mayrya", requests="on")
    calls = _script(monkeypatch, "record_request", {"type": "information_request", "summary": "x"})
    notes = []
    real = mgr.notify_owner

    async def spy(title, body, **kw):
        notes.append(title)
        return await real(title, body, **kw)
    monkeypatch.setattr(mgr, "notify_owner", spy)
    await tc.deliver(mgr, tc.incoming("@donna how much do I owe", name="Mayrya"))
    await tc.deliver(mgr, tc.incoming("@donna expenses", name="Mayrya"))
    assert tc.FakeChannel.sent[-1].text == expense_menu.setup_reply("Yashraj")
    assert not calls and not store.rows("SELECT * FROM requests")
    assert notes == ["Mayrya wants to use shared expenses"]  # once, not per message


async def test_owner_types_balance_in_their_own_chat(mgr, store, pakka_api, monkeypatch):
    owner = tc.contact(store, sender="555", name="Me")
    contacts.set_owner(store, owner["id"])
    calls = _script(monkeypatch, "add_shared_expense", {})
    await tc.deliver(mgr, tc.incoming("balance", sender="555", name="Me"))
    text = tc.FakeChannel.sent[-1].text
    assert text.startswith("📊 *Balances*") and "Rahul Sharma owes you ₹450" in text and not calls


def test_what_an_expense_message_wants():
    assert expense_menu.classify("expenses") == "menu"
    assert expense_menu.classify("how much do i owe yashraj") == "balance"
    assert expense_menu.classify("Add rs 500 as expense for cloths") == "model"
    assert expense_menu.classify("show recent bills") == "recent"
    assert expense_menu.classify("remind me to pay the electricity bill tomorrow morning") is None
    assert expense_menu.classify("hi there") is None
    assert expense_menu.owner_command("pay the bill") is None and expense_menu.owner_command("Balance?") == "balance"
