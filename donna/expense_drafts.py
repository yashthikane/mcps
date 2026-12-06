"""Bills and payments Donna proposes before anything reaches Pakka.

The model only fills a draft (add_shared_expense / settle_up). Nothing is written to Pakka until the person
confirms: Save on the web card, the Save poll option or "1"/"save" on WhatsApp and Telegram. Confirmation is
parsed in code, never by the model. Saving sends one create_expense with an idempotency key made from the
draft, so a double tap, a second vote or a retry saves one bill.

A contact's draft is checked again on saving (their groups only, the bill must include them). If their
"Add shared bills" permission is set to approval, their confirmed draft waits for the owner as an approval
(tool save_expense_draft), with the full split in its description.
"""
from __future__ import annotations

import io
import json
import re
import time
from datetime import datetime

from . import audit, contacts, pakka, permissions
from .pakka import ME, Book, PakkaError, rupees

DRAFT_TTL = 30 * 60      # an unconfirmed draft expires after 30 minutes
UNDO_WINDOW = 10 * 60    # a saved bill can be undone from the chat for 10 minutes
KINDS = ("bill", "payment")
DRAFT_TOOLS = {"add_shared_expense": "bill", "settle_up": "payment"}
DRAFT_ID = re.compile(r"\bDraft (B\d{1,7})\b")

POLL_SAVE, POLL_CHANGE, POLL_CANCEL = "✅ Save", "✏️ Change something", "✖️ Cancel"
POLL = [POLL_SAVE, POLL_CHANGE, POLL_CANCEL]
SAVE_WORDS = re.compile(r"^\s*(1|(?:✅️?\s*)?save( it)?|yes|yep|yeah|ok|okay|haa?n?|ho|confirm(ed)?|done|theek hai|thik hai|"
                        r"sahi hai|correct)\s*[.!👍]*\s*$", re.I)
CHANGE_WORDS = re.compile(r"^\s*(2|(?:✏️?\s*)?change( something)?|edit|change it)\s*[.!]*\s*$", re.I)
CANCEL_WORDS = re.compile(r"^\s*(3|(?:✖️?\s*)?cancel( it)?|no|nope|nahi|nako|don'?t|skip|discard)\s*[.!]*\s*$", re.I)
UNDO_WORDS = re.compile(r"^\s*undo( (it|that))?\s*[.!]*\s*$", re.I)


class DraftError(Exception):
    """A problem the person can act on; shown as it is."""


# ------------------------------------------------------------------ making a draft
def _who_name(ctx) -> str:
    """as_person for the turn's contact: their Pakka link (or name), '' for the owner."""
    return pakka.as_person_for(ctx.contact if ctx is not None and getattr(ctx, "is_contact", False) else None)


async def make(store, ctx, kind: str, args: dict, conversation_id: str | None = None) -> dict:
    """Builds a bill or payment from the model's arguments (names → Pakka people, amounts → exact paise) and
    stores it as a draft. Earlier open drafts in the same chat are superseded."""
    if kind not in KINDS:
        raise DraftError(f"Unknown kind {kind}.")
    book = await Book.load()
    who = await pakka.serving(book, _who_name(ctx))
    total = pakka.paise(args.get("amount"))
    group = book.group(str(args.get("group") or ""))
    among = set(book.members(group)) if group else None
    if kind == "bill":
        exact = str(args.get("exact_shares") or "")
        users = pakka.shares(book, total, who=who, group=group, paid_by=str(args.get("paid_by") or "me"),
                             split_between=str(args.get("split_between") or ""), exact_shares=exact)
        description = " ".join(str(args.get("description") or "").split())[:120] or "Expense"
        mode = "exact" if exact.strip() else "equal"
    else:
        frm = book.person(str(args.get("paid_by") or ""), who, among)
        to = book.person(str(args.get("paid_to") or ""), who, among)
        if frm == to:
            raise DraftError("The payer and the receiver are the same person.")
        if who != ME and who not in (frm, to):
            raise DraftError("They can only record payments they made or received.")
        if not group and who != ME:
            group = next((g for g in book.groups_of(who) if {frm, to} <= set(book.members(g))), None)
        users = [{"user_id": frm, "paid_share": f"{total / 100:.2f}", "owed_share": "0.00"},
                 {"user_id": to, "paid_share": "0.00", "owed_share": f"{total / 100:.2f}"}]
        description, mode = "Payment", "payment"
    pakka._check_contact(book, who, group, users)
    body: dict = {"cost": f"{total / 100:.2f}", "description": description, "currency_code": "INR",
                  "group_id": group["id"] if group else "0", "users": users}
    if kind == "payment":
        body["payment"] = "true"
    when = pakka.iso_date(str(args.get("date") or ""))
    if when:
        body["date"] = when
    category = ""
    if kind == "bill" and str(args.get("category") or "").strip():
        cat = await pakka.category_id(str(args["category"]))
        if cat:
            body["category_id"], category = cat, str(args["category"]).strip().title()
    notes = str(args.get("notes") or "").strip()
    if who != ME:
        notes = (notes + "\n" if notes else "") + f"(added by Donna for {book.name(who)})"
    if notes:
        body["details"] = notes[:500]
    choices = book.members(group) if group else [ME, *[str(f["id"]) for f in book.friends]]
    view = {"who": who, "names": {p: book.name(p) for p in {*choices, *(u["user_id"] for u in users)}},
            "people": choices, "group": {"id": group["id"], "name": group["name"]} if group else None,
            "category": category, "mode": mode}

    now = time.time()
    chat = ctx.channel_conversation_id if ctx is not None and getattr(ctx, "channel_conversation_id", "") else None
    if chat or conversation_id:
        store.execute("UPDATE expense_drafts SET status='superseded', updated_at=? WHERE status='draft' AND "
                      + ("channel_conversation_id=?" if chat else "conversation_id=?"), (now, chat or conversation_id))
    cur = store.execute(
        "INSERT INTO expense_drafts (kind, status, body, view, conversation_id, channel_id, channel_conversation_id, contact_id, "
        "created_at, updated_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (kind, "draft", json.dumps(body), json.dumps(view), conversation_id, (ctx.channel_id if ctx is not None else "") or "",
         chat, (ctx.contact or {}).get("id") if ctx is not None and getattr(ctx, "is_contact", False) else None,
         now, now, now + DRAFT_TTL))
    code = f"B{cur.lastrowid}"
    store.execute("UPDATE expense_drafts SET id=? WHERE seq=?", (code, cur.lastrowid))
    return get(store, code)


# ------------------------------------------------------------------ reading
def _row(store, draft_id: str) -> dict | None:
    row = store.row("SELECT * FROM expense_drafts WHERE id=?", ((draft_id or "").strip().upper(),))
    if not row:
        return None
    row["body"], row["view"], row["after"] = json.loads(row["body"]), json.loads(row["view"]), json.loads(row["after"] or "[]")
    if row["status"] == "draft" and row["expires_at"] < time.time():
        store.execute("UPDATE expense_drafts SET status='expired', updated_at=? WHERE id=? AND status='draft'", (time.time(), row["id"]))
        row["status"] = "expired"
    return row


def get(store, draft_id: str) -> dict | None:
    """The draft as the card and the chat show it (None if there's no such draft)."""
    row = _row(store, draft_id)
    return view_of(row) if row else None


def _paise(text) -> int:
    return pakka._amount(text)


def view_of(row: dict) -> dict:
    body, v = row["body"], row["view"]
    names = v["names"]
    who = v["who"]
    users = [{"id": u["user_id"], "name": names.get(u["user_id"], "someone"), "paid": _paise(u["paid_share"]),
              "owed": _paise(u["owed_share"])} for u in body["users"]]
    now = time.time()
    return {
        "id": row["id"], "kind": row["kind"], "status": row["status"], "description": body["description"],
        "cost": _paise(body["cost"]), "date": pakka.local_day(body.get("date")) if body.get("date") else datetime.now().date().isoformat(),
        "category": v.get("category", ""), "group": v.get("group"), "mode": v.get("mode", "equal"), "who": who,
        "people": [{"id": p, "name": names.get(p, "someone")} for p in v.get("people", [])],
        "users": users, "notes": body.get("details", ""), "effect": effect(row["kind"], users, who),
        "after": row["after"], "result": row["result"], "expense_id": row["expense_id"], "approval_id": row["approval_id"],
        "contact_id": row["contact_id"], "expires_at": row["expires_at"], "saved_at": row["saved_at"],
        "can_undo": row["status"] == "saved" and bool(row["saved_at"]) and now - row["saved_at"] < UNDO_WINDOW,
    }


def _name(pid: str, name: str, who: str, start: bool = False) -> str:
    if pid == who:
        return "You" if start else "you"
    return name


def effect(kind: str, users: list[dict], who: str) -> list[str]:
    """What the bill means, from the point of view of whoever Donna is serving ("Rahul owes you ₹600")."""
    if kind == "payment":
        frm = next((u for u in users if u["paid"]), None)
        to = next((u for u in users if u["owed"]), None)
        if not (frm and to):
            return []
        return [f"{_name(frm['id'], frm['name'], who, True)} paid {_name(to['id'], to['name'], who)} {rupees(frm['paid'])}"]
    payers = [u for u in users if u["paid"]]
    lines: list[str] = []
    if len(payers) == 1:
        p = payers[0]
        for u in users:
            if u["id"] != p["id"] and u["owed"]:
                lines.append(f"{_name(u['id'], u['name'], who, True)} {'owe' if u['id'] == who else 'owes'} "
                             f"{_name(p['id'], p['name'], who)} {rupees(u['owed'])}")
    else:
        for u in users:
            net = u["paid"] - u["owed"]
            if net:
                subject = _name(u["id"], u["name"], who, True)
                lines.append(f"{subject} {'get' if u['id'] == who else 'gets'} back {rupees(net)}" if net > 0
                             else f"{subject} {'owe' if u['id'] == who else 'owes'} {rupees(-net)}")
    mine = next((u for u in users if u["id"] == who and who == ME and u["owed"]), None)
    if mine:
        lines.append(f"your spending +{rupees(mine['owed'])}")
    return lines


async def position(group_id: str | None, who: str, involved: list[str]) -> list[str]:
    """Where things stand after saving: the group's settle-up lines (or, without a group, the owner's balance with
    each person in the bill), from the point of view of whoever Donna is serving."""
    book = await Book.load()
    if group_id and group_id != "0":
        g = next((x for x in book.groups if str(x["id"]) == str(group_id)), None)
        if not g:
            return []
        debts = g.get("simplified_debts") if g.get("simplify_by_default") else g.get("original_debts")
        out = []
        for d in debts or []:
            frm, to, amt = str(d["from"]), str(d["to"]), rupees(_paise(d["amount"]))
            if frm == who:
                out.append(f"you owe {book.name(to)} {amt}")
            elif to == who:
                out.append(f"{book.name(frm)} owes you {amt}")
            else:
                out.append(f"{book.name(frm)} owes {book.name(to)} {amt}")
        return [f"{g['name']}: everyone is settled up 🤝"] if not out else [f"{g['name']} now: " + " · ".join(out)]
    if who != ME:
        return []
    out = []
    for f in book.friends:
        if str(f["id"]) in involved:
            n = sum(_paise(b.get("amount")) for b in f.get("balance") or [])
            if n:
                out.append(f"{pakka._full(f)} owes you {rupees(n)}" if n > 0 else f"you owe {pakka._full(f)} {rupees(-n)}")
    return ["Now: " + " · ".join(out)] if out else []


def open_in_chat(store, channel_conversation_id: str) -> dict | None:
    """The draft waiting for an answer in this WhatsApp/Telegram chat, if any."""
    row = store.row("SELECT id FROM expense_drafts WHERE channel_conversation_id=? AND status='draft' AND expires_at>? "
                    "ORDER BY seq DESC LIMIT 1", (channel_conversation_id, time.time()))
    return get(store, row["id"]) if row else None


def undoable_in_chat(store, channel_conversation_id: str) -> dict | None:
    row = store.row("SELECT id FROM expense_drafts WHERE channel_conversation_id=? AND status='saved' AND saved_at>? "
                    "ORDER BY saved_at DESC LIMIT 1", (channel_conversation_id, time.time() - UNDO_WINDOW))
    return get(store, row["id"]) if row else None


# ------------------------------------------------------------------ saving
def _apply_edits(row: dict, edits: dict) -> dict:
    """The web card's changes: description, amount, date, and who paid / owes what (in paise)."""
    body, v = dict(row["body"]), row["view"]
    if "description" in edits:
        body["description"] = " ".join(str(edits["description"] or "").split())[:120] or body["description"]
    if edits.get("date"):
        body["date"] = pakka.iso_date(str(edits["date"]))
    if "paid" in edits or "owed" in edits or "cost" in edits:
        try:
            cost = int(edits.get("cost", _paise(body["cost"])))
            paid = {str(k): int(x) for k, x in (edits.get("paid") or {}).items() if int(x)}
            owed = {str(k): int(x) for k, x in (edits.get("owed") or {}).items() if int(x)}
        except (TypeError, ValueError):
            raise DraftError("Amounts must be whole paise.") from None
        if cost <= 0 or cost > pakka.MAX_PAISE:
            raise DraftError("Enter a sensible amount.")
        allowed = set(v.get("people", [])) | {u["user_id"] for u in row["body"]["users"]}
        people = list(dict.fromkeys([*paid, *owed]))
        if not set(people) <= allowed:
            raise DraftError("Someone in the split isn't in this group.")
        if any(x < 0 for x in [*paid.values(), *owed.values()]):
            raise DraftError("Amounts can't be negative.")
        if sum(paid.values()) != cost:
            raise DraftError(f"What was paid adds up to {rupees(sum(paid.values()))}, not {rupees(cost)}.")
        if sum(owed.values()) != cost:
            raise DraftError(f"The shares add up to {rupees(sum(owed.values()))}, not {rupees(cost)}.")
        if len(people) < 2:
            raise DraftError("A shared bill needs at least two people.")
        if row["kind"] == "payment" and (len(paid) != 1 or len(owed) != 1):
            raise DraftError("A payment is from one person to one other.")
        body["cost"] = f"{cost / 100:.2f}"
        body["users"] = [{"user_id": p, "paid_share": f"{paid.get(p, 0) / 100:.2f}", "owed_share": f"{owed.get(p, 0) / 100:.2f}"}
                         for p in people]
        if "mode" in edits and edits["mode"] in ("equal", "exact", "percent", "shares"):
            v = {**v, "mode": edits["mode"]}
    return {**row, "body": body, "view": v}


def summary(d: dict) -> str:
    """One line for approvals and logs: 'Wifi ₹999 · Flat 402 · paid by Rahul · split Rahul ₹333, …'."""
    paid = ", ".join(f"{u['name']} {rupees(u['paid'])}" for u in d["users"] if u["paid"])
    if d["kind"] == "payment":
        return f"Payment: {(d['effect'] or [''])[0]}" + (f" · {d['group']['name']}" if d["group"] else "")
    split = ", ".join(f"{u['name']} {rupees(u['owed'])}" for u in d["users"] if u["owed"])
    return f"{d['description']} {rupees(d['cost'])}" + (f" · {d['group']['name']}" if d["group"] else "") + \
        f" · paid by {paid} · split {split}"


async def save(store, draft_id: str, *, actor: str, edits: dict | None = None, approved: bool = False) -> dict:
    """Saves the draft in Pakka (once). A contact whose permission is on approval gets status 'waiting' and an
    approval for the owner instead. Raises DraftError."""
    row = _row(store, draft_id)
    if not row:
        raise DraftError(f"There's no bill {draft_id}.")
    if row["status"] == "saved":
        return view_of(row)
    if row["status"] == "waiting" and not approved:
        raise DraftError(f"{row['id']} is waiting for the owner's approval.")
    if row["status"] not in ("draft", "waiting"):
        raise DraftError(f"{row['id']} was {row['status']}; ask Donna for a new one.")
    if edits:
        if row["status"] != "draft":
            raise DraftError("It can't be changed any more.")
        row = _apply_edits(row, edits)
        store.execute("UPDATE expense_drafts SET body=?, view=?, updated_at=? WHERE id=?",
                      (json.dumps(row["body"]), json.dumps(row["view"]), time.time(), row["id"]))
    d = view_of(row)

    if row["contact_id"]:
        contact = contacts.get(store, row["contact_id"])
        caps = contacts.effective_capabilities(store, row["contact_id"], row["channel_id"]) if contact else {}
        level = caps.get(permissions.capability_for("save_expense_draft") or "", "off")
        if not contact or level not in ("on", "approval"):
            raise DraftError("They aren't allowed to add bills any more.")
        if level == "approval" and not approved:
            from . import approvals  # noqa: PLC0415 - approvals imports agent-side modules
            ctx = permissions.TurnContext(audience="contact", channel_id=row["channel_id"], contact=contact,
                                          channel_conversation_id=row["channel_conversation_id"] or "", capabilities=caps)
            a = approvals.create(store, ctx, "tool", tool="save_expense_draft", args={"draft_id": row["id"]},
                                 description=f"{contact['display_name']}'s {'payment' if row['kind'] == 'payment' else 'bill'} "
                                             f"({row['id']}): {summary(d)}")
            store.execute("UPDATE expense_drafts SET status='waiting', approval_id=?, updated_at=? WHERE id=?",
                          (a["id"], time.time(), row["id"]))
            return get(store, row["id"])

    claimed = store.execute("UPDATE expense_drafts SET status='saving', updated_at=? WHERE id=? AND status IN ('draft','waiting')",
                            (time.time(), row["id"])).rowcount
    if not claimed:
        return get(store, row["id"])  # saved by a concurrent tap
    try:
        saved = (await pakka.request("POST", "/create_expense", body=row["body"],
                                     idempotency_key=f"draft-{row['id']}-{int(row['created_at'])}"))["expenses"][0]
    except PakkaError as e:
        store.execute("UPDATE expense_drafts SET status=?, result=?, updated_at=? WHERE id=?",
                      (row["status"], str(e)[:500], time.time(), row["id"]))
        raise DraftError(str(e)) from None
    try:
        after = await position(row["body"].get("group_id"), row["view"]["who"], [u["id"] for u in d["users"]])
    except PakkaError:
        after = []
    now = time.time()
    store.execute("UPDATE expense_drafts SET status='saved', expense_id=?, after=?, result='', saved_at=?, updated_at=? WHERE id=?",
                  (str(saved.get("id")), json.dumps(after), now, now, row["id"]))
    audit.record(store, actor, "expense.saved", row["id"], expense_id=str(saved.get("id")), summary=summary(d))
    return get(store, row["id"])


def cancel(store, draft_id: str, actor: str) -> dict:
    row = _row(store, draft_id)
    if not row:
        raise DraftError(f"There's no bill {draft_id}.")
    if row["status"] == "draft":
        store.execute("UPDATE expense_drafts SET status='cancelled', updated_at=? WHERE id=? AND status='draft'", (time.time(), row["id"]))
        audit.record(store, actor, "expense.cancelled", row["id"])
    return get(store, row["id"])


async def undo(store, draft_id: str, actor: str) -> dict:
    """Deletes a just-saved bill from Pakka (Pakka keeps it restorable)."""
    row = _row(store, draft_id)
    if not row or row["status"] != "saved":
        raise DraftError("There's nothing to undo.")
    if time.time() - (row["saved_at"] or 0) > UNDO_WINDOW:
        raise DraftError("It's too late to undo from here; ask Donna to delete it.")
    try:
        await pakka.request("POST", f"/delete_expense/{row['expense_id']}")
    except PakkaError as e:
        raise DraftError(str(e)) from None
    store.execute("UPDATE expense_drafts SET status='undone', updated_at=? WHERE id=?", (time.time(), row["id"]))
    audit.record(store, actor, "expense.undone", row["id"], expense_id=row["expense_id"])
    return get(store, row["id"])


# ------------------------------------------------------------------ chat text (WhatsApp / Telegram)
def _pretty_day(iso_day: str) -> str:
    try:
        d = datetime.fromisoformat(iso_day)
    except ValueError:
        return iso_day
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')}"


def chat_text(d: dict, *, for_owner: bool) -> str:
    """The draft as a receipt-style message (WhatsApp formatting; Telegram shows it as plain text)."""
    who = d["who"]
    label = lambda u: "You" if u["id"] == who else u["name"]  # noqa: E731
    facts = " · ".join(x for x in [d["group"]["name"] if d["group"] else "", _pretty_day(d["date"]), d["category"]] if x)
    if d["kind"] == "payment":
        head = f"💸 *Payment · {rupees(d['cost'])}*"
        lines = [head, facts, "", (d["effect"] or [""])[0]]
    else:
        payers = [u for u in d["users"] if u["paid"]]
        width = max(len(label(u)) for u in d["users"])
        how = {"equal": "Split equally", "exact": "Exact shares", "percent": "By percent", "shares": "By shares"}.get(d["mode"], "Split")
        shares = "\n".join(f"{label(u).ljust(width)}  {rupees(u['owed'])}" for u in d["users"] if u["owed"])
        paid = ", ".join(f"*{label(u)}* {rupees(u['paid'])}" for u in payers)
        lines = [f"🧾 *{d['description']} · {rupees(d['cost'])}*", facts, "", f"Paid by {paid}", f"{how}:",
                 f"```{shares}```", "", " · ".join(x for x in d["effect"] if not x.startswith("your spending")) + "."]
    if for_owner:
        lines += ["", "Reply *1* save · *2* change · *3* cancel"]
    return "\n".join(lines).replace("\n\n\n", "\n\n").strip()


def saved_text(d: dict) -> str:
    what = "payment" if d["kind"] == "payment" else f"*{d['description']} {rupees(d['cost'])}*"
    where = f" in {d['group']['name']}" if d["group"] else ""
    line = f"✅ Saved {what if d['kind'] == 'bill' else 'the payment of ' + rupees(d['cost'])}{where}"
    if d["contact_id"]:
        line += " (added by Donna for you)"
    rest = [line + "."] + [a + "." for a in d["after"]]
    rest.append("_Undo: reply \"undo\" within 10 min._")
    return "\n".join(rest)


def picture(d: dict) -> str | None:
    """A small balance card (PNG, drawn here: no AI, no cost) for the chat after saving. None if it can't be drawn."""
    try:
        from PIL import Image, ImageDraw, ImageFont
        from . import images
    except ImportError:
        return None
    lines = [x for a in d["after"] for x in a.split(": ", 1)[-1].split(" · ")]
    if not lines:
        return None
    from pathlib import Path
    fonts = Path(__file__).parent / "fonts"
    regular = next(iter(sorted(fonts.glob("NotoSans-Regular*.ttf"))), None)
    bold = next(iter(sorted(fonts.glob("NotoSans-Bold*.ttf"))), regular)
    def font(f, size):
        try:
            return ImageFont.truetype(str(f), size) if f else ImageFont.load_default()
        except OSError:
            return ImageFont.load_default()
    w, h = 720, 190 + 54 * len(lines)
    img = Image.new("RGB", (w, h), (13, 13, 20))
    draw = ImageDraw.Draw(img)
    for i in range(h):  # a soft violet glow in the corner
        shade = max(0, 60 - i // 3)
        draw.line([(w - 260 + i // 2, 0), (w, i)], fill=(13 + shade, 13, 20 + shade * 2))
    small, mid, big = font(regular, 22), font(regular, 30), font(bold, 44)
    title = d["group"]["name"] if d["group"] else "Balances"
    draw.text((40, 34), title.upper(), font=small, fill=(150, 150, 168))
    draw.text((w - 40, 34), _pretty_day(d["date"]), font=small, fill=(150, 150, 168), anchor="ra")
    head = d["after"][0].split(": ", 1)[0] if ": " in d["after"][0] else ""
    draw.text((40, 74), "Settled up" if "settled" in d["after"][0] else (head or "Now"), font=big, fill=(245, 245, 248))
    y = 150
    for line in lines:
        colour = (52, 211, 153) if "owes you" in line else (251, 146, 60) if line.startswith("you owe") else (201, 167, 255)
        draw.rounded_rectangle([(32, y - 8), (w - 32, y + 40)], radius=14, fill=(23, 23, 34))
        draw.text((52, y), line[0].upper() + line[1:], font=mid, fill=colour)
        y += 54
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    try:
        return images.save(buf.getvalue())
    except Exception:  # noqa: BLE001
        return None
