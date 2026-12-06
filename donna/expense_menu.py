"""Shared expenses on WhatsApp/Telegram, the quick way (ChannelManager calls this before any model call).

- "@donna expenses" (or hisab, kharcha, split…) without an amount → a menu: a WhatsApp poll, numbered text elsewhere.
- ➕ Add a bill / 💸 I paid someone → a fill-in template; their next message (no trigger needed) goes to Donna, who
  makes the draft card they save themselves (donna/expense_drafts.py).
- 📊 My balance / 🧾 Recent bills → answered here in code from Pakka: no model call, so no Groq quota.
- A message with an amount ("@donna 450 gas") skips the menu and goes straight to Donna.

Menu ids are namespaced ("exp:…") so they live next to the away menu's in channel_conversations.menu_flow.
"""
from __future__ import annotations

import re
from datetime import datetime

from . import pakka
from .pakka import ME, Book, PakkaError, rupees

MENU_SECONDS = 30 * 60   # a typed "1".."4" counts as a menu answer for this long after the menu was sent
FLOW_SECONDS = 30 * 60   # after Add / I paid, their next messages reach Donna without the trigger word

OPTIONS = [
    {"id": "exp:add", "label": "➕ Add a bill"},
    {"id": "exp:pay", "label": "💸 I paid someone"},
    {"id": "exp:balance", "label": "📊 My balance"},
    {"id": "exp:recent", "label": "🧾 Recent bills"},
]
BY_ID = {o["id"]: o for o in OPTIONS}
QUESTION = "Shared expenses · what would you like to do?"
FOOTER = "Reply *expenses* any time for this menu."

_EXPENSE = re.compile(
    r"\b(expenses?|bills?|split|splits|hisa+b|kharch[ae]?|kharcha|paise|owe[sd]?|balance|baa?ki|udha+r|settle|"
    r"paid|pay|payment|spent|kitna|kiti|due|share)\b", re.I)
_BALANCE = re.compile(r"\b(balance|owe[sd]?|baa?ki|hisa+b|kitna|kiti|due|udha+r|settle[d]?)\b", re.I)
_RECENT = re.compile(r"\b(recent|last|latest|history|list|show|kon[se]?|which)\b", re.I)
_AMOUNT = re.compile(r"\d")
_WORDS = {  # typed answers to the menu (besides 1-4)
    "exp:add": re.compile(r"^\s*(add|bill|new( bill)?|expense)\s*[.!]*\s*$", re.I),
    "exp:pay": re.compile(r"^\s*(paid|pay|payment|settle( up)?)\s*[.!]*\s*$", re.I),
    "exp:balance": re.compile(r"^\s*(balance|owe|hisa+b|baa?ki)\s*[?.!]*\s*$", re.I),
    "exp:recent": re.compile(r"^\s*(recent|bills|history|list)\s*[?.!]*\s*$", re.I),
}


def classify(text: str) -> str | None:
    """What an expense message wants: 'model' (it has an amount: let Donna draft it), 'balance', 'recent', 'menu',
    or None (not about expenses)."""
    t = (text or "").strip()
    if not t or not _EXPENSE.search(t):
        return None
    if _AMOUNT.search(t):
        return "model"
    if _BALANCE.search(t) and not re.search(r"\b(add|paid|pay)\b", t, re.I):
        return "balance"
    if _RECENT.search(t) and re.search(r"\b(bills?|expenses?)\b", t, re.I):
        return "recent"
    if len(t.split()) <= 4 or _STRONG.search(t):
        return "menu"
    return None  # a longer sentence that only mentions a bill ("remind me to pay the bill"): Donna handles it


_STRONG = re.compile(r"\b(expenses?|hisa+b|kharch[ae]?|kharcha|split|splits)\b", re.I)
_OWNER = re.compile(r"^\s*(expenses?|expense menu|balances?|hisa+b|bills|recent bills)\s*[?.!]*\s*$", re.I)


def owner_command(text: str) -> str | None:
    """Your own chat: only these short commands are answered in code ('menu', 'balance' or 'recent')."""
    m = _OWNER.match(text or "")
    if not m:
        return None
    word = m.group(1).lower()
    return "balance" if word.startswith(("balance", "hisa")) else "recent" if "bills" in word else "menu"


def option_by_vote(text: str) -> dict | None:
    t = (text or "").strip()
    return next((o for o in OPTIONS if o["label"] == t), None)


def parse_choice(text: str) -> dict | None:
    t = (text or "").strip()
    if re.fullmatch(r"[1-4]", t):
        return OPTIONS[int(t) - 1]
    return next((BY_ID[i] for i, rx in _WORDS.items() if rx.match(t)), None)


def fallback() -> str:
    """The menu as numbered text (Telegram, or when a poll can't be sent)."""
    return QUESTION + "\n" + "\n".join(f"{i}. {o['label']}" for i, o in enumerate(OPTIONS, 1)) + "\nReply with a number."


def template(option_id: str, owner: str, others: list[str]) -> str:
    """The fill-in message after ➕ Add a bill / 💸 I paid someone."""
    other = others[0] if others else owner
    if option_id == "exp:pay":
        return (f"💸 Tell me who you paid and how much, like:\n*paid {other} 300*\n"
                f"I'll show it to you before anything is saved.")
    return (f"➕ Send the bill like this:\n*450 gas*\n\nAdd if needed:\n"
            f"• *paid by {other}* (if they paid, not you)\n"
            f"• *only me & {other}* (if not everyone shares it)\n"
            f"• *split 60/40* or *me 300, {other} 150*\n\n"
            f"I'll show you the split; nothing is saved until you tap ✅ Save.")


def flow_instructions(option_id: str) -> str:
    if option_id == "exp:pay":
        return ("[They tapped 'I paid someone' in the expenses menu. Their message says who they paid and how much: "
                "call settle_up right away (from_person=me unless they say otherwise). Ask only if the amount or the "
                "person is missing.]")
    return ("[They tapped 'Add a bill' in the expenses menu. Their message describes a bill: call add_shared_expense "
            "right away. Defaults: paid_by=me, split equally among everyone in their group, today, the group they're in. "
            "Ask only if the amount is missing.]")


# ------------------------------------------------------------------ answers in code
def _net(entity: dict | None) -> int:
    if not entity:
        return 0
    return sum(pakka._amount(b.get("amount")) for b in entity.get("balance") or [] if b.get("currency_code", "INR") == "INR")


def _debts(g: dict) -> list[dict]:
    return (g.get("simplified_debts") if g.get("simplify_by_default") else g.get("original_debts")) or []


async def balance_text(as_person: str) -> str:
    """'📊 Your balance' for a contact (their groups only), or everyone's for the owner (as_person '')."""
    book = await Book.load()
    who = await pakka.serving(book, as_person)
    lines: list[str] = []
    if who == ME:
        owed = sum(max(0, _net(f)) for f in book.friends)
        owe = sum(max(0, -_net(f)) for f in book.friends)
        lines.append(f"📊 *Balances* · you get back *{rupees(owed)}* · you owe *{rupees(owe)}*")
        for f in book.friends:
            n = _net(f)
            if n:
                lines.append(f"• {pakka._full(f)} owes you {rupees(n)}" if n > 0 else f"• you owe {pakka._full(f)} {rupees(-n)}")
        if len(lines) == 1:
            lines.append("Everyone is settled up. ✨")
        return "\n".join(lines)
    total = 0
    lines.append("📊 *Your balance*")
    for g in book.groups_of(who):
        mine = []
        for d in _debts(g):
            amt = pakka._amount(d["amount"])
            if str(d["from"]) == who:
                mine.append(f"you owe {book.name(d['to'])} {rupees(amt)}")
                total -= amt
            elif str(d["to"]) == who:
                mine.append(f"{book.name(d['from'])} owes you {rupees(amt)}")
                total += amt
        lines.append(f"*{g['name']}*: " + ("; ".join(mine) if mine else "settled up ✨"))
    if total:
        lines.append(f"\nOverall: {'you get back' if total > 0 else 'you owe'} *{rupees(abs(total))}*")
        if total < 0:
            lines.append("Paid it back? Reply *paid* and I'll record it.")
    return "\n".join(lines)


async def recent_text(as_person: str, limit: int = 5) -> str:
    """'🧾 Recent bills': the last few bills (theirs only, for a contact) with their share of each."""
    book = await Book.load()
    who = await pakka.serving(book, as_person)
    params: dict = {"limit": limit * 2}
    if who != ME:
        params["friend_id"] = who
    found = (await pakka.request("GET", "/get_expenses", params=params)).get("expenses", [])
    if who != ME:
        allowed = {str(g["id"]) for g in book.groups_of(who)}
        found = [e for e in found if str(e.get("group_id")) in allowed]
    found = [e for e in found if not e.get("deleted_at")][:limit]
    if not found:
        return "🧾 No shared bills yet. Reply *add* to add one."
    lines = ["🧾 *Recent bills*"]
    for e in found:
        users = {str(u["user_id"]): u for u in e.get("users", [])}
        payer = next((book.name(uid) for uid, u in users.items() if pakka._amount(u.get("paid_share"))), "someone")
        me = who if who != ME else ME
        share = pakka._amount(users.get(me, {}).get("owed_share")) if me in users else 0
        day = _short_day(e.get("date"))
        payer = "you" if payer == book.name(me) else payer
        if e.get("payment"):
            to = next((book.name(uid) for uid, u in users.items() if pakka._amount(u.get("owed_share"))), "?")
            lines.append(f"• {day} · {payer} paid {'you' if to == book.name(me) else to} {rupees(pakka._amount(e['cost']))}")
        else:
            lines.append(f"• {day} · {e['description']} {rupees(pakka._amount(e['cost']))} · {payer} paid"
                         + (f" · your share {rupees(share)}" if share else ""))
    return "\n".join(lines)


def _short_day(iso: str | None) -> str:
    day = pakka.local_day(iso)
    try:
        d = datetime.fromisoformat(day)
    except ValueError:
        return day
    return f"{d.day} {d.strftime('%b')}"


def setup_reply(owner: str) -> str:
    return (f"Shared expenses aren't set up for you yet. I've let {owner} know; once {owner} adds you, you can add "
            f"bills and check your balance here.")


async def others_in_groups(as_person: str) -> tuple[str, list[str]]:
    """(owner's name, the other people in this person's groups): names for the templates."""
    try:
        book = await Book.load()
        who = await pakka.serving(book, as_person)
    except PakkaError:
        return "", []
    names: list[str] = []
    for g in book.groups_of(who) if who != ME else book.groups:
        for pid in book.members(g):
            if pid != who and book.name(pid) not in names:
                names.append(book.name(pid))
    return book.name(ME), names
