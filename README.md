# Donna MCP Assistant

A local, free AI assistant with a web interface. Donna chats through Groq's free tier
(`openai/gpt-oss-120b`) and acts on your Gmail, Google Calendar and Notion, plus any
MCP server you add. Everything runs on your computer: conversations are stored in a
local SQLite file, and keys and sign-ins are kept in Windows Credential Manager.

## Features

- **Chat with streaming replies.** Live tool-call cards show the arguments, result and timing of each step, and an activity panel lists every tool call.
- **Approval before side effects.** Sending, replying, forwarding, deleting and calendar changes pause for your **Approve / Reject**.
- **Saved conversations** with full-text search, pin, rename and delete.
- **Connections page** with guided setup:
  - **Google** (Gmail, Calendar and Drive): upload `credentials.json`, sign in once, one-click **Re-authorize** when the 7-day testing token expires. Drive access is limited to the files Donna creates.
  - **Notion**: paste the integration secret, and Donna checks it and lists your shared pages.
  - **Image generation**: paste a free Cloudflare Workers AI token, pick a model, and ask for a picture in chat. Donna writes the detailed prompt and shows the result in the conversation.
  - **Jira** (Cloud): your site, Atlassian email and an API token. You pick which projects contacts may ask about.
  - **Files** and **News** need no setup: Donna makes PDFs and Markdown files (a file card with **Download**) and reads Google News headlines.
  - **Any MCP server**: presets for Filesystem, Fetch, Git and Memory, or a custom command/URL. Donna tests the server, lists its tools, and lets you switch each one on or off.
- **Settings**: Groq key (tested before saving), model, reasoning effort, timezone, pixel grid and reduced motion, **Export** (JSON download) and **Wipe**.
- **Scheduled tasks**: reminders (no AI, no Groq quota) and AI tasks ("every weekday at 9, summarize my unread email"), once, every N minutes, or on a cron schedule in your timezone.
  - Manage them on the **Tasks** page or by asking in chat.
  - Results arrive as a Windows notification and inside Donna.
  - They run even when the browser is closed, through a local BullMQ scheduler.
- **Command palette** (Ctrl+K), `/` commands in the composer, an **offline banner**, first-time setup, and a layout that works on phones.

## Quick start (Windows)

```powershell
git clone https://github.com/yashthikane/mcps.git
cd mcps
scripts\start.ps1          # creates the venv, builds the UI on first run, opens http://127.0.0.1:8765
```

Requirements: Python 3.12, Node.js 20+, and a free Groq API key from https://console.groq.com/keys.
First-time setup asks for the key. If `GROQ_API_KEY` is in `.env`, it is imported automatically.

To start again later: `scripts\start.ps1`, or `venv\Scripts\python -m donna`.

### Connecting your apps

Open **Connections** and follow the wizards. Links and exact clicks are shown inside each step.

| Connection | What you need | Time |
|---|---|---|
| Gmail, Calendar + Drive | A free Google Cloud project with the Gmail, Calendar and Drive APIs enabled, an OAuth client of type **Desktop app**, and yourself as a test user | ~5 min |
| Notion | An internal integration at notion.so/profile/integrations, shared with the pages Donna may use | ~2 min |
| Image generation | A free Cloudflare account, its Account ID and a Workers AI API token (Workers AI page → **Use REST API**) | ~3 min |
| Jira | Your Jira Cloud site (yourteam.atlassian.net) and an API token from id.atlassian.com → Security → API tokens | ~2 min |
| MCP servers | The server's command (`npx …` needs Node.js; `uvx …` needs [uv](https://docs.astral.sh/uv/)) or its HTTP URL | ~1 min |

Image generation uses Cloudflare's free daily allowance (10,000 Neurons, reset at 00:00 UTC). Your prompts are sent
to Cloudflare; the pictures are saved in `data\images`. Change the model with the **Model** button on the card.
You make pictures in the web chat. Contacts can get them on WhatsApp or Telegram too, once you switch on **Make pictures**
in their permissions (Contacts → the person). Each contact gets 5 a day by default (Settings → Messaging → Pictures per
contact / day), so nobody uses up the allowance. A drafted reply with a picture waits in Inbox → Approvals like any draft.

Already connected Google before Drive existed? Enable the Google Drive API in the same Cloud project, then click
**Sign in** on the Google Drive card once.

**Jira for your team.** In Contacts, give a person **See Jira progress** (status, assignee, subtasks and comments) and, if
you like, **Comment on Jira**, which always waits for your approval and is signed "(added by Donna for <name>)". They
only get answers about the projects you ticked in the Jira wizard; Donna enforces that in code, whatever is asked.

**Scheduled jobs that send things.** Ask in chat (web or your own WhatsApp), e.g. "every day at 10 am read the Notion
page Content plan, make a PDF, upload it to Drive and send me the link on WhatsApp". Donna sets where the result goes
(your WhatsApp, Donna's notifications, or a contact), and PDFs and pictures made during the run arrive as files.

### Scheduled tasks (optional, one-time setup)

Scheduling uses three more local pieces: PostgreSQL (install it from postgresql.org; it runs as a Windows service), Redis inside WSL Ubuntu, and a small Node service. Run this once:

```powershell
scripts\setup-scheduler.ps1   # installs Redis in WSL, creates the 'donna' database (asks for the postgres password), builds the scheduler
```

After that, `scripts\start.ps1` starts Redis and the scheduler automatically. Its log is `data\scheduler.log`. Without this setup, everything else in Donna works as before.

### WhatsApp and Telegram (optional)

Donna can answer on WhatsApp and Telegram with the same tools, Google sign-in and memory as the web chat.
Nobody gets an answer until you enable them in **Contacts**, and what Donna may do for each person
(check your availability, book meetings, draft emails…) is set per contact and enforced in code.

**WhatsApp** runs through [OpenWA](https://github.com/rmyndharis/OpenWA), a local WhatsApp Web gateway
(needs Node.js 22.19+ and git). Click **Connections → WhatsApp → Connect**: the first time, Donna installs
OpenWA into `external\openwa` (a few minutes, it downloads Chromium), starts it on 127.0.0.1, and shows a
QR code. Scan it from the phone with Donna's number (WhatsApp → Linked devices). After that Donna starts
OpenWA by itself whenever it starts (log: `data\openwa.log`). Use a **dedicated number**: OpenWA isn't the
official WhatsApp Business API, and WhatsApp may restrict accounts it thinks are automated.
(`scripts\setup-whatsapp.ps1` installs it ahead of time from a terminal, if you prefer.)

**Telegram**: create a bot with @BotFather, paste its token under **Connections → Telegram**. No public URL is needed.

Then in **Contacts**:
1. Add yourself with **This is me**: your own chat gets full access, alerts, briefings, and approval requests
   you answer with `approve A7K2` / `reject A7K2`.
2. Add the people Donna may talk to and pick a mode: *Disabled* (default for strangers), *Suggest* (Donna
   drafts, you approve), *Auto reply* or *Human first* (you're alerted, Donna stays silent).
3. Choose what Donna may do for them. Anything that sends, books or deletes always waits for your approval
   in **Inbox → Approvals** or in your own chat.

**Settings → Messaging** has the kill switch, rate limits, approval expiry and what Donna may say about you.

## Tools

| Connection | Tools (✋ = asks for approval) |
|---|---|
| Gmail (12) | `list_emails`, `read_email`, `search_emails`, `get_unread_emails`, `send_email` ✋, `reply_email` ✋, `forward_email` ✋, `mark_email`, `delete_email` ✋, `create_draft`, `list_drafts`, `send_draft` ✋ |
| Calendar (6) | `get_events`, `list_events` (date range), `check_availability` (free/busy only), `create_event` ✋ (optional Google Meet link), `update_event` ✋, `delete_event` ✋ |
| Notion (8) | `search_notion`, `list_pages`, `read_page_content`, `create_page` (with content), `update_page_title`, `append_text_to_page`, `delete_page` ✋, `query_database` |
| Weather (1) | `get_weather` |
| Utilities (2) | `square`, `get_jokes` |
| Scheduled tasks (4) | `schedule_task`, `list_scheduled_tasks`, `cancel_scheduled_task` ✋, `snooze_scheduled_task` |
| Image generation (1) | `generate_image` (hidden in Plan mode) |
| Files (1) | `create_document` (PDF or Markdown, hidden in Plan mode) |
| News (1) | `get_news` (Google News RSS, topics, region) |
| Google Drive (2) | `upload_to_drive` (into a "Donna" folder), `list_drive_files` |
| Jira (6) | `list_jira_projects`, `search_jira_issues`, `get_jira_issue`, `my_jira_issues`, `add_jira_comment` ✋, `move_jira_issue` ✋ |
| Memory and messaging (6) | `remember`, `list_memories`, `forget_memory`, `list_contacts`, `read_chat`, `send_message` ✋ (WhatsApp/Telegram) |
| Your MCP servers | Every tool the server exposes. Tools whose names look like writes (write, delete, move, commit, …) ask first. |

## How it works

```
Browser (React + Vite) ──REST + Server-Sent Events──► FastAPI on 127.0.0.1:8765 (python -m donna)
                                                      ├─ agent   Groq streaming tool loop, approvals, Stop
                                                      ├─ hub     MCP clients: built-in tools (in-process) + your servers (stdio/HTTP)
                                                      ├─ store   SQLite data/donna.db (conversations, FTS search, servers, settings)
                                                      ├─ vault   Windows Credential Manager (Groq key, Notion secret, Google sign-in)
                                                      └─ tasks   scheduled-task CRUD + execution ──► PostgreSQL
                                                                     ▲ "run task X"      │ "sync task X"
                                                                     │                   ▼
                                     Scheduler (Node, 127.0.0.1:8766) ── BullMQ ── Redis (WSL Ubuntu)

WhatsApp ── OpenWA (Node, 127.0.0.1:2785) ──signed webhook──► channels (same agent, contacts + permissions + approvals)
Telegram ◄── long polling ───────────────────────────────────┘
```

The scheduler decides **when** a task runs; Donna decides **how**. Reminders are sent without the AI. AI tasks run Donna
unattended: they can read and summarize, and anything that needs your approval is flagged instead of done.
Details: `docs/ARCHITECTURE.md` §4. Messaging channels: §12.

- `donna/`: the backend (`app.py` API, `agent.py` chat loop, `hub.py` MCP connections, `llm.py` Groq, `store.py`, `vault.py`).
- `tools/`: the built-in MCP tools, served by `server.py` / `mcp_instance.py` (also usable from the terminal with `python client.py`).
- `web/`: the React UI (Neon Dusk design).
- `scheduler/`: the Node + TypeScript scheduler (BullMQ). `migrations/postgres/`: the scheduling tables.
- `docs/ROADMAP.md`: the plan. `docs/design/`: design explorations.

To stay within Groq's free tier (8K tokens/min), Donna only sends the tools that match your
message, for example Gmail tools when you mention email, and falls back to all tools when nothing matches.

## Self-hosting on a Linux server

Donna can run 24/7 on your own free Ubuntu 24.04 VM (for example an Oracle Always Free Ampere A1),
so scheduled tasks and WhatsApp/Telegram keep working when your laptop is off. Everything still listens on
127.0.0.1; you open the UI privately from your own devices over [Tailscale](https://tailscale.com).

1. Install Tailscale on the server (`curl -fsSL https://tailscale.com/install.sh | sh && sudo tailscale up`),
   and enable **HTTPS Certificates** in the Tailscale admin console under DNS.
2. On the server:
   ```bash
   sudo install -d -o "$USER" -g "$USER" /opt/donna
   git clone https://github.com/yashthikane/mcps.git /opt/donna && /opt/donna/scripts/linux/setup.sh
   ```
   It installs Python, Node 22, PostgreSQL 18, Redis, Chromium and the Claude Code CLI, builds everything,
   and starts the `donna`, `donna-scheduler` and nightly `donna-backup` systemd services.
3. Open `https://<server>.<tailnet>.ts.net` on any device signed in to your tailnet; on a phone, use
   "Add to Home Screen". If you use the Claude Code provider, run `claude` on the server once to sign in.

Secrets live in `~/.config/donna/secrets.json` (owner-only) instead of Windows Credential Manager.
Backups go to `~/backups` (last 14 nights). Logs: `journalctl -u donna -f`. To update: `cd /opt/donna && git pull` and run
`scripts/linux/setup.sh` again (also after moving the folder: it rewrites the services' paths). Don't run the laptop copy's WhatsApp, Telegram or scheduler at the same
time, or both copies will answer messages and run tasks.

### Giving your team the web app

By default Donna asks for no sign-in: whoever can open her address is you. To let teammates in:

1. Open **Team → The web app → Create my sign-in** (your name, email and a password of 10 characters or more). From
   then on every visit needs a sign-in, and you are the super admin.
2. Open a teammate's profile in Team, enter their email under **Web app** and copy the **Sign-in link**. Send it to
   them yourself. It works once, for 7 days; they choose their own password.
3. They get Chat, Tasks, Client boards, Team and Connections with the rights of their role (Team → Roles and rights,
   group "The web app"). Inbox, Contacts and Settings stay yours. In Connections they connect their own Gmail,
   Calendar, Drive and Notion; nobody else on the team can use those. While your Google project is in Testing mode,
   add each teammate's Google address under **Audience → Test users**.

They need to reach the address: share the server with them in Tailscale (or invite them to your tailnet). Forgot your
own password? On the server run `venv/bin/python -m donna login-reset` (as the user Donna runs as) and open the link it
prints. `login-off` removes every account and the sign-in.

## Development

```powershell
scripts\dev.ps1             # backend with auto-reload (:8765) + Vite dev server (:5173)
scripts\check.ps1           # pytest + TypeScript check + production build + scheduler build and tests
venv\Scripts\python -m pytest -q
```

### Testing the UI end to end

The browser test drives the real app with a scripted model (`DONNA_FAKE_LLM=1`), a throwaway
data folder and a separate keyring service, so your real data and keys are never touched:

```powershell
$env:DONNA_FAKE_LLM="1"; $env:DONNA_DATA_DIR="$env:TEMP\donna-e2e-data"; $env:DONNA_KEYRING_SERVICE="donna-e2e"
venv\Scripts\python -m donna --no-browser --port 8799      # in one terminal
python tests\e2e_ui.py http://127.0.0.1:8799                # in another (needs: pip install playwright)
python tests\e2e_reset.py                                   # clean up afterwards
```
