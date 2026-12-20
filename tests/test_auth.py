"""Signing in to the web app (donna/auth.py) and what a signed-in teammate reaches (donna/member_web.py).
Until the owner creates his account nothing asks for a sign-in; after that every route does, a teammate only gets
auth.MEMBER_ROUTES, and each of those answers by their role's rights."""
import json

import pytest
from fastapi.testclient import TestClient

from donna import auth, boards, contacts, llm, permissions, roles, vault

OWNER = {"email": "owner@example.com", "name": "Yashraj", "password": "correct horse battery"}
PW = "a long enough password"


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(llm, "FAKE", True)
    auth._fails.clear()


@pytest.fixture
def web(tmp_path):
    """The app with a throwaway database. `web.app.state.store` is its store."""
    from donna.app import app
    app.state.db_path = tmp_path / "auth.db"
    with TestClient(app) as c:
        yield c
    app.state.db_path = None


def browser(web):
    """Another browser on the same server: its own cookies."""
    return TestClient(web.app, cookies={})


def team_of(store):
    """A board with two team members on it and one who isn't; returns their contact ids."""
    ids = {}
    for name, role in (("Sneha Patil", "lead"), ("Rohan Kulkarni", "member"), ("Asha Rao", "intern")):
        c = contacts.create(store, display_name=name)
        boards.create_member(store, c["id"], email=f"{name.split()[0].lower()}@example.com")
        roles.set_member(store, c["id"], role=role)
        ids[name.split()[0].lower()] = c["id"]
    kaveri = boards.create(store, "Kaveri Clinics")
    secret = boards.create(store, "Secret Co")
    boards.update(store, kaveri["id"], {"context": "They pay late.", "about": "A clinic chain.", "props": {"value": "₹4,00,000", "industry": "Health"}})
    boards.add_team_person(store, kaveri["id"], ids["sneha"], "lead")
    boards.add_team_person(store, kaveri["id"], ids["rohan"], "member")
    boards.add_item(store, kaveri["id"], "Booking wireframes", ids["rohan"])
    boards.add_item(store, kaveri["id"], "Send the quote", ids["sneha"])
    boards.add_item(store, secret["id"], "Hidden task")
    return {**ids, "kaveri": kaveri["id"], "secret": secret["id"]}


def join(web, contact_id, password=PW):
    """The owner (signed in on `web`) invites a teammate; they open the link in their own browser and choose a password."""
    made = web.post(f"/api/v1/team/members/{contact_id}/web-invite", json={})
    assert made.status_code == 200, made.text
    code = made.json()["link"].split("?invite=")[1]
    b = browser(web)
    assert b.get(f"/api/v1/auth/link/{code}").json()["new"] is True
    assert b.post("/api/v1/auth/accept", json={"code": code, "password": password}).status_code == 200
    return b


# ---------------------------------------------------------------- the sign-in itself

def test_passwords_are_hashed_and_checked():
    h = auth.hash_password("correct horse battery")
    assert h.startswith("scrypt$") and "correct" not in h and auth.check_password("correct horse battery", h)
    assert not auth.check_password("correct horse batterx", h) and not auth.check_password("x", "") and not auth.check_password("x", "plain")
    assert auth.hash_password("correct horse battery") != h                                  # a new salt every time
    with pytest.raises(auth.AuthError):
        auth.clean_password("short")
    with pytest.raises(auth.AuthError):
        auth.clean_password("owner@example.com", "Owner@Example.com")
    with pytest.raises(auth.AuthError):
        auth.clean_email("not an email")


def test_no_sign_in_until_the_owner_sets_one_up_then_everything_needs_it(web):
    assert web.get("/api/v1/auth/state").json() == {"enabled": False, "me": None}
    assert web.get("/api/v1/settings").status_code == 200                                  # Donna on one computer, as before
    assert web.post("/api/v1/auth/setup", json={**OWNER, "password": "short"}).status_code == 400
    made = web.post("/api/v1/auth/setup", json=OWNER)
    assert made.status_code == 200 and made.json()["me"]["role"] == "super" and "inbox" in made.json()["me"]["apps"]
    cookie = made.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and OWNER["password"] not in made.text
    assert web.get("/api/v1/settings").status_code == 200 and web.get("/api/v1/auth/me").json()["email"] == OWNER["email"]

    stranger = browser(web)
    assert stranger.get("/api/v1/auth/state").json() == {"enabled": True, "me": None}
    for method, path in (("GET", "/api/v1/settings"), ("GET", "/api/v1/conversations"), ("GET", "/api/v1/boards"), ("POST", "/api/v1/wipe"),
                         ("GET", "/api/v1/export"), ("GET", "/api/v1/contacts"), ("GET", "/api/openapi.json"), ("GET", "/api/v1/images/x.png")):
        assert stranger.request(method, path).status_code == 401, path
    assert stranger.post("/api/v1/auth/setup", json={**OWNER, "email": "evil@example.com"}).status_code == 409   # never a second owner
    assert stranger.post("/api/v1/webhooks/whatsapp", content=b"{}").status_code != 401     # proves itself with its own signature
    assert stranger.post("/api/v1/internal/scheduled-tasks/x/execute", json={}).json()["detail"] != "Sign in to continue."   # its own token

    assert stranger.post("/api/v1/auth/login", json={"email": OWNER["email"], "password": "wrong password"}).status_code == 401
    assert stranger.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": "wrong password"}).json()["detail"] == "Wrong email or password."
    ok = stranger.post("/api/v1/auth/login", json={"email": "OWNER@example.com", "password": OWNER["password"]})
    assert ok.status_code == 200 and stranger.get("/api/v1/settings").status_code == 200
    assert stranger.post("/api/v1/auth/logout").status_code == 200 and stranger.get("/api/v1/settings").status_code == 401
    assert web.get("/api/v1/settings").status_code == 200                                  # the other browser stays signed in


def test_wrong_passwords_lock_that_email_for_a_while(web):
    web.post("/api/v1/auth/setup", json=OWNER)
    b = browser(web)
    for _ in range(auth.MAX_FAILS):
        assert b.post("/api/v1/auth/login", json={"email": OWNER["email"], "password": "wrong password"}).status_code == 401
    locked = b.post("/api/v1/auth/login", json={"email": OWNER["email"], "password": OWNER["password"]})
    assert locked.status_code == 429 and "15 minutes" in locked.json()["detail"]
    assert web.get("/api/v1/settings").status_code == 200                                  # whoever is signed in already isn't affected


def test_a_page_from_another_site_cannot_call_the_api(web):
    web.post("/api/v1/auth/setup", json=OWNER)
    assert web.get("/api/v1/settings", headers={"origin": "https://evil.example"}).status_code == 403


def test_a_lost_database_never_reopens_the_app(web):
    web.post("/api/v1/auth/setup", json=OWNER)
    store = web.app.state.store
    store.execute("DELETE FROM accounts")                                                  # as if the database was swapped
    assert auth.enabled(store) and browser(web).get("/api/v1/settings").status_code == 401
    assert browser(web).post("/api/v1/auth/setup", json=OWNER).status_code == 409


def test_changing_the_password_signs_the_other_browsers_out(web):
    web.post("/api/v1/auth/setup", json=OWNER)
    other = browser(web)
    other.post("/api/v1/auth/login", json={"email": OWNER["email"], "password": OWNER["password"]})
    assert web.post("/api/v1/auth/password", json={"current": "not it at all", "new": "another long password"}).status_code == 403
    assert web.post("/api/v1/auth/password", json={"current": OWNER["password"], "new": "another long password"}).status_code == 200
    assert web.get("/api/v1/settings").status_code == 200 and other.get("/api/v1/settings").status_code == 401
    assert other.post("/api/v1/auth/login", json={"email": OWNER["email"], "password": OWNER["password"]}).status_code == 401
    assert other.post("/api/v1/auth/login", json={"email": OWNER["email"], "password": "another long password"}).status_code == 200


def test_a_reset_link_from_the_server_lets_the_owner_back_in(web):
    web.post("/api/v1/auth/setup", json=OWNER)
    store = web.app.state.store
    link = auth.new_link(store, auth.owner(store)["id"])
    b = browser(web)
    assert b.get(f"/api/v1/auth/link/{link['code']}").json() == {"name": "Yashraj", "email": OWNER["email"], "new": False}
    assert b.post("/api/v1/auth/accept", json={"code": link["code"], "password": "brand new password"}).json()["me"]["role"] == "super"
    assert web.get("/api/v1/settings").status_code == 401                                  # every earlier session ended
    assert b.post("/api/v1/auth/accept", json={"code": link["code"], "password": "once more with feeling"}).status_code == 410   # single use


# ---------------------------------------------------------------- inviting a teammate

def test_the_owner_invites_a_teammate_who_chooses_a_password(web):
    store = web.app.state.store
    t = team_of(store)
    assert web.post(f"/api/v1/team/members/{t['sneha']}/web-invite", json={}).status_code == 400   # the owner's own sign-in comes first
    web.post("/api/v1/auth/setup", json=OWNER)
    first = web.post(f"/api/v1/team/members/{t['sneha']}/web-invite", json={}).json()
    assert first["email"] == "sneha@example.com" and "/?invite=" in first["link"] and first["web"] == {
        "email": "sneha@example.com", "active": False, "last_login_at": None, "link_expires": first["expires_at"]}
    second = web.post(f"/api/v1/team/members/{t['sneha']}/web-invite", json={"email": "sneha.p@example.com"}).json()
    old, new = first["link"].split("=")[1], second["link"].split("=")[1]
    b = browser(web)
    assert b.get(f"/api/v1/auth/link/{old}").status_code == 410                             # a new link cancels the old one
    assert b.post("/api/v1/auth/accept", json={"code": new, "password": "short"}).status_code == 400
    me = b.post("/api/v1/auth/accept", json={"code": new, "password": PW}).json()["me"]
    assert (me["name"], me["role"], me["role_label"], me["is_owner"]) == ("Sneha Patil", "lead", "Lead", False)
    assert me["apps"] == ["chat", "tasks", "boards", "team", "connections"] and me["rights"]["private"] is False
    assert b.post("/api/v1/auth/accept", json={"code": new, "password": PW}).status_code == 410   # single use
    assert browser(web).post("/api/v1/auth/login", json={"email": "sneha.p@example.com", "password": PW}).status_code == 200
    row = next(m for m in web.get("/api/v1/team").json()["team"] if m["contact_id"] == t["sneha"])
    assert row["web"]["active"] is True and web.get("/api/v1/team").json()["login"] == {"enabled": True, "email": OWNER["email"]}
    assert web.post(f"/api/v1/team/members/{t['rohan']}/web-invite", json={"email": "sneha.p@example.com"}).status_code == 400   # taken
    assert web.post("/api/v1/team/members/nobody/web-invite", json={"email": "x@example.com"}).status_code == 404
    assert store.row("SELECT COUNT(*) AS n FROM accounts WHERE password LIKE 'scrypt$%'")["n"] == 2   # nothing stored in the clear


def test_taking_the_sign_in_away_or_leaving_the_team_ends_it(web):
    store = web.app.state.store
    t = team_of(store)
    web.post("/api/v1/auth/setup", json=OWNER)
    sneha, rohan, asha = join(web, t["sneha"]), join(web, t["rohan"]), join(web, t["asha"])
    assert sneha.get("/api/v1/boards").status_code == 200
    assert web.delete(f"/api/v1/team/members/{t['sneha']}/web-access").status_code == 200
    assert sneha.get("/api/v1/boards").status_code == 401 and store.row("SELECT 1 FROM accounts WHERE contact_id=?", (t["sneha"],)) is None
    assert web.delete(f"/api/v1/team/members/{t['rohan']}").status_code == 200              # off the team
    assert rohan.get("/api/v1/boards").status_code == 401
    roles.set_member(store, t["asha"], switches={"web": False})                              # the role's own switch
    assert asha.get("/api/v1/boards").status_code == 401
    assert browser(web).post("/api/v1/auth/login", json={"email": "asha@example.com", "password": PW}).status_code == 403


# ---------------------------------------------------------------- what a teammate reaches

def test_everything_not_listed_for_teammates_is_refused(web):
    """Default deny: walk every route of the app as a teammate. Only auth.MEMBER_ROUTES may answer anything but 403."""
    store = web.app.state.store
    t = team_of(store)
    web.post("/api/v1/auth/setup", json=OWNER)
    rohan = join(web, t["rohan"])
    refused = 0
    for route in web.app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/v1/") or auth.OPEN_ROUTES.fullmatch(path.removeprefix("/api/v1")):
            continue
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            concrete = path.replace("{board_id}", t["secret"])
            for name in ("item_id", "meeting_id", "person_id", "entry_id", "suggestion_id"):
                concrete = concrete.replace("{" + name + "}", "1")
            for name in ("cid", "run_id", "tid", "ccid", "contact_id", "code", "rid", "sid", "draft_id", "name", "slot", "channel_id",
                         "chat_id", "ctype", "identity_id", "memory_id", "event_id"):
                concrete = concrete.replace("{" + name + "}", "x1")
            assert "{" not in concrete, concrete
            if auth.member_may(method, concrete):
                continue
            res = rohan.request(method, concrete, json={})
            assert res.status_code == 403 and res.json()["detail"] == "Only the super admin can do this.", (method, path, res.status_code)
            refused += 1
    assert refused > 60
    for path in ("/api/v1/contacts", "/api/v1/inbox", "/api/v1/audit", "/api/v1/export", "/api/v1/memories", "/api/v1/approvals",
                 "/api/v1/availability", "/api/v1/channels", "/api/v1/capabilities", "/api/v1/requests", "/api/v1/scheduled-task-runs"):
        assert not auth.member_may("GET", path), path
    for method, path in (("PUT", "/api/v1/settings"), ("POST", "/api/v1/wipe"), ("PUT", "/api/v1/team/roles"), ("POST", "/api/v1/boards"),
                         ("DELETE", f"/api/v1/boards/{t['kaveri']}"), ("POST", "/api/v1/team/members"), ("POST", "/api/v1/mcp-servers"),
                         ("POST", "/api/v1/connections/google/credentials"), ("PATCH", "/api/v1/scheduled-tasks/x"),
                         ("POST", "/api/v1/meetings/1/book"), ("PUT", "/api/v1/channels/telegram/token"),
                         ("POST", f"/api/v1/team/members/{t['sneha']}/web-invite"), ("POST", "/api/v1/scheduled-tasks/x/run")):
        assert not auth.member_may(method, path), path
    assert rohan.get("/api/openapi.json").status_code == 403


def test_a_teammate_sees_only_their_boards_and_never_the_private_parts(web):
    store = web.app.state.store
    t = team_of(store)
    web.post("/api/v1/auth/setup", json=OWNER)
    rohan = join(web, t["rohan"])
    home = rohan.get("/api/v1/boards").json()
    assert [b["name"] for b in home["boards"]] == ["Kaveri Clinics"] and home["me"] == {"owner": False}
    assert "Secret" not in json.dumps(home) and "4,00,000" not in json.dumps(home, ensure_ascii=False) and "pay late" not in json.dumps(home)
    assert rohan.get(f"/api/v1/boards/{t['secret']}").status_code == 404
    page = rohan.get(f"/api/v1/boards/{t['kaveri']}").json()
    assert page["about"] == "A clinic chain." and page["context"] == "" and page["props"] == {"industry": "Health"}
    texts = [i["text"] for i in page["items"]]                                               # a member: his own, and what nobody has yet
    assert "Booking wireframes" in texts and "Send the quote" not in texts
    assert page["me"]["log"] and page["me"]["task_done"] and not page["me"]["add_task"] and not page["me"]["private"] and page["my_role"] == "member"
    assert "pay late" not in json.dumps(page) and "4,00,000" not in json.dumps(page, ensure_ascii=False)
    owner_page = web.get(f"/api/v1/boards/{t['kaveri']}").json()
    assert owner_page["context"] == "They pay late." and owner_page["me"] == {"owner": True}
    assert len(owner_page["items"]) == len(page["items"]) + 1

    mine = next(i["id"] for i in page["items"] if i["text"] == "Booking wireframes")
    other = next(i["id"] for i in owner_page["items"] if i["text"] == "Send the quote")
    assert rohan.patch(f"/api/v1/boards/{t['kaveri']}/items/{mine}", json={"done": True}).status_code == 200
    assert rohan.patch(f"/api/v1/boards/{t['kaveri']}/items/{other}", json={"done": True}).status_code == 404    # not his to see
    assert rohan.patch(f"/api/v1/boards/{t['kaveri']}/items/{mine}", json={"text": "Renamed"}).status_code == 403  # needs "assign"
    assert rohan.post(f"/api/v1/boards/{t['kaveri']}/items", json={"text": "New task"}).status_code == 403
    assert rohan.delete(f"/api/v1/boards/{t['kaveri']}/items/{mine}").status_code == 403
    assert rohan.post(f"/api/v1/boards/{t['secret']}/items", json={"text": "Sneaky"}).status_code == 404
    assert rohan.patch(f"/api/v1/boards/{t['kaveri']}", json={"stage": "next"}).status_code == 403
    assert rohan.patch(f"/api/v1/boards/{t['kaveri']}", json={"context": "mine now"}).status_code == 403
    entry = rohan.post(f"/api/v1/boards/{t['kaveri']}/entries", json={"text": "Wireframes are done"})
    assert entry.status_code == 200 and entry.json()["author"] == "Rohan Kulkarni"
    web.post(f"/api/v1/boards/{t['kaveri']}/entries", json={"text": "Client approved the quote"})    # the owner's own pages say "You"
    store.set_settings(owner_name="Yashraj")
    authors = {e["text"]: e["author"] for e in rohan.get(f"/api/v1/boards/{t['kaveri']}").json()["entries"]}
    assert authors["Client approved the quote"] == "Yashraj" and authors["Wireframes are done"] == "Rohan Kulkarni"

    sneha = join(web, t["sneha"])                                                            # a lead: everyone's tasks, and may add them
    lead = sneha.get(f"/api/v1/boards/{t['kaveri']}").json()
    assert len(lead["items"]) == len(owner_page["items"]) and lead["me"]["add_task"] and not lead["me"]["stage"] and lead["context"] == ""
    added = sneha.post(f"/api/v1/boards/{t['kaveri']}/items", json={"text": "Call the clinic", "assignee": t["rohan"]})
    assert added.status_code == 200 and added.json()["assignee"] == t["rohan"]
    assert sneha.post(f"/api/v1/boards/{t['kaveri']}/items", json={"text": "For the boss", "assignee": "owner"}).status_code == 400
    assert sneha.post(f"/api/v1/boards/{t['kaveri']}/items", json={"text": "For an outsider", "assignee": t["asha"]}).status_code == 400
    roles.set_member(store, t["sneha"], switches={"private": True})                           # her own switch, from the super admin
    assert sneha.get(f"/api/v1/boards/{t['kaveri']}").json()["context"] == "They pay late."
    assert sneha.get("/api/v1/meetings").json() == []


def test_a_teammates_team_page_and_their_own_free_time(web):
    store = web.app.state.store
    t = team_of(store)
    web.post("/api/v1/auth/setup", json=OWNER)
    asha, rohan = join(web, t["asha"]), join(web, t["rohan"])
    day = web.get("/api/v1/team").json()["day"]
    assert rohan.post("/api/v1/team/availability", json={"contact_id": t["rohan"], "day": day, "text": "7 to 9 pm"}).status_code == 200
    assert rohan.post("/api/v1/team/availability", json={"contact_id": t["sneha"], "day": day, "text": "not free"}).status_code == 403
    seen = rohan.get("/api/v1/team").json()                                                  # a member: the whole team's free time
    assert seen["team"][0]["me"] and seen["team"][0]["text"] == "7 pm – 9 pm" and seen["me"]["role_label"] == "Member"
    assert all(r["shown"] for r in seen["team"]) and "role_rights" not in seen and "candidates" not in seen and "groups" not in seen
    intern = asha.get("/api/v1/team").json()                                                 # an intern on no board: only her own line
    assert [r["name"] for r in intern["team"] if r["shown"]] == ["Asha Rao"]
    assert next(r for r in intern["team"] if r["name"] == "Rohan Kulkarni")["text"] == "" and "7 pm" not in json.dumps(intern, ensure_ascii=False)
    assert "email" not in json.dumps(intern) and "phone" not in json.dumps(intern)


def test_each_person_has_their_own_chats(web):
    store = web.app.state.store
    t = team_of(store)
    web.post("/api/v1/auth/setup", json=OWNER)
    rohan, sneha = join(web, t["rohan"]), join(web, t["sneha"])
    owners = web.post("/api/v1/conversations").json()
    his = rohan.post("/api/v1/conversations").json()
    assert [c["id"] for c in rohan.get("/api/v1/conversations").json()] == [his["id"]]
    assert [c["id"] for c in web.get("/api/v1/conversations").json()] == [owners["id"]] and sneha.get("/api/v1/conversations").json() == []
    for other in (sneha, web):
        assert other.get(f"/api/v1/conversations/{his['id']}/messages").status_code == 404
        assert other.patch(f"/api/v1/conversations/{his['id']}", json={"title": "Mine"}).status_code == 404
        assert other.delete(f"/api/v1/conversations/{his['id']}").status_code == 404
        assert other.post(f"/api/v1/conversations/{his['id']}/messages", json={"text": "hi"}).status_code == 404
    assert rohan.get(f"/api/v1/conversations/{owners['id']}/messages").status_code == 404
    mine = rohan.get("/api/v1/settings").json()
    assert mine.keys() >= {"timezone", "onboarded"} and "groq_key_hint" not in mine and "role_rights" not in mine


def test_a_teammates_chat_has_the_team_tools_and_never_the_owners(web, monkeypatch):
    store = web.app.state.store
    t = team_of(store)
    web.post("/api/v1/auth/setup", json=OWNER)
    rohan = join(web, t["rohan"])
    seen = {}

    async def model(api_key, model, messages, tools, effort="medium"):
        seen["prompt"], seen["tools"] = messages[0]["content"], {x["function"]["name"] for x in tools}
        yield "delta", "Here you go."
    monkeypatch.setattr(llm, "FAKE", False)
    monkeypatch.setattr(llm, "problem", lambda settings: None)
    monkeypatch.setattr(llm, "stream_turn", model)
    conv = rohan.post("/api/v1/conversations").json()
    ask = {"text": "what is on my board? email calendar notion contacts schedule", "mode": "auto"}
    with rohan.stream("POST", f"/api/v1/conversations/{conv['id']}/messages", json=ask) as r:
        body = "".join(r.iter_text())
    assert '"type": "done"' in body, body[-400:]
    assert {"my_boards", "board_info", "log_board_progress", "board_task", "my_availability"} <= seen["tools"]
    owner_tools = {"send_email", "list_emails", "create_board", "delete_board", "send_message", "list_contacts", "schedule_task",
                   "board_status", "get_events", "search_notion", "read_chat", "expense_balances", "search_jira_issues"}
    assert not seen["tools"] & owner_tools
    assert "Rohan Kulkarni is on" in seen["prompt"] and "hasn't connected any account of their own" in seen["prompt"]
    assert store.row("SELECT COUNT(*) AS n FROM audit_log WHERE action='team.turn' AND actor=?", (f"contact:{t['rohan']}",))["n"] == 1
    roles.set_member(store, t["rohan"], switches={"limit": 1})                               # the daily limit counts on the web too
    assert rohan.post(f"/api/v1/conversations/{conv['id']}/messages", json={"text": "again"}).status_code == 429


# ---------------------------------------------------------------- their own connectors

def test_a_teammates_connectors_are_their_own(web):
    store = web.app.state.store
    t = team_of(store)
    web.post("/api/v1/auth/setup", json=OWNER)
    vault.set(vault.NOTION_TOKEN, "secret_owner_token_0123456789")                          # the owner's own Notion
    sneha, asha = join(web, t["sneha"]), join(web, t["asha"])
    mine = {c["id"]: c for c in sneha.get("/api/v1/connections").json()}
    assert set(mine) == {"gmail", "calendar", "drive", "notion"} and mine["notion"]["state"] == "not_set_up"   # not the owner's
    assert {c["id"]: c for c in web.get("/api/v1/connections").json()}["notion"]["state"] == "connected"
    assert sneha.post("/api/v1/connections/notion", json={"token": "secret_snehas_own_token_987654"}).status_code == 200
    acct = auth.for_contact(store, t["sneha"])["id"]
    assert vault.get(vault.NOTION_TOKEN) == "secret_owner_token_0123456789"                  # the owner's is untouched
    with vault.scoped(acct):
        assert vault.get(vault.NOTION_TOKEN) == "secret_snehas_own_token_987654"
        assert vault._key(vault.TELEGRAM_TOKEN) == vault.TELEGRAM_TOKEN and vault._key(vault.GOOGLE_CLIENT) == vault.GOOGLE_CLIENT   # only personal keys move
    assert {c["id"]: c for c in sneha.get("/api/v1/connections").json()}["notion"]["state"] == "connected"
    assert asha.get("/api/v1/connections").json() == []                                      # an intern: no own connectors
    assert asha.post("/api/v1/connections/notion", json={"token": "secret_ashas_own_token_1234567"}).status_code == 403
    assert sneha.post("/api/v1/connections/google/credentials").status_code == 403           # the OAuth client is the workspace's
    assert sneha.delete("/api/v1/connections/notion").status_code == 200
    with vault.scoped(acct):
        assert vault.get(vault.NOTION_TOKEN) is None
    assert vault.get(vault.NOTION_TOKEN) == "secret_owner_token_0123456789"
    sneha.post("/api/v1/connections/notion", json={"token": "secret_snehas_own_token_987654"})
    web.delete(f"/api/v1/team/members/{t['sneha']}/web-access")                               # removed: what she connected is forgotten
    with vault.scoped(acct):
        assert vault.get(vault.NOTION_TOKEN) is None


async def test_a_tool_call_runs_as_the_account_it_was_made_for(store):
    """The vault scope reaches a built-in tool through the hub (request metadata), and decides whose secret it reads."""
    import server  # noqa: F401 - registers tools
    from donna.hub import MCPHub
    from mcp_instance import mcp
    from tools import notion_tools
    seen = []
    original = notion_tools.token

    def spy():
        seen.append((vault.scope.get(), original()))
        return None
    notion_tools.token = spy
    hub = MCPHub(store, mcp)
    await hub.start()
    try:
        vault.set(vault.NOTION_TOKEN, "secret_owner")
        with vault.scoped("a_sneha"):
            vault.set(vault.NOTION_TOKEN, "secret_sneha")
        tool = next(x for x in hub.builtin_tools if x.name == "search_notion")
        await hub.call(tool, {"query": "x"})
        await hub.call(tool, {"query": "x"}, scope="a_sneha")
        await hub.call(tool, {"query": "x"}, scope="a_nobody")
        assert seen == [("", "secret_owner"), ("a_sneha", "secret_sneha"), ("a_nobody", None)]
        assert vault.scope.get() == ""
    finally:
        notion_tools.token = original
        await hub.stop()


def test_own_connections_unlock_only_their_tools_in_a_teammates_turn():
    class T:   # a tool, as permissions.decide reads it
        def __init__(self, name, group, confirm=False, server="donna"):
            self.name, self.group, self.confirm, self.server, self.writes = name, group, confirm, server, confirm
    ctx = permissions.TurnContext(audience="contact", channel_id="web", capabilities={"general": "on", "email.read": "on"},
                                  on_gated="confirm", scope="a_sneha", own_groups={"gmail"})
    assert permissions.decide(ctx, T("list_emails", "gmail")) == "allow" and permissions.decide(ctx, T("send_email", "gmail", True)) == "approve"
    assert permissions.decide(ctx, T("get_events", "calendar")) == "deny"                    # not connected by them
    assert permissions.decide(ctx, T("get_weather", "weather")) == "allow"
    assert permissions.decide(ctx, T("github__list", "ext1", server="ext1")) == "deny"       # the workspace's servers aren't theirs
    ctx.own_groups = set()
    assert permissions.decide(ctx, T("list_emails", "gmail")) == "deny"                      # the owner's switches never apply on the web


# ---------------------------------------------------------------- scheduled tasks

def test_what_a_teammate_sees_and_sets_on_the_schedule(store):
    from fastapi import HTTPException

    from donna import member_web
    t = team_of(store)

    def member(name):
        acct = {"id": "a_" + name, "email": f"{name}@example.com", "name": name, "is_owner": 0, "contact_id": t[name], "password": "x"}
        return auth.member(store, acct)
    rohan, sneha = member("rohan"), member("sneha")
    tasks = [
        {"id": "1", "type": "reminder", "deliver_contact_id": t["rohan"], "board_id": None, "prompt": "", "title": "Mine"},
        {"id": "2", "type": "ai_task", "deliver_contact_id": t["rohan"], "board_id": None, "prompt": "Ask Rohan about the delay", "title": "About him"},
        {"id": "3", "type": "ai_task", "deliver_contact_id": None, "board_id": t["kaveri"], "prompt": "Summarise for the client", "title": "Kaveri weekly"},
        {"id": "4", "type": "reminder", "deliver_contact_id": None, "board_id": t["secret"], "prompt": "", "title": "Secret Co"},
        {"id": "5", "type": "ai_task", "deliver_contact_id": None, "board_id": None, "prompt": "Check my email", "title": "The owner's own"},
    ]
    assert [x["id"] for x in member_web.tasks(store, rohan, tasks)] == ["1"]                 # a member: only his own reminders
    lead = member_web.tasks(store, sneha, tasks)                                             # a lead: also her boards' tasks, read-only
    assert [(x["id"], x["mine"], x["prompt"]) for x in lead] == [("3", False, "")]
    roles.set_member(store, t["sneha"], switches={"schedule": "all"})
    assert [x["id"] for x in member_web.tasks(store, member("sneha"), tasks)] == ["1", "2", "3", "4", "5"]
    assert all(x["prompt"] == "" for x in member_web.tasks(store, member("sneha"), tasks))  # never what Donna was told to do
    made = member_web.reminder(rohan, {"title": "Call the clinic", "run_at": "2027-01-05T10:00", "deliver_contact_id": t["sneha"],
                                       "permission_mode": "auto", "prompt": "do things", "notification_channels": ["owner_chat"]})
    assert made == {"run_at": "2027-01-05T10:00", "title": "Call the clinic", "type": "reminder", "permission_mode": "manual",
                    "message": "⏰ Reminder: Call the clinic", "deliver_contact_id": t["rohan"]}
    with pytest.raises(HTTPException):
        member_web.reminder(rohan, {"title": "x", "type": "ai_task"})
    roles.set_member(store, t["rohan"], switches={"reminders": False})
    with pytest.raises(HTTPException):
        member_web.reminder(member("rohan"), {"title": "x"})
