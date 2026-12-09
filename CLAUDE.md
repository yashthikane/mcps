# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

"Donna": a local AI assistant with a web UI. A FastAPI backend (`donna/`) runs a Groq tool-calling loop against MCP tools: the built-in FastMCP server in `tools/` plus user-added MCP servers. The React UI (`web/`) streams replies over Server-Sent Events. The terminal client `client.py` still works against the same tools.

Scheduled tasks (reminders, AI tasks) use a separate Node + TypeScript service in `scheduler/` (BullMQ on Redis). Their state lives in PostgreSQL. Design: `docs/donna_architecture_conversion_bullmq.md`, and `docs/ARCHITECTURE.md` §4.

**Hard constraints** (`docs/ROADMAP.md`):
- free and self-hosted only: every service is bound to 127.0.0.1, no paid or managed cloud services, no CI/CD. It runs on the owner's Windows laptop or on the owner's own Oracle Always Free Ubuntu VM (ARM, `scripts/linux/setup.sh`, systemd). The VM is reached only privately over Tailscale (`tailscale serve` → 127.0.0.1:8765, allowed via `DONNA_ALLOWED_HOSTS`); never expose a port publicly, because the UI has no login;
- Groq free tier only: 8K tokens/min, 30 req/min, 1K req/day per model;
- Windows laptop with 8 GB RAM (the VM has 12 GB, but keep the same budget). There are four processes (FastAPI, the scheduler, Redis in WSL Ubuntu, and PostgreSQL 18 as a Windows service), plus OpenWA (Node + Chromium, ~300–500 MB) when WhatsApp is set up. Keep each one small: worker concurrency 1, small DB pools, no Docker.

Quality checks run locally via `scripts/check.ps1`. Server deployment: README "Self-hosting on a Linux server".

## Commands

```powershell
scripts\setup-scheduler.ps1          # once: Redis in WSL, PostgreSQL db/role (URL → vault), scheduler npm build, migrations
scripts\start.ps1                    # venv + UI build on first run, scheduler (hidden, logs data\scheduler.log), then python -m donna → http://127.0.0.1:8765
scripts\dev.ps1                      # uvicorn --reload on :8765 + Vite dev server on :5173 (proxies /api) + scheduler (tsx watch)
scripts\scheduler.ps1                # start Redis if needed + the scheduler on :8766 (secrets from the vault, process-scoped)
scripts\setup-whatsapp.ps1           # optional: python -m donna openwa-setup (clone + build OpenWA into external\openwa, key → vault)
scripts\openwa.ps1                   # optional: python -m donna openwa-start (OpenWA on 127.0.0.1:2785, log data\openwa.log)
scripts\check.ps1                    # pytest + tsc + vite build + scheduler build/tests
scripts/linux/setup.sh               # on the Ubuntu VM: install/update everything, systemd services, tailscale serve
venv\Scripts\python -m donna migrate # apply migrations/postgres/*.sql (also runs at FastAPI startup)
cd scheduler; npm test               # scheduler unit tests (node:test via tsx)
venv\Scripts\python -m pytest -q     # backend tests (tests/test_*.py)
venv\Scripts\python -m pytest tests/test_agent_api.py::test_confirmation_gate -q   # one test
cd web; npx tsc -b; npx vite build   # typecheck / build the UI (Vite 8 = Rolldown: no object-form manualChunks)
python client.py                     # terminal chat (spawns server.py with sys.executable)
```

UI end-to-end test: see README "Testing the UI end to end". It needs these env vars on the server:
- `DONNA_FAKE_LLM=1` (scripted model in `llm._fake_turn`);
- `DONNA_DATA_DIR` (a throwaway data folder);
- `DONNA_KEYRING_SERVICE=donna-e2e`, so the real Credential Manager entries are never touched.

Clean up with `tests/e2e_reset.py`.

Keep `requirements.txt` UTF-8. PowerShell's `pip freeze >` writes UTF-16.

## Architecture

- `donna/app.py`: all HTTP routes under `/api/v1`. It also serves `web/dist`.
  - The Origin middleware only allows localhost pages.
  - Chat is `POST /conversations/{id}/messages`, which returns an SSE stream. Approvals and Stop are `POST /runs/{id}/confirm|cancel`.
  - The lifespan imports `server.py` (registering the tools) and starts `MCPHub`.
- `donna/agent.py`: `run_chat` is an async generator yielding UI events (`run.start`, `delta`, `status`, `tool.start`, `confirm.request`, `tool.end`, `done`, `error`).
  - It streams a model turn, then runs each tool call through `_run_tool`. Tools in `hub.CONFIRM`, or external tools matching `WRITE_WORDS`, wait on an `asyncio.Future` resolved by `/confirm`.
  - **Permission modes** (`agent.MODES`; `Run(mode=…)`): `plan` hides every tool with `Tool.writes` and adds a plan-only prompt, `manual` is the approval gate above, and `auto` runs gated tools without asking (`approved: "auto"`).
    - Chat sends `mode` with each message. The composer switch cycles with Shift+Tab and is saved as the `permission_mode` setting.
    - A scheduled AI task uses `payload.permission_mode`; `manual` refuses gated tools because nobody can approve them.
    - `agent.needs_approval` also gates `schedule_task(permission_mode="auto")`, so granting an unattended task Auto permissions is itself approved once.
  - It saves the assistant message with `tool_events`. Earlier tool results are summarized into history, so follow-ups can reuse IDs.
  - `select_tools` sends only keyword-matched tool groups (with a fallback to all tools) to stay under 8K tokens/min.
- `donna/hub.py`: `MCPHub` keeps one in-memory fastmcp `Client` to `mcp_instance.mcp`, plus one per enabled external server.
  - External tools are exposed as `<slug>__<tool>`.
  - `BUILTIN` maps connection IDs to tool names. Add new built-in tools there, to `CONFIRM` if they send, change or delete, and to `WRITES` if they change anything (plan mode hides them).
  - On Windows, `resolve_command` maps `npx` → `npx.cmd` (the bare name fails with WinError 193).
  - stdio servers only get a minimal environment plus their configured env vars (the values live in the vault).
- `donna/llm.py`: the model, chosen by the `llm_provider` setting; callers use `llm.turn(settings, …)` and `llm.problem(settings)`.
  - `claude_code` runs the official `claude -p` CLI, signed in with the owner's own subscription; Donna never stores that sign-in.
  - That call uses `--tools ""`, a `--json-schema` step of `{reply, tool_call}` (one tool per step, which Donna runs with her normal permissions), and a neutral working directory so no project CLAUDE.md loads.
  - Groq streaming is the default provider; the points below are about Groq.
  - Tool-call deltas are accumulated by index.
  - 429s are retried using `retry-after`.
  - `tool_use_failed` is retried once.
  - `reasoning_effort` applies to gpt-oss only. gpt-oss has no parallel tool calls.
- `donna/store.py`: stdlib sqlite3 in WAL mode (`data/donna.db`). It holds conversations, messages, `messages_fts` (FTS5), mcp_servers, and settings as JSON values. Settings keys must exist in `DEFAULT_SETTINGS`.
- `donna/vault.py`: keyring (Windows Credential Manager, service `donna`).
  - Values over 500 characters are chunked, because WinVault rejects long passwords.
  - On startup, `GROQ_API_KEY` and `INTERNAL_INTERGRATION_TOKEN` are imported from `.env`.
- `donna/images.py`: image generation (the `images` connection, tool `generate_image` in `tools/image_tools.py`).
  - `MODELS` is the registry: one line per model (id, label, provider, remote name, request kind). The tool description, the Connections card and the model picker all read it. A new service is one function in `PROVIDERS`.
  - Today's provider is Cloudflare Workers AI on the owner's free account (10,000 Neurons/day): FLUX.1 takes JSON, FLUX.2 takes multipart. Account ID and token live in the vault.
  - The chosen model is the `image_model` setting (the **Model** button on the card); the tool's `model` argument overrides it for one picture.
  - The chat model writes the prompt. Pictures are saved in `data/images` and served by `GET /api/v1/images/{name}`. The tool result carries only the file name; `Chat.tsx` (`Pictures`) shows the picture from it, so no image bytes or link go through the model.
  - While a picture is being made, `Picture` shows a blurred haze with a percentage in the corner, then the image clears from blurred to sharp and a Download button appears. Cloudflare reports no progress, so the percentage is an estimate from elapsed time: `Model.seconds` at first, then the model's last real duration (localStorage). The reveal state lives in a module-level map so it survives the live reply being swapped for the saved message. `DONNA_FAKE_IMAGE_SECONDS` slows the fake generation so UI tests can see this.
  - Connecting (`POST /connections/images`) makes one test picture and saves the credentials only if it worked.
  - It is in `hub.WRITES` (hidden in plan mode), not `CONFIRM`. The owner's own phone chat doesn't get it (the owner uses the web chat).
  - Contacts get it through the `images` capability ("Make pictures", off by default). `agent.images_left` caps it per contact per 24 h (`contact_images_per_day`, counted from `image.generated` audit rows). It is in `permissions.DRAFTABLE`, so it also runs while drafting a Suggest-mode reply: the picture names ride in the draft's `args.images`.
  - `ChannelManager.send_reply` sends the text, then each picture from the turn's tool events (`pictures()`), through `BaseChannel.send_image` (WhatsApp: OpenWA `send-image` with base64; Telegram: `sendPhoto` upload). Sent pictures are `channel_messages` rows of type `image` with `attachments [{file}]`, shown in the Inbox.
- `donna/files.py`: documents (`create_document` in `tools/file_tools.py`). The model writes Markdown; PDFs are drawn with fpdf2 from markdown-it HTML in the bundled Noto fonts (`donna/fonts`, OFL; Devanagari fallback + uharfbuzz shaping). Saved as `data/files/doc_<hex>-<slug>.(pdf|md)`, served by `GET /api/v1/files/{name}` (inline, `?download=1` attachment). `Chat.tsx` `Files` shows a file card from the name in the tool result, like pictures.
- Files and pictures go out on channels too: `channels.manager.outputs()` reads them from a turn's tool events; `send_reply` sends text then each file (`BaseChannel.send_image` / `send_document`: OpenWA `send-image`/`send-document` base64, Telegram `sendPhoto`/`sendDocument`). Contact turns, the owner's phone chat (documents only, no pictures), approved drafts and scheduled runs (`Note.attachments`, `send_to_contact(attachments=)`) all use it.
- `tools/news_tools.py`: `get_news`, Google News RSS (no key), parsed with ElementTree (DOCTYPE/ENTITY refused).
- `donna/jira.py` + `tools/jira_tools.py`: Jira Cloud REST v3 with the owner's email + API token (vault `jira_site`/`jira_email`/`jira_api_token`). Search uses `POST /rest/api/3/search/jql`; comments are ADF.
  - Contacts: capabilities `jira.read` and `jira.comment` (always approval: both comment and move are in `CONFIRM`). On a contact turn `agent._run_tool` overwrites every Jira call's `projects` with the `jira_projects` setting (and blanks `jql`, and signs comments "(added by Donna for <name>)") before the permission check, so the approval hash covers it; `jira.py` checks each key against those projects again.
- `donna/pakka.py` + `tools/pakka_tools.py`: shared expenses in Pakka (the owner's expense tracker, a separate repo) through **only** its Splitwise-compatible `/api/v3.0` endpoints (Bearer key; vault `pakka_url`/`pakka_api_key`). Don't add Pakka-specific endpoints without the owner.
  - Donna resolves names → Pakka person ids and splits amounts into exact paise itself (`pakka.shares`). Update/delete are in `CONFIRM`.
  - **Bills are drafts first** (`donna/expense_drafts.py`, table `expense_drafts`, mockup `docs/design/donna-expense-ui-mockup.html`). `add_shared_expense` / `settle_up` are runtime tools that only make a draft (B12, 30 min). Saving happens in code: the web `BillCard` (`components/BillCard.tsx`, Save → `POST /expense-drafts/{id}/save` with the card's edits), or on WhatsApp/Telegram the Save poll vote / "1" / "save" (`ChannelManager._draft_answer`, before any model call; while a draft is open, follow-ups skip the trigger word). One `create_expense` per draft (idempotency key `draft-<id>-<created>`); "undo" for 10 min. `save_expense_draft` is hidden from the model (`runtime_tools.HIDDEN`): only an approval runs it, when a contact's `expenses.add` is on approval.
  - Contacts (roommates): capabilities `expenses.read` / `expenses.add`. `agent._run_tool` overwrites every Pakka call's `as_person` with the contact's display name, which must match their Pakka name; calls are then limited to groups they're in, and "me" means them.
- `schedule_task(deliver_to=)`: "me" → `owner_chat` + `in_app`, "web"/empty → defaults, a contact name → `deliver_contact_id` (exactly one match). Contacts may not pass it (`permissions.decide`).
- `tools/google_auth.py`: one Google sign-in shared by Gmail, Calendar and Drive (`tools/drive_tools.py`).
  - Scopes are gmail.modify + gmail.send + calendar + drive.file (only files Donna creates). Sign-ins from before Drive lack it: `has_scope(DRIVE)`; the Drive card then shows Sign in.
  - Only `{refresh_token, scopes, email}` and the OAuth client are stored.
  - `authorize()` runs `InstalledAppFlow.run_local_server` (blocking, so it's called from a thread). It needs a browser on Donna's own machine, so it is only used when the page is open on 127.0.0.1/localhost.
  - Opened from another device (the VM over Tailscale, `REMOTE` in `Connections.tsx`), sign-in takes two steps: `begin()` gives Google's link with the redirect `http://127.0.0.1:53682/` (`LANDING`; nothing listens there, a Desktop-app client allows any loopback port); the owner's tab ends on that address, they paste it back, and `finish()` exchanges the code (state + PKCE, 15 minutes, one pending sign-in). Routes: `POST /connections/google/authorize/start|finish`. The saved `scopes` are what Google actually allowed; Gmail and Calendar are required, Drive may be missing.
  - `RefreshError` → `needs_reauth` (tokens in Testing mode expire after 7 days).
- **Scheduling** splits work across processes. The scheduler decides *when* a task runs; Donna decides *how*.
  - `scheduler/src/` (Node) owns recurrence math (`recurrence.ts`: once / interval `30m` / cron in the task's timezone), `next_run_at`, and one delayed BullMQ job per task (`jobId task-<id>-<epochMs>`).
    - The worker (`worker.ts`, concurrency 1) re-reads the task from PostgreSQL. It skips jobs that are cancelled, paused or stale (`next_run_at ≠ scheduledFor`).
    - It claims the occurrence in `task_executions`, where `UNIQUE(task_id, scheduled_for)` is the idempotency key, and applies the catch-up policy (`policy.ts`).
    - It then calls FastAPI and advances recurring tasks.
    - `reconcile()` rebuilds Redis from PostgreSQL at startup, when Redis reconnects, and every 5 minutes.
    - The worker never touches SQLite, MCP or Groq.
  - `donna/tasks.py` (`TaskService`) does task CRUD in PostgreSQL. Every change ends with the scheduler's `sync`. Schedules are validated through the scheduler's `/preview`, so recurrence isn't duplicated in Python.
    - `execute()` sends reminders through `notify.py` (Windows toast + in-app `notifications`), with no Groq call.
    - AI tasks run `agent.run_chat` with `Run(unattended=True)`. Confirm tools are refused (the execution becomes `approval_required`), and the `schedule` tool group is hidden.
  - `POST /api/v1/internal/scheduled-tasks/{id}/execute` requires `Bearer <internal_api_token>`. The token is generated into the vault. The scheduler gets it (and `postgres_url`) as process env from `scripts/scheduler.ps1`.
  - `donna/pg.py` uses psycopg's **sync** pool through `asyncio.to_thread`: psycopg async can't run on Windows' Proactor loop, which uvicorn and stdio MCP need. Donna starts without PostgreSQL; only the scheduling routes return 503.
  - Schema changes are new files in `migrations/postgres/` (tracked in `schema_migrations`). Never edit an applied migration.
- **Messaging channels** (WhatsApp via OpenWA, Telegram; `docs/ARCHITECTURE.md` §12). There is one agent runtime: `runtime.run_agent_turn` wraps `agent.run_chat` for headless callers (channels, scheduled AI tasks, approval follow-ups).
  - A turn's `permissions.TurnContext` says who it's for. `None` is the owner on the web. `audience="contact"` only sees tools whose capability is on or approval for that contact; `permissions.decide` runs when the tool list is built and again on each call.
    - `hub.CONFIRM` tools are always approval for contacts. Contacts may only use `schedule_task` for manual-mode reminders.
    - Gated calls in channel turns become `approvals` rows (`on_gated="approval"`), not live futures.
  - `channels/manager.py` (`ChannelManager`) runs the pipeline: dedupe (`channel_events` UNIQUE), kill switch and pauses, `contacts.resolve` (unknown sender → disabled, discovered contact), mode (disabled / suggest / auto / human_first), working hours and rate limits. All of this happens before any model call.
    - Owner identities (`contacts.is_owner`) get owner turns; `approve CODE` / `reject CODE` are parsed in code.
    - Approvals are single use (conditional UPDATE), bound to `payload_hash`, expire, and re-check permissions before running.
  - `donna/openwa.py` owns the OpenWA process. The WhatsApp Connect button (`POST /channels/whatsapp/setup`, polled with GET) runs `openwa.Setup`: check Node/git → install the pinned tag (first time) → start it detached on loopback (key as process env, `scripts/openwa-localhost.cjs` preload) → `ChannelManager.connect` → QR. At startup Donna restarts it if WhatsApp is connected. Nothing else starts OpenWA.
  - Adapters (`channels/whatsapp.py`, `channels/telegram.py`) only translate. The WhatsApp webhook `POST /api/v1/webhooks/whatsapp` is HMAC-signed (`X-OpenWA-Signature`), with a 10-minute replay window and a 2 MB cap. Telegram long-polls.
  - **Identity** (`identity.py`). With contacts, Donna is the owner's AI assistant and never the owner.
    - `contact_prompt` is built from each contact's communication profile (relationship defaults overridden by explicit fields). Background and notes are labelled "for understanding only".
    - The introduction is enforced in code (`with_introduction` when `needs_introduction`), `clean()` strips "(User)"/"raha/rahi" placeholders, and Donna writes in her own voice: `send_message` attributes the words to the owner ("<owner> cha message: …", `identity.relay`) only with `from_owner=true`, which the model sets when the owner said to quote them.
    - A message Donna starts (`ChannelManager.send_to_contact`) opens with the one-line `identity.opening` the first time, and again only after `identity.INTRO_GAP` (30 days) of silence; it never ends with "How can I help you?".
    - A scheduled AI task that delivers to a contact (`TaskService._run_ai`, `tasks.delivery_brief`): the model writes only the message, `send_message` is hidden for that run, `NOTHING_TO_SEND` sends nothing, and the owner's report ("Sent to X: …") goes to the owner, never to the contact. The scenarios are in `tests/test_outreach.py`.
  - **Trigger word** (`require_trigger`, `trigger_word`, default `@donna`): **off by default** since migration 008, so enabled contacts write normally. `messaging_enabled` ("Donna on/off") is the switch that decides whether WhatsApp/Telegram messages are answered at all. With the trigger switched on in Settings:
    - Messages without it are stored and left for the owner, with no model call.
    - Each chat gets one hint, `identity.trigger_hint`, recorded in `channel_conversations.trigger_hint_at` (migration 003).
    - The trigger is stripped before Donna reads the message.
  - **Requests** (`contact_requests.py`): contact turns call `record_request` / `update_request`. Scope comes from the turn; types are limited by `contacts.allowed_requests`.
    - Callbacks, messages and urgent requests go straight to `waiting_for_owner` and notify the owner; their tool result gives the model a safe confirmation phrase.
    - The owner manages requests in Inbox → Requests (`PATCH /requests/{id}`, optional `inform_about_request`). The contact is told about a decision only when the owner says so: the "Also tell <name>" box is off by default, and from the phone `approve R12` only marks it while `approve R12 and tell him` also informs them (`REQUEST_CMD`).
  - **Availability and the away menu** (`availability.py`, mockup `docs/design/donna-availability-mockup.html`). The effective status is: the owner's manual status (setting `availability`, until it expires) → the Google Calendar event now ("In a meeting", `calendar_auto_status`, cached 2 min) → `sleep_hours` → available.
    - While away, a saved (non-discovered) contact writing without the trigger gets one greeting per status period (`channel_conversations.greeted_key`, migration 005) plus a menu: `BaseChannel.send_menu`, which is a single-choice WhatsApp poll (real buttons are Business-API only) or numbered text elsewhere. A `poll.vote` webhook becomes an `IncomingMessage` of type `choice`.
    - A choice (vote, or "2"/"meeting" within 2 h of the greeting) starts a flow (`menu_flow`, 30 min idle timeout). Its messages reach Donna without the trigger, with `availability.flow_instructions` in the prompt. The flow ends when its request reaches `waiting_for_owner`.
    - Meetings: `suggest_meeting_slots` (contact-only, free/busy within `meeting_hours`) → `record_request` → the owner approves (Inbox, or `approve R12` / `decline R12` from the owner's chat) → `ChannelManager.approve_meeting` books with Meet (+ an invite to `details.email`) and sends the link. A contact cancelling their booked meeting deletes the event automatically (`cancel_booking`); a reschedule reopens it for the owner.
    - The owner's chat also takes `status sleeping until 7am`, and `donna off` / `donna on` (the `messaging_enabled` switch, checked before the switch so it works while off; also the top-bar button). Urgent requests ping the phone during DND/Sleeping only if `urgent_notify_dnd` / `urgent_notify_sleeping` are on.
  - Runtime tools (`runtime_tools.py`: remember, list_memories, forget_memory, list_contacts, read_chat, send_message) run in-process because they need the turn. Memory scope comes from the turn, never from tool arguments.
  - SQLite migrations: `migrations/sqlite/NNN_*.sql`, applied by `Store._migrate` (PRAGMA user_version). Never edit an applied one. `conversations.source` keeps channel chats out of the web sidebar.
  - Automations reuse the scheduler: the `owner_chat` notification channel, `payload.deliver_contact_id` (needs the contact's `initiate` capability) and the `automations_enabled` switch.
- **Client boards and the team's daily loop** (`docs/Donna_Client_Board_Scope.md`, mockup `docs/design/donna-client-board-mockup.html`; SQLite migrations 008 to 011).
  - `donna/boards.py` is the data and the rules: team members (a contact + email, job hours, check-in switch; `create_member` turns on Auto and `initiate`), boards from `TEMPLATES`, people with a role per board (`ROLES`, what each may do from WhatsApp in `CAN`), the progress log, open items, meetings and RSVPs. `parse_times` reads free time as people type it; `find_slot` picks a meeting time in code from the answers, job hours and the owner's free/busy. Cover and profile pictures are checked by their bytes (`set_image`, JPEG/PNG/WebP, 6 MB) and live in `data/boards`.
  - `donna/team_loop.py` (`TeamLoop`, `app.state.team`) sends everything, in code with no model call: the evening check-in (a multi-select WhatsApp poll, typed times also work), one nudge, the plan to the owner, booking (`create_event` with Meet; each team attendee gets "Join: <link>" on WhatsApp), the morning brief with the Meet link and "Can you join?", the reason for a "no" (told to the owner and the board's admins), reminders, and the after-meeting question to the admin. Message texts are `MESSAGES`, overridable in the `board_messages` setting.
  - It runs from an in-process clock (`TeamLoop.run`, every 30 s, started in the lifespan), once per routine per day (`team_runs`), only while `team_loop_enabled` (off by default) and `messaging_enabled` are on. It does not use the BullMQ scheduler.
  - `ChannelManager._process` calls `team.inbound` for a team member right after the kill switch (answers to an open question in `team_prompts`, and the word "boards" for the menu). The owner's phone takes `approve plan`, `approve M12`, `decline M12` (`team_loop.OWNER_CMD`, before `APPROVAL_CMD`). A meeting asked for on WhatsApp waits for the owner, except a board admin's (below).
  - **Board admins on WhatsApp** (migration 011). What each role may do from the boards menu is `boards.CAN`; the menu is `team_loop.ACTIONS` (12 at most: a WhatsApp poll holds 12 options). Everyone reads the status, logs updates and ticks off tasks; a lead also adds tasks ("Send the quote, for Sneha, by Friday": only `for <name>` and `by <day>` are read out) and sees availability; lead and point of contact ask for a meeting. An admin also adds team members, asks the board's team now when they are free (`TeamLoop.ask_board`), sets the board's own evening ask (`boards.ask_time`, also on the board's People tab and `update_board(daily_ask=)`), and their meeting is booked straight away with the owner told ("cancel M12"), unless `board_admins_book` is off. Such a meeting only has the owner and the team, never client people.
    - `TeamLoop.run_boards` runs each tick while `messaging_enabled` is on, **without** `team_loop_enabled`: it sends each board's evening ask once a day (`team_runs` routine `ask:<board id>`; people already asked or with their check-in switched off are skipped) and `tell_admins` passes every new or changed availability answer to the admins of the boards that member is on (`team_availability.told_at`, after `TOLD_AFTER` seconds because a poll arrives one tick at a time).
    - **Welcome message**: `TeamLoop.invite` tells a team member on WhatsApp which board they were added to, their role and what it lets them do (`MESSAGES["welcome"]`, `boards.can_words`; `board_people.invited_at`). It is sent from the "Tell them on WhatsApp" switch in Add a team member, "Send welcome" in their profile (`POST /boards/{id}/people/{pid}/invite`), when an admin adds someone from WhatsApp, and by `add_board_person(invite=true)`, which `agent.needs_approval` gates because it sends a message.
    - Nobody on the team can create AI tasks or reach the owner's board tools (`tools/board_tools.py`).
  - **A team member talks to Donna about their board** (`donna/team_tools.py`; runtime tools, group `team_boards`). Anyone on a board works on it with Donna directly in their own chat, instead of Donna taking a message for the owner: `my_boards`, `board_info` (status, progress, tasks, meetings, people, availability), `log_board_progress`, `board_task` (add / done / reopen), `request_board_meeting` (ends in `TeamLoop.request_meeting`, like the menu: an admin's is booked, anyone else's waits for the owner), `board_admin` (add_member, ask_team, evening_ask, stage).
    - There is no capability switch: being on a board is the permission. `team_tools.allowed` (→ `TurnContext.team_tools`, set in `ChannelManager` for a contact's turn) names the tools their roles allow; `permissions.decide` shows only those, never to the owner (`permissions.TEAM_TOOLS`), and `agent.run_chat` always sends that group.
    - The person comes from the turn, never from an argument; a board is only looked up among `boards.boards_of(them)`, and each action is checked against `boards.CAN` for their role on that board at call time. Keep both checks when adding an action (`tests/test_boards.py`, "a team member talks to Donna").
    - `team_tools.prompt_block` adds their boards, their role on each and what it allows to the contact prompt, with the rule not to record a request for something the tools can do. The status they read includes `about` and `offer`, never `context` or the proposed value.
  - Routes are in `donna/boards_api.py` (`/api/v1/boards…`, `/team…`, `/meetings…`, `/board-images/{name}`); chat tools in `tools/board_tools.py` (connection `boards`).
  - **Donna runs a board from chat** (web and the owner's phone chat alike; contacts and team members never get these tools): `create_board`, `update_board` (replaces the fields passed, `"-"` empties one, `stage="next"`), `note_about_client` (adds a line), `board_status` (everything, with task numbers `#12`), `add_board_task` / `update_board_task` (done, words, assignee, due, remove), `add_board_person` / `remove_board_person`, `log_board_update`, `schedule_board_meeting` / `cancel_board_meeting`, `delete_board`. `delete_board` and the two meeting tools are in `hub.CONFIRM`; the rest are `WRITES`. Boards are found by name (`boards.find`: exact, then one partial match). Creating a team member stays in the Team app (it switches a contact to Auto).
  - **From a client's website**: `read_webpage` (`tools/web_tools.py`, connection `web`) returns a page's title, description and text (3,000 characters, menus and footers dropped), then the model calls `create_board`. The offer, the price and the context are never taken from the page (the tool descriptions say so). The reader only opens http/https on ports 80/443, refuses any name with a non-public address (loopback, private ranges, the tailnet), connects to the address it checked and re-checks every redirect, because Donna's own services have no login. Keep those checks when changing it (`tests/test_web.py`). "Create a team member" is in Team; "Add a team member" on a board picks an existing one. Client people are only stored and emailed invites; Donna never messages them.
  - **Board tasks** are `board_items` rows with an `assignee` (`""`, `"owner"`, or the contact id of a team member on that board) and a `due` day (`YYYY-MM-DD` or `""`), checked in `boards.add_item` / `update_item`. Removing someone from a board or from the team clears their name from its tasks. Chat tool: `add_board_task`.
  - **A board's scheduled tasks** are ordinary scheduled tasks with `payload.board_id` (no PostgreSQL migration; exposed as `board_id`). `GET /scheduled-tasks?board_id=<id|none>` filters by client, `GET /scheduled-task-runs?board_id=` lists a board's latest runs, `schedule_task(board=)` / `list_scheduled_tasks(board=)` do the same from chat (contacts may not pass `board`). A board's AI task gets `boards.digest` appended to its prompt. Deleting a board keeps its tasks, without a client (`TaskService.unlink_board`).
  - **The client brief** (the board's Client tab): three texts on the board, `about`, `offer` and `context` (`boards.BRIEF`, migration 010), plus short facts in `props` (`industry`, `location`, `website`, `since`, `value`). `boards.digest(brief=…)` adds them for the model: all three for the owner's chat (`board_status`), suggestions and the owner's AI tasks; only `about` and `offer` for an AI task that delivers to a contact; none in the team's WhatsApp status. Chat tool: `note_about_client` (adds a line to one part).
  - Built-in covers and profile pictures are SVG drawn in the UI (`web/src/components/boardArt.tsx`); the server stores only the name: cover `builtin:<id>` (`boards.ART_COVERS`), icon `builtin:(mo|em|sh):<id>` (`boards.ICON`). A new one needs both sides.
  - Not built: reading Wispr notes automatically (notes are pasted on the board's Meeting notes tab), a template editor, "My board".
- `web/src/App.tsx` holds all app state; the components live in `web/src/components/`. `Tasks.tsx` is the Tasks page (a "say it in your own words" box hands the text to chat, where `schedule_task` does the work; client chips filter the list by board, and a board's scheduled row opens the page filtered to it), `Inbox.tsx` has two tabs, Requests and Conversations (pending approvals show above Requests as "Needs your OK"; there is no approvals history or activity log in the UI, the `audit` table is still written), `Contacts.tsx` contacts (square initial tiles) and their permissions, `Boards.tsx` (the gallery), `Board.tsx` (one board) and `Team.tsx` the client boards, with their shared pieces in `boardKit.tsx`, and `Channels.tsx` the WhatsApp/Telegram cards on Connections. The app polls `/notifications` every 20 s and shows each one as a toast.
  - Layout: the colours are Donna's own violet palette everywhere (`--donna-*`); only Inbox → Conversations uses a WhatsApp theme (the `.wa` scope in `wa.css`: chat list with avatars, wallpaper, grey/green bubbles, ticks). `Sidebar.tsx` holds only the workspace name, New chat, Search and one flat chat list (newest first, pinned on top), plus the status card. The apps (Chat, Inbox, Contacts, Tasks, Client boards, Team, Connections, Settings: `APPS` in `Sidebar.tsx`) are icons in the `AppDock` under the chat box (`App.tsx`). The main panel has a `TopBar` (in `App.tsx`) and the views. There is no activity panel: tool arguments, results and timings live in the expandable tool cards in `Chat.tsx`.
  - `components/ambient/` is the wireframe + ASCII mountain on a 2D canvas (`terrain.ts`, tuned only in `ambient.config.ts`). It animates only on the idle welcome screen (paused on composer focus, in conversations, hidden tabs and reduced motion) and never depends on run events.
  - Activity uses the `thinking-orbs` package. `components/orbState.ts` maps real run data to orb states (Plan → weaving, read tools → searching, other tools → working, streamed text → composing, approval → breathing). `listening`/`shaping` stay unused: there is no voice input or structured-output event. `DonnaOrb` (icons.tsx) is the logo only.
  - Icons: `Icon` in `icons.tsx` maps short names to Hugeicons (`@hugeicons/react` + `@hugeicons/core-free-icons`, MIT). Add new names to its `ICONS` map.
  - Styling: `neon-dusk.css` (primitives and pages) + `app.css` + `donna.css` (shell, chat, composer; the `--donna-*` tokens) + `wa.css` (shell additions in the violet palette: brand line, flat chat list, app dock with per-app `--app-*` colours, contact tiles; plus the WhatsApp theme, whose `--wa-*` tokens exist only inside `.wa`) + `boards.css` (Boards and Team, on `--donna-*` tokens). One board is a bento with colour-folder tabs, the design the owner chose (demo `docs/design/donna-client-board-bento.html`): cover and team, four number tiles, then the sections as tabs where the open tab and the page under it share the section's colour (`--acc`). Its classes all start with `bb-`. Scrollbars are themed once, in `donna.css` (the WhatsApp view keeps its own). New class names must not reuse `.who` or `.st` (chat styles).
  - Fonts are local: @fontsource Geist Sans, Inter and Geist Mono (Latin subsets).

### Conventions for tools

- Tools return a plain `str`. Errors are returned as strings starting with "Error", which `hub.call` treats as failures. Don't raise.
- The docstring and type hints become the schema the LLM sees. Document formats and IDs in the docstring. The model is sent at most `hub.BUILTIN_DESCRIPTION` (1,600) characters of it, and one connection's tools go out together, so keep docstrings short (`test_every_built_in_tool_description_reaches_the_model_whole`).
- Google tools are `async` and run the blocking googleapiclient calls in `asyncio.to_thread`. They call `tools.google_auth.service()`.
- Calendar times are local times without an offset, interpreted in the calendar's own timezone (`settings.get timezone`). All-day events use dates, with an exclusive end date.
- Notion uses notion-client 3.x on API 2025-09-03:
  - `data_sources.query` (not `databases.query`);
  - search filter `page` / `data_source`;
  - `in_trash=True` to delete.
  
  The client is built per call from the vault, so a missing token only fails the Notion tools.
- A new tool module must be imported in `server.py`, and its tool names added to `hub.BUILTIN`.

## Environment

Keys live in Windows Credential Manager (on Linux: the owner-only file `~/.config/donna/secrets.json`, `vault.FileKeyring`, override with `DONNA_SECRETS_FILE`), including `postgres_url`, `internal_api_token`, `openwa_api_key`, `openwa_webhook_secret` and `telegram_bot_token`. `DONNA_POSTGRES_URL` / `DONNA_INTERNAL_API_TOKEN` override them in tests. `.env` (gitignored; template in `.env.example`) is only read to import `GROQ_API_KEY` / `INTERNAL_INTERGRATION_TOKEN` on first start. Runtime data (`data/`: DB, logs) is gitignored.

PostgreSQL tests in `tests/test_tasks.py` run only when `DONNA_TEST_POSTGRES_URL` is set. They create and drop a throwaway schema.
