# tools/pakka_tools.py — shared expenses in Pakka (the client lives in donna/pakka.py)
#
# Adding bills and payments is not here: add_shared_expense / settle_up only make drafts the person confirms
# (donna/runtime_tools.py → donna/expense_drafts.py). The read tools take `as_person`: on a contact's turn Donna sets it to that contact, whatever the model
# wrote, and the call is limited to the groups they are in. "me" means whoever Donna is serving.

from donna import pakka
from donna.pakka import ME, Book, PakkaError, rupees
from mcp_instance import mcp


async def _run(coro) -> str:
    try:
        return await coro
    except PakkaError as e:
        return f"Error: {e}"
    except Exception as e:  # noqa: BLE001
        return f"Error: Pakka failed ({type(e).__name__}: {str(e)[:200]})."


def _net(entry: dict) -> int:
    """A Splitwise balance list → paise (positive = they're owed)."""
    return sum(pakka._amount(b.get("amount")) for b in entry.get("balance") or [] if b.get("currency_code", "INR") == "INR")


@mcp.tool()
async def expense_balances(as_person: str = "") -> str:
    """
    Who owes whom in Pakka (shared bills and settle-ups): the total with each person, then each group with its
    members and the payments that would settle it. Use before adding a payment, or when asked "how much does
    Rahul owe me?". as_person: leave empty.
    """
    async def go():
        book = await Book.load()
        who = await pakka.serving(book, as_person)
        lines: list[str] = []
        if who == ME:
            owed = sum(max(0, _net(f)) for f in book.friends)
            owe = sum(max(0, -_net(f)) for f in book.friends)
            lines.append(f"You'll get back {rupees(owed)} · you owe {rupees(owe)}.")
            for f in book.friends:
                n = _net(f)
                if n:
                    lines.append(f"- {pakka._full(f)} owes you {rupees(n)}" if n > 0 else f"- you owe {pakka._full(f)} {rupees(-n)}")
            groups = book.groups
        else:
            mine = next((f for f in book.friends if str(f["id"]) == who), None)
            n = -_net(mine) if mine else 0  # the friend list is from the owner's side
            owner = book.name(ME)
            lines.append(f"{book.name(who)} and {owner}: " + (
                "settled." if not n else f"{owner} owes {book.name(who)} {rupees(n)}." if n > 0
                else f"{book.name(who)} owes {owner} {rupees(-n)}."))
            groups = book.groups_of(who)
        for g in groups:
            lines.append(f"\nGroup {g['name']} (id {g['id']}):")
            for m in g.get("members", []):
                n = _net(m)
                lines.append(f"- {pakka._full(m)}: " + ("settled" if not n else f"gets back {rupees(n)}" if n > 0
                                                        else f"owes {rupees(-n)}"))
            debts = g.get("simplified_debts") if g.get("simplify_by_default") else g.get("original_debts")
            if debts:
                lines.append("To settle: " + "; ".join(pakka.debt_line(book, d) for d in debts))
        if len(lines) == 1 and not groups:
            lines.append("No groups yet." if who == ME else "")
        return "\n".join(line for line in lines if line is not None).strip()
    return await _run(go())


@mcp.tool()
async def list_shared_expenses(group: str = "", person: str = "", days: int = 30, limit: int = 15,
                               as_person: str = "") -> str:
    """
    Recent shared bills and payments in Pakka, newest first. Each line: date · description cost · paid by · split
    · group (id …). group: a group name. person: only bills with this person. days: how far back (default 30).
    The id is what update_shared_expense and delete_shared_expense take. as_person: leave empty.
    """
    async def go():
        book = await Book.load()
        who = await pakka.serving(book, as_person)
        params: dict = {"limit": max(1, min(int(limit or 15), 50))}
        g = book.group(group)
        if g:
            if who != ME and who not in book.members(g):
                raise PakkaError("They aren't in that group.")
            params["group_id"] = g["id"]
        if person.strip():
            params["friend_id"] = book.person(person, who)
        if who != ME:
            params["friend_id"] = who  # only bills they are part of
        if days and int(days) > 0:
            params["dated_after"] = pakka.iso_date(str(pakka.Date.today() - pakka.timedelta(days=int(days))))
        found = (await pakka.request("GET", "/get_expenses", params=params)).get("expenses", [])
        if who != ME:
            allowed = {str(x["id"]) for x in book.groups_of(who)}
            found = [e for e in found if str(e.get("group_id")) in allowed]
        return "\n".join(pakka.expense_line(book, e) for e in found) or "No shared bills in that period."
    return await _run(go())


@mcp.tool()
async def update_shared_expense(expense_id: str, description: str = "", amount: str = "", paid_by: str = "",
                                split_between: str = "", exact_shares: str = "", date: str = "") -> str:
    """
    Change a shared bill in Pakka (get the id from list_shared_expenses). Only the fields you give change.
    Changing amount needs the split again (split_between or exact_shares, and paid_by if it wasn't you alone).
    """
    async def go():
        nonlocal split_between, paid_by
        book = await Book.load()
        current = (await pakka.request("GET", f"/get_expense/{expense_id.strip()}"))["expense"]
        body: dict = {}
        if description.strip():
            body["description"] = description.strip()[:120]
        when = pakka.iso_date(date)
        if when:
            body["date"] = when
        if amount.strip() or split_between.strip() or exact_shares.strip() or paid_by.strip():
            total = pakka.paise(amount) if amount.strip() else pakka._amount(current["cost"])
            g = next((x for x in book.groups if str(x["id"]) == str(current.get("group_id"))), None)
            if not (split_between.strip() or exact_shares.strip()):
                split_between = ", ".join(book.name(u["user_id"]) if u["user_id"] != ME else "me"
                                          for u in current["users"] if pakka._amount(u["owed_share"]))
            if not paid_by.strip():
                payers = [u for u in current["users"] if pakka._amount(u["paid_share"])]
                if len(payers) != 1:
                    raise PakkaError("This bill had several payers: give paid_by as name=amount.")
                paid_by = "me" if payers[0]["user_id"] == ME else book.name(payers[0]["user_id"])
            body["cost"] = f"{total / 100:.2f}"
            body["users"] = pakka.shares(book, total, who=ME, group=g, paid_by=paid_by,
                                         split_between=split_between, exact_shares=exact_shares)
        if not body:
            return "Error: nothing to change. Give a new description, amount, split, payer or date."
        saved = (await pakka.request("POST", f"/update_expense/{current['id']}", body=body))["expenses"][0]
        return "Updated in Pakka: " + pakka.expense_line(book, saved)[2:]
    return await _run(go())


@mcp.tool()
async def delete_shared_expense(expense_id: str) -> str:
    """Delete a shared bill or payment from Pakka (get the id from list_shared_expenses). It can be restored in the app."""
    async def go():
        current = (await pakka.request("GET", f"/get_expense/{expense_id.strip()}"))["expense"]
        await pakka.request("POST", f"/delete_expense/{current['id']}")
        return f"Deleted from Pakka: {current['description']} {rupees(pakka._amount(current['cost']))}."
    return await _run(go())


@mcp.tool()
async def add_expense_person(name: str, phone: str = "") -> str:
    """Add someone to Pakka so bills can be split with them (Splitwise "add friend"). name: their name as you call them.
    To put them in a group, use the Pakka app (Groups & splits)."""
    async def go():
        book = await Book.load()
        clean = " ".join(name.split())[:60]
        if not clean:
            raise PakkaError("Give their name.")
        if any(n.lower() == clean.lower() for n in book.names.values()):
            return f"{clean} is already in Pakka."
        first, _, last = clean.partition(" ")
        body = {"user_first_name": first, "user_last_name": last}
        if phone.strip():
            body["user_phone"] = phone.strip()
        await pakka.request("POST", "/create_friend", body=body)
        return f"Added {clean} to Pakka."
    return await _run(go())
