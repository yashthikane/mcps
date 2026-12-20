"""Telegram through the Bot API with long polling: no public URL or webhook is needed, so it
works on a laptop. Create a bot with @BotFather and paste its token in Connections.

Private chats, and groups Donna was added to (channels and other bots are dropped). The polling offset is
saved in the channel config, and updates are deduplicated by message, so a restart neither loses nor repeats
messages.

A group message carries metadata {"group": True, "title", "addressed", "quoted"}: `addressed` is true for an
@mention of the bot, a reply to one of its messages, or a command; the mention is taken out of the text. Being
added to or removed from a group arrives as a message of type group_join / group_leave. Who may add Donna, who she
answers and what she may say there is decided by the ChannelManager (donna/groups.py), never here. To see @mentions
in a group the bot needs group privacy switched off in @BotFather (/setprivacy), or to be a group admin.

Menus are inline buttons under a message (`send_menu`). A tap comes back as a callback query, which becomes a
"choice" message exactly like a WhatsApp poll vote: single-choice menus give the tapped label; with `multi` every
tap ticks or unticks a button (the ticks are kept in the message's own buttons, so nothing is stored here) and the
choice carries all ticked labels. A teammate's chat gets its own command menu (`set_commands`).
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone

import httpx

from .. import vault
from . import tg_format
from .base import BaseChannel, ChannelError, IncomingMessage, OutgoingMessage, SendResult, StatusUpdate

log = logging.getLogger("donna.telegram")
API = "https://api.telegram.org"
POLL_SECONDS = 30
TYPES = {"photo": "image", "voice": "audio", "audio": "audio", "video": "video", "video_note": "video",
         "document": "document", "sticker": "sticker", "location": "location"}
UPDATES = ["message", "callback_query", "my_chat_member"]
GROUPS = ("group", "supergroup")
QUOTED = 600   # characters of the message they replied to that are passed on
PROFILE = 1    # raise it to set the bot's profile and default command menus again
ABOUT = ("Donna, an AI agent for one private team. You need an invite link to use her.",
         "Hi, I'm Donna 👋\n\nI work with one team: tasks, client boards, meetings, reminders and who is free when.\n\n"
         "I only answer people on that team. If that's you, open the invite link your admin sent you and tap Start.")
DEFAULT_COMMANDS = [("start", "Join with your invite link"), ("help", "What Donna can do here")]
GROUP_COMMANDS = [("help", "How to ask Donna in this group"), ("free", "Say when you are free: /free 7 to 9 pm"),
                  ("team", "Who is free tomorrow")]
TICK = "✅ "


class TelegramChannel(BaseChannel):
    type = "telegram"
    label = "Telegram"
    max_text = 3500     # of Markdown; Telegram's limit is 4096 after formatting
    buttons = True
    style = tg_format.STYLE

    def __init__(self, *args, transport: httpx.AsyncBaseTransport | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._transport = transport
        self._task: asyncio.Task | None = None

    async def _call(self, method: str, http_timeout: float = 20, **params):
        token = vault.get(vault.TELEGRAM_TOKEN)
        if not token:
            raise ChannelError("Add your Telegram bot token in Connections first.", 400)
        try:
            async with httpx.AsyncClient(timeout=http_timeout, transport=self._transport) as c:
                r = await c.post(f"{API}/bot{token}/{method}", json=params)
            body = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ChannelError("Can't reach Telegram. Check your internet connection.", 503, retryable=True) from e
        if not body.get("ok"):
            code = body.get("error_code", r.status_code)
            if code == 401 or code == 404:
                raise ChannelError("Telegram rejected the bot token. Copy it again from @BotFather.", 400)
            # 409: another getUpdates is still open (e.g. right after a restart); it clears by itself.
            raise ChannelError(f"Telegram: {body.get('description', 'error')}", 502 if code >= 500 else 400,
                               retryable=code in (409, 429) or code >= 500)
        return body.get("result")

    # ------------------------------------------------------------------ lifecycle
    async def connect(self) -> StatusUpdate:
        me = await self._call("getMe")
        await self._call("deleteWebhook")  # getUpdates doesn't work while a webhook is set
        self.save_config(username=me.get("username", ""), bot_id=me.get("id"))
        return StatusUpdate(status="connected", account=f"@{me.get('username', '')}")

    async def disconnect(self) -> None:
        await self.stop()

    async def health_check(self) -> StatusUpdate:
        me = await self._call("getMe")
        return StatusUpdate(status="connected", account=f"@{me.get('username', '')}")

    async def start(self) -> None:
        if not self._task or self._task.done():
            self._task = asyncio.create_task(self._poll(), name=f"telegram-poll-{self.id}")
        if self.config.get("profile") != PROFILE:
            self._profile_task = asyncio.create_task(self._set_profile(), name=f"telegram-profile-{self.id}")

    async def _set_profile(self) -> None:
        """What people see before they write, and the command menus everyone starts with (a linked chat gets its own:
        set_commands). Nothing here names the owner or the team: anyone can open a bot's profile."""
        try:
            await self._call("setMyShortDescription", short_description=ABOUT[0])
            await self._call("setMyDescription", description=ABOUT[1])
            await self._call("setMyCommands", scope={"type": "default"},
                             commands=[{"command": c, "description": d} for c, d in DEFAULT_COMMANDS])
            await self._call("setMyCommands", scope={"type": "all_group_chats"},
                             commands=[{"command": c, "description": d} for c, d in GROUP_COMMANDS])
            self.save_config(profile=PROFILE)
        except ChannelError as e:   # a convenience: tried again at the next start
            log.info("Couldn't set the Telegram bot's profile: %s", e)

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None

    async def _poll(self) -> None:
        backoff = 1
        while True:
            try:
                updates = await self._get_updates()
                backoff = 1
                events = [m for m in [await self._event(u) for u in updates] if m]
                if events:
                    await self.on_events(events)
                if updates:
                    self.save_config(offset=updates[-1]["update_id"] + 1)
                else:
                    await asyncio.sleep(1)  # an empty answer came back early: don't spin
            except asyncio.CancelledError:
                raise
            except ChannelError as e:
                if not e.retryable:
                    await self.on_events([StatusUpdate(status="error", detail=str(e))])
                    return
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
            except Exception as e:  # noqa: BLE001 - keep polling through surprises
                log.warning("Telegram polling error: %s", e)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def _get_updates(self) -> list[dict]:
        return await self._call("getUpdates", http_timeout=POLL_SECONDS + 15, offset=int(self.config.get("offset", 0)),
                                timeout=POLL_SECONDS, allowed_updates=UPDATES) or []

    # ------------------------------------------------------------------ messages
    def normalize(self, update: dict) -> IncomingMessage | None:
        if update.get("my_chat_member"):
            return self._membership(update["my_chat_member"])
        m = update.get("message") or {}
        chat, sender = m.get("chat") or {}, m.get("from") or {}
        if sender.get("is_bot") or "message_id" not in m:
            return None
        if chat.get("type") in GROUPS:
            return self._group_message(m)
        if chat.get("type") != "private":
            return None
        mtype = "text" if "text" in m else next((TYPES[k] for k in TYPES if k in m), "other")
        name = " ".join(p for p in (sender.get("first_name"), sender.get("last_name")) if p) or sender.get("username")
        return IncomingMessage(
            event_id=f"msg:{chat['id']}:{m['message_id']}", channel_id=self.id, channel_type=self.type,
            sender_id=str(chat["id"]), sender_name=name, chat_id=str(chat["id"]), message_id=str(m["message_id"]),
            message_type=mtype, text=m.get("text") or m.get("caption"),
            timestamp=datetime.fromtimestamp(int(m.get("date", 0)) or datetime.now().timestamp(), timezone.utc),
            attachments=[] if mtype == "text" else [{"type": mtype}],
            metadata={"username": sender.get("username", "")})

    async def _event(self, update: dict) -> IncomingMessage | None:
        return await self._tapped(update["callback_query"]) if update.get("callback_query") else self.normalize(update)

    def _membership(self, m: dict) -> IncomingMessage | None:
        """Donna was added to a group, or taken out of it."""
        chat, sender, now = m.get("chat") or {}, m.get("from") or {}, (m.get("new_chat_member") or {}).get("status", "")
        if chat.get("type") not in GROUPS or not now:
            return None
        name = " ".join(p for p in (sender.get("first_name"), sender.get("last_name")) if p) or sender.get("username")
        return IncomingMessage(
            event_id=f"member:{chat['id']}:{m.get('date', 0)}:{now}", channel_id=self.id, channel_type=self.type, sender_id=str(sender.get("id", "")),
            sender_name=name, chat_id=str(chat["id"]), message_id=f"member:{m.get('date', 0)}",
            message_type="group_join" if now in ("member", "administrator") else "group_leave",
            metadata={"group": True, "title": chat.get("title", ""), "addressed": False, "quoted": ""})

    def _group_message(self, m: dict) -> IncomingMessage | None:
        chat, sender, text = m["chat"], m.get("from") or {}, m.get("text") or m.get("caption") or ""
        me, my_id = (self.config.get("username") or "").lower(), self.config.get("bot_id")
        reply = m.get("reply_to_message") or {}
        mention = re.compile(rf"@{re.escape(me)}\b", re.I) if me else None
        command = re.match(r"^/[a-z_]{1,20}(@(\w+))?(\s|$)", text, re.I)
        addressed = bool((mention and mention.search(text)) or (reply.get("from") or {}).get("id") == my_id and my_id
                         or (command and (not command.group(2) or command.group(2).lower() == me)))
        if mention:
            text = re.sub(r"\s{2,}", " ", mention.sub(" ", text)).strip(" ,:")
        quoted = "" if (reply.get("from") or {}).get("id") == my_id else (reply.get("text") or reply.get("caption") or "")[:QUOTED]
        name = " ".join(p for p in (sender.get("first_name"), sender.get("last_name")) if p) or sender.get("username")
        return IncomingMessage(
            event_id=f"msg:{chat['id']}:{m['message_id']}", channel_id=self.id, channel_type=self.type, sender_id=str(sender.get("id", "")),
            sender_name=name, chat_id=str(chat["id"]), message_id=str(m["message_id"]), message_type="text" if "text" in m else "other", text=text,
            timestamp=datetime.fromtimestamp(int(m.get("date", 0)) or datetime.now().timestamp(), timezone.utc),
            metadata={"group": True, "title": chat.get("title", ""), "addressed": addressed, "quoted": quoted,
                      "quoted_from": (reply.get("from") or {}).get("first_name", "") if quoted else ""})

    async def _tapped(self, q: dict) -> IncomingMessage | None:
        """A tap on one of Donna's buttons → a "choice" message. The tap is always answered, so the button stops spinning."""
        m, sender, data = q.get("message") or {}, q.get("from") or {}, str(q.get("data") or "")
        chat = m.get("chat") or {}
        rows = [cell for row in (m.get("reply_markup") or {}).get("inline_keyboard") or [] for cell in row]
        try:
            await self._call("answerCallbackQuery", callback_query_id=q.get("id"))
        except ChannelError:
            pass
        kind, _, index = data.partition(":")
        if sender.get("is_bot") or kind not in ("s", "m", "r") or not index.isdigit() or int(index) >= len(rows):
            return None
        i = int(index)
        if kind == "r":
            return await self._reply_tapped(q, m, chat, sender, rows[i].get("text", ""))
        if chat.get("type") != "private":
            return None
        labels = [r.get("text", "") for r in rows]
        ticked = [t.startswith(TICK) for t in labels]
        plain = [t[len(TICK):] if on else t for t, on in zip(labels, ticked)]
        ticked = [on != (n == i) for n, on in enumerate(ticked)] if kind == "m" else [n == i for n in range(len(rows))]
        try:   # show what is chosen now
            await self._call("editMessageReplyMarkup", chat_id=chat["id"], message_id=m.get("message_id"),
                             reply_markup=self._buttons(plain, kind, ticked))
        except ChannelError:
            pass
        selected = [t for t, on in zip(plain, ticked) if on]
        if not selected:   # everything unticked again: nothing to pass on
            return None
        name = " ".join(p for p in (sender.get("first_name"), sender.get("last_name")) if p) or sender.get("username")
        return IncomingMessage(
            event_id=f"tap:{q.get('id')}", channel_id=self.id, channel_type=self.type, sender_id=str(chat["id"]), sender_name=name,
            chat_id=str(chat["id"]), message_id=f"tap:{q.get('id')}", message_type="choice", text=plain[i] if kind == "s" else selected[0],
            timestamp=datetime.now(timezone.utc), metadata={"selected": selected, "menu_message": m.get("message_id")})

    async def _reply_tapped(self, q: dict, m: dict, chat: dict, sender: dict, label: str) -> IncomingMessage | None:
        """A tap on a choice under one of Donna's answers: it counts as the person writing those words. In their own
        chat the buttons go and what was picked stays under the message; in a group they stay, since whoever taps is
        answered by their own role (and someone Donna doesn't answer must not be able to clear them)."""
        if chat.get("type") not in ("private", *GROUPS) or not label:
            return None
        if chat.get("type") == "private":
            try:
                await self._call("editMessageReplyMarkup", chat_id=chat["id"], message_id=m.get("message_id"),
                                 reply_markup={"inline_keyboard": [[{"text": TICK + label, "callback_data": "x"}]]})
            except ChannelError:
                pass
        said = re.sub(r"^[^\w/]+", "", label).strip() or label   # "✅ Approve K7Q2" → "Approve K7Q2"
        name = " ".join(p for p in (sender.get("first_name"), sender.get("last_name")) if p) or sender.get("username")
        group = chat.get("type") in GROUPS
        return IncomingMessage(
            event_id=f"tap:{q.get('id')}", channel_id=self.id, channel_type=self.type, sender_id=str(sender.get("id", chat["id"])),
            sender_name=name, chat_id=str(chat["id"]), message_id=f"tap:{q.get('id')}", message_type="text", text=said,
            timestamp=datetime.now(timezone.utc),
            metadata={"tapped": True, **({"group": True, "title": chat.get("title", ""), "addressed": True, "quoted": "",
                                          "quoted_from": ""} if group else {})})

    @staticmethod
    def _buttons(labels: list[str], kind: str, ticked: list[bool] | None = None) -> dict:
        ticked = ticked or [False] * len(labels)
        return {"inline_keyboard": [[{"text": (TICK if on else "") + label, "callback_data": f"{kind}:{n}"}]
                                    for n, (label, on) in enumerate(zip(labels, ticked))]}

    async def send_menu(self, recipient_id: str, question: str, options: list[str], fallback: str,
                        idempotency_key: str = "", multi: bool = False) -> SendResult:
        """The question with one button per option under it. Falls back to the numbered text when Telegram refuses."""
        try:
            r = await self._call("sendMessage", chat_id=recipient_id, text=tg_format.to_html(question), parse_mode="HTML",
                                 reply_markup=self._buttons(options, "m" if multi else "s"))
        except ChannelError:
            return await super().send_menu(recipient_id, question, options, fallback, idempotency_key, multi)
        return SendResult(ok=True, external_id=f"{recipient_id}:{r.get('message_id', '')}")

    async def leave_chat(self, chat_id: str) -> None:
        """Leave a group (someone who may not add Donna added her)."""
        await self._call("leaveChat", chat_id=chat_id)

    async def set_commands(self, recipient_id: str, commands: list[tuple[str, str]]) -> None:
        await self._call("setMyCommands", commands=[{"command": c, "description": d[:256]} for c, d in commands],
                         scope={"type": "chat", "chat_id": int(recipient_id) if str(recipient_id).lstrip("-").isdigit() else recipient_id})

    def format_text(self, markdown: str) -> str:
        return (markdown or "").strip()   # kept as Markdown: send() turns each piece into Telegram's HTML

    def plain(self, text: str) -> str:
        return tg_format.to_plain(text)

    async def typing(self, chat_id: str) -> None:
        await self._call("sendChatAction", chat_id=chat_id, action="typing")

    async def react(self, chat_id: str, message_id: str, emoji: str) -> None:
        if str(message_id).isdigit():
            await self._call("setMessageReaction", chat_id=chat_id, message_id=int(message_id),
                             reaction=[{"type": "emoji", "emoji": emoji}])

    async def send_poll(self, chat_id: str, question: str, options: list[str], multi: bool = False) -> SendResult:
        """A native Telegram poll: everyone in the chat votes and sees the result; names are shown."""
        try:
            r = await self._call("sendPoll", chat_id=chat_id, question=question[:300], is_anonymous=False,
                                 options=[{"text": o[:100]} for o in options[:10]], allows_multiple_answers=bool(multi))
        except ChannelError as e:
            return SendResult(ok=False, error=str(e), retryable=e.retryable)
        return SendResult(ok=True, external_id=f"{chat_id}:{r.get('message_id', '')}")

    async def send(self, message: OutgoingMessage) -> SendResult:
        """Donna's Markdown is sent as Telegram HTML (bold, bullets, quotes, code), with her choices as buttons under
        it. When Telegram can't read the formatting, the same words go out plain rather than not at all."""
        extra: dict = {"link_preview_options": {"is_disabled": True}}
        if str(message.reply_to_message_id or "").isdigit():
            extra["reply_parameters"] = {"message_id": int(message.reply_to_message_id), "allow_sending_without_reply": True}
        if options := [str(o) for o in message.metadata.get("options") or [] if str(o).strip()]:
            extra["reply_markup"] = tg_format.keyboard(options)
        try:
            try:
                r = await self._call("sendMessage", chat_id=message.recipient_id, text=tg_format.to_html(message.text),
                                     parse_mode="HTML", **extra)
            except ChannelError as e:
                if e.retryable or "parse" not in str(e).lower():
                    raise
                r = await self._call("sendMessage", chat_id=message.recipient_id, text=tg_format.to_plain(message.text), **extra)
        except ChannelError as e:
            return SendResult(ok=False, error=str(e), retryable=e.retryable)
        return SendResult(ok=True, external_id=f"{message.recipient_id}:{r.get('message_id', '')}")

    async def send_image(self, recipient_id: str, data: bytes, mimetype: str, filename: str, caption: str = "",
                         idempotency_key: str = "") -> SendResult:
        """sendPhoto as a multipart upload (Telegram has no idempotency key; the manager never retries an
        uncertain send)."""
        return await self._upload("sendPhoto", "photo", recipient_id, data, mimetype, filename, caption)

    async def send_document(self, recipient_id: str, data: bytes, mimetype: str, filename: str, caption: str = "",
                            idempotency_key: str = "") -> SendResult:
        return await self._upload("sendDocument", "document", recipient_id, data, mimetype, filename, caption)

    async def _upload(self, method: str, field: str, recipient_id: str, data: bytes, mimetype: str, filename: str,
                      caption: str) -> SendResult:
        token = vault.get(vault.TELEGRAM_TOKEN)
        if not token:
            return SendResult(ok=False, error="Add your Telegram bot token in Connections first.")
        fields = {"chat_id": recipient_id, **({"caption": caption[:1024]} if caption else {})}
        try:
            async with httpx.AsyncClient(timeout=60, transport=self._transport) as c:
                r = await c.post(f"{API}/bot{token}/{method}", data=fields, files={field: (filename, data, mimetype)})
            body = r.json()
        except httpx.TimeoutException as e:  # the upload may have arrived
            return SendResult(ok=False, error=f"Telegram didn't answer ({type(e).__name__}).", uncertain=True)
        except (httpx.HTTPError, ValueError):
            return SendResult(ok=False, error="Can't reach Telegram. Check your internet connection.", retryable=True)
        if not body.get("ok"):
            return SendResult(ok=False, error=f"Telegram: {body.get('description', 'error')}")
        return SendResult(ok=True, external_id=f"{recipient_id}:{(body.get('result') or {}).get('message_id', '')}")

    def identity_for(self, value: str) -> tuple[str, str]:
        value = value.strip()
        if not re.fullmatch(r"-?\d{4,}", value):
            raise ChannelError("Telegram contacts are added by numeric user ID. Easiest: ask them to message your bot, "
                               "then enable them under Contacts → Discovered.")
        return value, ""
