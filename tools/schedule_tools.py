# tools/schedule_tools.py — Scheduled tasks and reminders (PostgreSQL + the BullMQ scheduler)
#
# The tools call the app's TaskService (donna.tasks.service), which the FastAPI lifespan sets up,
# so creating a task from chat and from the Tasks page go through the same code.

from donna import boards, contacts, tasks
from mcp_instance import mcp

NOT_READY = ("Error: scheduling isn't available. Donna's scheduler needs PostgreSQL and Redis: "
             "run scripts\\setup-scheduler.ps1 once, then start Donna with scripts\\start.ps1.")


async def _call(coro_fn):
    svc = tasks.service
    if svc is None:
        return NOT_READY
    try:
        return await coro_fn(svc)
    except (tasks.TaskError, ValueError) as e:
        return f"Error: {e}"
    except LookupError:
        return "Error: no scheduled task with that ID. Use list_scheduled_tasks to find it."
    except Exception as e:  # noqa: BLE001 - scheduler/PostgreSQL down
        return f"Error: scheduling isn't available right now ({str(e)[:200] or type(e).__name__})."


ME = {"me", "my whatsapp", "whatsapp", "telegram", "my telegram", "phone", "my phone", "my chat", "owner", "myself"}
WEB = {"", "web", "donna", "app", "notification", "notifications", "computer", "laptop"}


def _deliver(svc, deliver_to: str) -> dict:
    """deliver_to → the task's notification_channels / deliver_contact_id. Raises TaskError."""
    want = " ".join((deliver_to or "").lower().split())
    if want in WEB:
        return {}
    if want in ME:
        return {"notification_channels": ["owner_chat", "in_app"]}
    found = [c for c in contacts.list_all(svc.store, q=deliver_to.strip(), discovered=False)]
    exact = [c for c in found if c["display_name"].lower() == want] or found
    if len(exact) != 1:
        names = ", ".join(c["display_name"] for c in found[:5])
        raise tasks.TaskError(f"Couldn't tell which contact '{deliver_to}' is" + (f" (matches: {names})." if names else
                              ": no contact has that name.") + " Use the exact name from Contacts.")
    if exact[0]["is_owner"]:
        return {"notification_channels": ["owner_chat", "in_app"]}
    return {"deliver_contact_id": exact[0]["id"]}


@mcp.tool()
async def schedule_task(title: str, when: str, kind: str = "reminder", prompt: str = "",
                        recurrence: str = "once", rule: str = "", permission_mode: str = "manual", deliver_to: str = "",
                        message: str = "", board: str = "") -> str:
    """
    Schedule a reminder or an AI task.
    - title: short name, e.g. "Call Mom". For a reminder it is the notification text.
    - when: first run, LOCAL time without an offset (2026-10-01T18:00) or relative ("in 30 minutes"). For cron it
      is the earliest start (the current time for "from now on").
    - kind: "reminder" (a notification, no AI) or "ai_task" (Donna runs `prompt` at that time).
    - prompt (ai_task): every step, as an instruction to yourself, e.g. "Read the Notion page 'Content plan', make a
      PDF of it with create_document and reply with it."
    - recurrence: "once", "interval" (rule 30m, 2h, 1d) or "cron" (rule = 5 fields, local time: "0 9 * * *" daily
      09:00, "0 9 * * 1" Mondays, "30 18 * * 1-5" weekdays 18:30).
    - permission_mode (ai_task): "manual" (default: sending, changing or deleting is skipped and flagged), "auto"
      (allowed without asking: when the user says not to ask; they approve it once now) or "plan".
    - deliver_to: "web" (default: Donna's notifications), "me" (also the user's WhatsApp/Telegram) or ONE contact's
      name (several people = one task each). To message a person: kind="ai_task", deliver_to=their name, prompt =
      what to ask or tell them; the task's reply IS the message, so never put send_message in the prompt. For
      fixed words: kind="reminder" with message = the exact text they receive.
    - board: a client board's name when the task is about that client. It shows on that board, and an ai_task is
      given the board's status when it runs.
    Returns the task with its ID and next run.
    """
    # The model reads all of this: keep it under hub.BUILTIN_DESCRIPTION characters.
    async def go(svc):
        target = _deliver(svc, deliver_to)
        if board.strip():
            target["board_id"] = boards.find(svc.store, board)["id"]
        if kind != "ai_task" and target.get("deliver_contact_id") and not message.strip():
            raise tasks.TaskError("A reminder sent to a contact needs `message`: the exact words they should receive. "
                                  "(Or use kind=\"ai_task\" with a prompt, and Donna writes the message each time.)")
        task = await svc.create({"title": title, "type": kind, "prompt": prompt,
                                 "message": "" if kind == "ai_task" else (message.strip() or title),
                                 "run_at": when, "recurrence_type": recurrence, "recurrence_rule": rule or None,
                                 "permission_mode": permission_mode, **target})
        note = f"\nNote: {task['warning']}" if task.get("warning") else ""
        if task.get("board_id"):
            task["board_name"] = (boards.get(svc.store, task["board_id"]) or {}).get("name", "")
        return "Scheduled:\n" + tasks.describe(task) + note
    return await _call(go)


@mcp.tool()
async def list_scheduled_tasks(status: str = "", board: str = "") -> str:
    """
    List scheduled tasks and reminders with their IDs, schedule and next run (local time).
    status: optional filter: scheduled, paused, completed, cancelled or failed. Empty = all.
    board: optional client board name: only that client's tasks.
    """
    async def go(svc):
        only = boards.find(svc.store, board) if board.strip() else None
        items = await svc.list(status or None, only["id"] if only else None)
        names = {b["id"]: b["name"] for b in boards.list_all(svc.store)}
        items = [{**t, "board_name": names.get(t.get("board_id") or "", "")} for t in items]
        if not items:
            return f"No scheduled tasks for {only['name']}." if only else "No scheduled tasks."
        return "\n".join(tasks.describe(t) for t in items[:30])
    return await _call(go)


@mcp.tool()
async def cancel_scheduled_task(task_id: str) -> str:
    """Cancel a scheduled task or reminder so it never runs again. task_id comes from list_scheduled_tasks."""
    async def go(svc):
        task = await svc.cancel(task_id)
        return f"Cancelled: {task['title']}"
    return await _call(go)


@mcp.tool()
async def snooze_scheduled_task(task_id: str, minutes: int = 15) -> str:
    """
    Postpone a task's upcoming run by `minutes` (from its scheduled time, or from now if it already ran).
    For a recurring task only the next occurrence moves. task_id comes from list_scheduled_tasks.
    """
    async def go(svc):
        task = await svc.snooze(task_id, minutes)
        return "Snoozed:\n" + tasks.describe(task)
    return await _call(go)
