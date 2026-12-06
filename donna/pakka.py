"""Pakka, the owner's expense tracker, through its Splitwise-compatible API (/api/v3.0).

Pakka runs on the owner's own machine (127.0.0.1, or the VM over Tailscale). Donna only calls the
Splitwise-style endpoints: get_current_user, get_friends, get_groups, get_expenses, create_expense,
update_expense, delete_expense, create_friend, get_categories. The server address and API key live
in the vault.

Who a call is for: `as_person` is empty for the owner. On a contact's turn agent._run_tool sets it to
the contact's name, whatever the model wrote. Such a call is then limited to the groups that person
is in, and the people in them. "me" in tool arguments means whoever Donna is serving.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import time
from datetime import date as Date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.parse import urlsplit

import httpx

from . import vault

TIMEOUT = 20
ME = "me"
NOT_CONNECTED = ("Pakka isn't connected yet. Open Donna → Connections → Pakka expenses and add the server address "
                 "and API key.")
MAX_PAISE = 1_00_00_000_00  # ₹1 crore: anything bigger is a typo


class PakkaError(Exception):
    """A failure the user can act on; the message is shown as it is."""


# ------------------------------------------------------------------ connection
def normalize_url(url: str) -> str:
    """'donna.tailnet.ts.net:8444' → 'https://donna.tailnet.ts.net:8444'. Plain http only for this machine
    or a Tailscale address (100.64.0.0/10), whose traffic WireGuard already encrypts."""
    raw = (url or "").strip().rstrip("/")
    if not raw:
        raise PakkaError("Enter the Pakka server address.")
    if not re.match(r"^https?://", raw, re.I):
        host = raw.split("/")[0].rsplit(":", 1)[0]
        raw = ("http://" if _private_host(host) else "https://") + raw
    parts = urlsplit(raw)
    if parts.path not in ("", "/") or parts.query or parts.fragment or not parts.hostname:
        raise PakkaError("Enter only the server address, like https://donna.your-tailnet.ts.net:8444.")
    if parts.scheme == "http" and not _private_host(parts.hostname):
        raise PakkaError("Use https for a server on another machine (tailscale serve gives you one).")
    return f"{parts.scheme}://{parts.netloc}"


def _private_host(host: str) -> bool:
    if host in ("localhost",):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip in ipaddress.ip_network("100.64.0.0/10")


def connected() -> bool:
    return bool(vault.get(vault.PAKKA_URL) and vault.get(vault.PAKKA_KEY))


def _errors(body) -> str:
    """Splitwise reports problems as errors: {base: [...]} (or a list, or a string)."""
    errs = body.get("errors") if isinstance(body, dict) else None
    if not errs:
        return body.get("error", "") if isinstance(body, dict) else ""
    if isinstance(errs, dict):
        return "; ".join(str(m) for v in errs.values() for m in (v if isinstance(v, list) else [v]))
    if isinstance(errs, list):
        return "; ".join(map(str, errs))
    return str(errs)


async def request(method: str, path: str, *, url: str = "", key: str = "", body: dict | None = None,
                  params: dict | None = None, idempotency_key: str = "") -> dict:
    url, key = url or vault.get(vault.PAKKA_URL) or "", key or vault.get(vault.PAKKA_KEY) or ""
    if not (url and key):
        raise PakkaError(NOT_CONNECTED)
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    try:
        async with httpx.AsyncClient(base_url=f"{url}/api/v3.0", timeout=TIMEOUT, headers=headers) as c:
            r = await c.request(method, path, json=body, params=params)
    except httpx.HTTPError as e:
        raise PakkaError(f"Can't reach Pakka at {url}. Is the server running (and Tailscale on)?") from e
    if r.status_code == 401:
        raise PakkaError("Pakka rejected the API key. Make a new one (pakka-server add-key donna) and reconnect.")
    try:
        data = r.json() if r.content else {}
    except ValueError:
        raise PakkaError(f"Pakka answered {r.status_code} with something that isn't JSON. Check the address.")
    if r.status_code == 404:
        raise PakkaError("Pakka couldn't find that. Check the id (list the expenses first).")
    problem = _errors(data)
    if r.status_code >= 400 or problem:
        raise PakkaError(f"Pakka refused: {problem or r.status_code}")
    return data


# ------------------------------------------------------------------ money
def paise(value) -> int:
    """'1,250', '₹1250.5', 1250 → paise."""
    text = re.sub(r"[₹,\s]|rs\.?|inr", "", str(value if value is not None else ""), flags=re.I)
    try:
        amount = (Decimal(text) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise PakkaError(f"'{value}' isn't an amount. Use a number of rupees, like 650 or 650.50.") from None
    if amount <= 0 or amount > MAX_PAISE:
        raise PakkaError(f"'{value}' isn't a sensible amount.")
    return int(amount)


def rupees(p: int) -> str:
    sign = "-" if p < 0 else ""
    whole, frac = divmod(abs(p), 100)
    return f"{sign}₹{whole:,}" + (f".{frac:02d}" if frac else "")


def _amount(text) -> int:
    """Pakka's '650.00' → paise."""
    return int((Decimal(str(text or "0")) * 100).quantize(Decimal(1)))


def split_equally(total: int, n: int) -> list[int]:
    base, extra = divmod(total, n)
    return [base + (1 if i < extra else 0) for i in range(n)]


# ------------------------------------------------------------------ people and groups
class Book:
    """Who is who, read once per tool call: you, your friends in Pakka, and the groups."""

    def __init__(self, me: dict, friends: list[dict], groups: list[dict]):
        self.me = me
        self.friends = friends
        self.groups = groups
        self.names = {ME: _full(me)} | {str(f["id"]): _full(f) for f in friends}
        for g in groups:
            for m in g.get("members", []):
                self.names.setdefault(str(m["id"]), _full(m))

    @classmethod
    async def load(cls) -> "Book":
        me = (await request("GET", "/get_current_user"))["user"]
        friends = (await request("GET", "/get_friends")).get("friends", [])
        groups = (await request("GET", "/get_groups")).get("groups", [])
        return cls(me, friends, groups)

    def name(self, pid: str) -> str:
        return self.names.get(str(pid), "someone")

    def person(self, name: str, serving: str = ME, among: set[str] | None = None) -> str:
        """A name (or "me") → a Pakka person id. Exact name, then a unique first name, then a unique prefix."""
        name = (name or "").strip()
        text = name.lower()
        if text in ("me", "i", "myself", "mine", "self"):
            return serving
        pool = {pid: n for pid, n in self.names.items() if among is None or pid in among}
        for test in (lambda n: n.lower() == text,
                     lambda n: n.lower().split()[0] == text if n else False,
                     lambda n: n.lower().startswith(text)):
            hits = [pid for pid, n in pool.items() if test(n)]
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                raise PakkaError(f"'{name}' could be {', '.join(pool[h] for h in hits)}. Use the full name.")
        known = ", ".join(sorted(n for pid, n in pool.items() if pid != ME)) or "nobody yet"
        raise PakkaError(f"No one called '{name}' in Pakka (known: {known}). Check the spelling, or add them first "
                         "with add_expense_person.")

    def group(self, name: str) -> dict | None:
        text = (name or "").strip().lower()
        if not text:
            return None
        for test in (lambda g: str(g["id"]).lower() == text or g["name"].lower() == text,
                     lambda g: text in g["name"].lower()):
            hits = [g for g in self.groups if test(g)]
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                raise PakkaError(f"'{name}' could be {', '.join(g['name'] for g in hits)}. Use the full group name.")
        raise PakkaError(f"No group called '{name}' (groups: {', '.join(g['name'] for g in self.groups) or 'none yet'}).")

    def members(self, g: dict) -> list[str]:
        return [str(m["id"]) for m in g.get("members", [])]

    def groups_of(self, pid: str) -> list[dict]:
        return [g for g in self.groups if pid in self.members(g)]


def _full(u: dict) -> str:
    return " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x).strip() or str(u.get("id"))


async def serving(book: Book, as_person: str) -> str:
    """The Pakka person this call is for: the owner, or the contact named by agent._run_tool."""
    if not as_person.strip():
        return ME
    if as_person.startswith(LINKED):  # the contact is linked to a Pakka person (Contacts → Expenses)
        pid = as_person[len(LINKED):]
        if pid not in book.names or pid == ME:
            raise PakkaError("The Pakka person linked to this contact isn't in Pakka any more. Tell them you'll pass it on "
                             "to the owner, who can link them again in Contacts.")
    else:
        try:
            pid = book.person(as_person, serving="", among=set(book.names) - {ME})
        except PakkaError:
            raise PakkaError(f"{as_person} isn't linked to anyone in Pakka. Tell them you'll pass it on to the owner, who "
                             "can link them in Contacts → Expenses.") from None
    if not book.groups_of(pid):
        raise PakkaError(f"{book.name(pid)} isn't in any shared group in Pakka. Tell them you'll pass it on.")
    return pid


LINKED = "id:"


def as_person_for(contact: dict | None) -> str:
    """What agent._run_tool puts in a Pakka call's as_person: '' for the owner, else the contact's link (or name)."""
    if not contact:
        return ""
    return f"{LINKED}{contact['pakka_person_id']}" if contact.get("pakka_person_id") else contact["display_name"]


def _people(book: Book, text: str, who: str, among: set[str] | None) -> list[str]:
    out: list[str] = []
    for part in re.split(r",|\band\b|&|\+", text or ""):
        if part.strip():
            pid = book.person(part, who, among)
            if pid not in out:
                out.append(pid)
    return out


def _amounts(book: Book, text: str, who: str, among: set[str] | None) -> dict[str, int]:
    """'Rahul=400, me=800' (or 'Rahul: 400') → {id: paise}."""
    out: dict[str, int] = {}
    for part in (text or "").split(","):
        if not part.strip():
            continue
        m = re.match(r"\s*(.+?)\s*[=:]\s*(.+?)\s*$", part)
        if not m:
            raise PakkaError(f"Write each share as name=amount, like 'Rahul=400, me=800' (got '{part.strip()}').")
        pid = book.person(m.group(1), who, among)
        out[pid] = out.get(pid, 0) + paise(m.group(2))
    return out


def shares(book: Book, total: int, *, who: str, group: dict | None, paid_by: str, split_between: str,
           exact_shares: str) -> list[dict]:
    """Works out paid and owed per person, in paise, so both add up to the total exactly."""
    among = set(book.members(group)) if group else None
    if exact_shares.strip():
        owed = _amounts(book, exact_shares, who, among)
        if sum(owed.values()) != total:
            raise PakkaError(f"The shares add up to {rupees(sum(owed.values()))}, not {rupees(total)}.")
    else:
        people = _people(book, split_between, who, among) if split_between.strip() else (book.members(group) if group else [])
        if not people:
            raise PakkaError("Say who shares it (split_between), or give a group to split it between all its members.")
        owed = dict(zip(people, split_equally(total, len(people))))
    if "=" in paid_by or ":" in paid_by:
        paid = _amounts(book, paid_by, who, among)
        if sum(paid.values()) != total:
            raise PakkaError(f"What was paid adds up to {rupees(sum(paid.values()))}, not {rupees(total)}.")
    else:
        payers = _people(book, paid_by or "me", who, among)
        if len(payers) != 1:
            raise PakkaError("For several payers write paid_by as name=amount, like 'me=700, Rahul=500'.")
        paid = {payers[0]: total}
    people = list(dict.fromkeys([*paid, *owed]))
    if len(people) < 2:
        raise PakkaError("A shared bill needs at least two people. (Personal expenses go in the Pakka app.)")
    return [{"user_id": p, "paid_share": f"{paid.get(p, 0) / 100:.2f}", "owed_share": f"{owed.get(p, 0) / 100:.2f}"}
            for p in people]


def _check_contact(book: Book, who: str, group: dict | None, users: list[dict]) -> None:
    """A contact may only add bills inside a group they're in, that include them, among its members."""
    if who == ME:
        return
    if not group:
        raise PakkaError("Say which group it's for (one they're in).")
    members = set(book.members(group))
    if who not in members:
        raise PakkaError("They aren't in that group.")
    ids = {u["user_id"] for u in users}
    if who not in ids:
        raise PakkaError("They can only add bills they share in.")
    if not ids <= members:
        raise PakkaError("Everyone in the bill must be in the group.")


def idempotency_key(*parts) -> str:
    """The same bill sent twice within ten minutes (a retry) is saved once."""
    window = int(time.time() // 600)
    return hashlib.sha256(json.dumps([*parts, window], sort_keys=True, default=str).encode()).hexdigest()[:40]


def iso_date(text: str) -> str | None:
    """'2026-12-05', 'today', 'yesterday' → an ISO time at local noon (the date stays right in any timezone)."""
    t = (text or "").strip().lower()
    if not t:
        return None
    if t in ("today", "aaj"):
        d = Date.today()
    elif t in ("yesterday", "kal"):
        d = Date.today() - timedelta(days=1)
    else:
        try:
            d = Date.fromisoformat(t)
        except ValueError:
            raise PakkaError(f"'{text}' isn't a date. Use YYYY-MM-DD.") from None
    if d > Date.today() + timedelta(days=1):
        raise PakkaError("That date is in the future.")
    return datetime(d.year, d.month, d.day, 12).astimezone().isoformat()


async def category_id(name: str) -> str | None:
    text = (name or "").strip().lower()
    if not text:
        return None
    cats = (await request("GET", "/get_categories")).get("categories", [])
    flat = [c for top in cats for c in [top, *(top.get("subcategories") or [])]]
    for test in (lambda c: c["name"].lower() == text, lambda c: text in c["name"].lower()):
        hits = [c for c in flat if test(c)]
        if hits:
            return str(hits[0]["id"])
    return None  # unknown: Pakka files it under Other


# ------------------------------------------------------------------ formatting
def expense_line(book: Book, e: dict) -> str:
    when = local_day(e.get("date"))
    users = e.get("users", [])
    payers = [u for u in users if _amount(u["paid_share"])]
    paid = ", ".join(f"{book.name(u['user_id'])} {rupees(_amount(u['paid_share']))}" for u in payers)
    group = next((g["name"] for g in book.groups if str(g["id"]) == str(e.get("group_id"))), "")
    if e.get("payment"):
        to = next((u for u in users if _amount(u["owed_share"])), None)
        text = f"{when} · payment: {paid.split(' ₹')[0]} paid {book.name(to['user_id']) if to else '?'} {rupees(_amount(e['cost']))}"
    else:
        split = ", ".join(f"{book.name(u['user_id'])} {rupees(_amount(u['owed_share']))}" for u in users if _amount(u["owed_share"]))
        text = f"{when} · {e['description']} {rupees(_amount(e['cost']))} · paid by {paid} · split {split}"
        if e.get("repeats"):
            text += f" · repeats {e.get('repeat_interval')}"
    return f"- {text}{f' · {group}' if group else ''} (id {e['id']})"


def local_day(iso: str | None) -> str:
    """Pakka sends UTC; the owner thinks in local days (a 9 am IST bill is the previous day in UTC)."""
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone().date().isoformat()
    except ValueError:
        return str(iso or "")[:10]


async def balances() -> dict:
    """Everything the balance card shows, from the owner's side (positive = they owe you)."""
    book = await Book.load()
    net = lambda e: sum(_amount(b.get("amount")) for b in e.get("balance") or [] if b.get("currency_code", "INR") == "INR")  # noqa: E731
    friends = [{"id": str(f["id"]), "name": _full(f), "net": net(f)} for f in book.friends]
    groups = []
    for g in book.groups:
        debts = g.get("simplified_debts") if g.get("simplify_by_default") else g.get("original_debts")
        groups.append({
            "id": str(g["id"]), "name": g["name"], "type": g.get("group_type", "other"), "simplified": bool(g.get("simplify_by_default")),
            "members": [{"id": str(m["id"]), "name": _full(m), "net": net(m)} for m in g.get("members", [])],
            "debts": [{"from": str(d["from"]), "to": str(d["to"]), "from_name": book.name(d["from"]), "to_name": book.name(d["to"]),
                       "amount": _amount(d["amount"])} for d in debts or []],
        })
    return {"me": book.name(ME), "get_back": sum(max(0, f["net"]) for f in friends),
            "owe": sum(max(0, -f["net"]) for f in friends), "friends": friends, "groups": groups}


def debt_line(book: Book, d: dict) -> str:
    return f"{book.name(d['from'])} pays {book.name(d['to'])} {rupees(_amount(d['amount']))}"
