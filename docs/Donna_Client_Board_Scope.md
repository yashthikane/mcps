# Donna: Client Boards and the team's daily loop

**Status:** phases 1 to 3 and most of 4 are built (9 Dec 2026); see "What was built" at the end. The daily loop is switched off until you turn it on in Team.
**UI demo:** `docs/design/donna-client-board-mockup.html` (open it in a browser).

## 1. What this is

Today the owner asks each team member on WhatsApp when they are free, works out a slot by hand, sets up the meetings, and keeps each client's progress in their head. This feature hands that routine to Donna.

It has two halves that work together:

- **Client boards.** One page per client or project, in the style of a Notion page: cover photo, profile photo, stage, people, calendar, progress log, meeting notes, and Donna's suggestions for what to do next.
- **The daily loop.** Every night Donna asks each team member when they are free tomorrow. She turns the answers into a meeting plan for the owner to approve. Every morning she sends each member their meetings for the day and asks whether they can join; a "no" comes with a reason.

A team member can be given a role on a board. An admin can then run that board from WhatsApp, without opening the web app.

## 2. Goals and non-goals

Goals:

1. The owner never has to ask for availability by hand.
2. Tomorrow's meetings are proposed by Donna and booked with one approval.
3. Every board always answers three questions: what has been done, where things stand, what comes next.
4. A trusted team member can manage a board from WhatsApp.
5. Everything stays inside Donna's limits: free, self-hosted, Groq free tier, 8 GB RAM.

Not in this scope:

- Donna messaging clients on WhatsApp. Clients only receive calendar invites by email, and only after approval. See question 3 in section 12.
- Invoicing, payments and quotation documents. The board records that a quote was sent; it does not produce one.
- Task management to replace Jira. A board has a short list of open items, nothing more.
- Group chats. Check-ins happen in each member's one-to-one chat; Donna ignores groups today and that stays.

## 3. People and roles

There are two kinds of people on a board.

**Team members** are Donna contacts (relationship `colleague`) with a name, phone number and email. The phone is for WhatsApp; the email is for calendar invites. One person can be on several boards with a different role on each.

**Client people** (client owner, stakeholders) are also saved with name, email and phone, but Donna never starts a WhatsApp chat with them. They are invited to meetings by email.

Roles are set per board:

| What they can do | Owner | Board admin | Team lead | Point of contact | Member |
|---|---|---|---|---|---|
| Answer the check-in, answer "can you join?" | yes | yes | yes | yes | yes |
| See status, upcoming meetings, progress | yes | yes | yes | yes | yes |
| Log an update | yes | yes | yes | yes | yes |
| See the team's availability | yes | yes | yes | no | no |
| Book a team-only meeting | yes | yes | yes | asks owner | no |
| Book a meeting that includes the client | yes | asks owner | asks owner | asks owner | no |
| Change the stage | yes | yes | asks owner | no | no |
| Add or remove a team member | yes | asks owner | no | no | no |
| Create boards, change roles, edit templates | yes | no | no | no | no |

"Asks owner" means Donna creates an approval. The owner approves it in the Inbox or by replying `approve M12` on their phone, which is how approvals already work.

Two rules behind the table:

- Anything that reaches the client goes through the owner.
- A new phone number gets access to Donna only after the owner approves it once.

## 4. The client board page

Top to bottom, as in the demo:

1. **Cover photo and profile photo.** Upload an image or pick a built-in cover. Stored in `data/boards`.
2. **Title, one-line description, properties.** Stage, board admin, point of contact, client owner, start date, value, next meeting, template.
3. **Tabs:**
   - **Overview.** Stage pipeline, Donna's suggestions, a short "where things stand" summary, next meetings, open items, tomorrow's availability.
   - **Calendar.** Month view of what was done and what is planned: client meetings, team meetings, milestones. Suggested meetings appear dashed until approved. A switch shows all boards at once.
   - **Progress.** The log. Every meeting, update, decision and stage change, newest first, with who added it and from where (web, WhatsApp, Wispr, Donna).
   - **People.** Team members with roles, client people, and the form to add someone.
   - **Notes.** Meeting notes pulled from Wispr, each linked to its meeting.

A board is created from a **template** (section 8), which sets its stages and starting open items.

## 5. The daily loop

All times are settings. The defaults below are my reading of the request; the dictated note said "noon" in one place and "9 or 10 at night" in another, so please confirm them.

| When | What Donna does | Uses the model? |
|---|---|---|
| 9:00 pm | **Night check-in.** Sends each team member a WhatsApp poll: "When are you free tomorrow?" with time bands. They can tick several, or type exact times. | Only to read typed times |
| 10:00 pm | **Nudge.** One reminder to anyone who has not answered. No second reminder. | No |
| 10:30 pm | **Plan.** Intersects everyone's free time with the owner's Google Calendar, places the meetings each board needs, and sends the owner the plan. | No (slots are worked out in code) |
| After approval | **Book.** Creates the Calendar events with Meet links. Google emails the invites to every attendee. Each member also gets the plan on WhatsApp. | No |
| 8:30 am | **Morning brief.** Sends each member today's meetings with times, and one poll: "Can you make today's meetings?" A "no" is followed by "what's the reason?" | No |
| When someone declines | Tells the owner and the board admin, with the reason and the next slot when everyone is free. | No |
| 15 min before | Reminder to everyone who said yes. | No |
| 20 min after the meeting ends | Looks up the Wispr notes for that calendar event, drafts a progress entry, and asks the board admin to confirm it. | Yes, one call |

Details that matter:

- **No trigger word needed for answers.** While a check-in or a "can you join?" question is open, the member's reply goes to Donna without `@donna`. This is how open bill drafts already work.
- **A member with no answer** is shown as "not answered" on the dashboard, with their usual pattern drawn faintly. Donna does not guess. The plan marks meetings that depend on them as "if Sneha confirms".
- **Usual hours.** Each member has job hours (for example Mon to Fri, 10 am to 7 pm). They are drawn on the availability grid and used to pick sensible poll options.
- **Days off.** The check-in runs on chosen weekdays, and skips anyone who has no meeting that could involve them.

## 6. Meetings

A meeting moves through: suggested, approved, booked, done (or cancelled).

- **Where suggestions come from.** Either Donna proposes one for a board (section 7) or someone asks for one (web, or an admin on WhatsApp).
- **Who picks the time.** Code does. The model says what meeting is needed, who should attend and for how long. The slot comes from intersecting real availability, so Donna cannot invent a time nobody gave.
- **Beyond tomorrow.** Availability is only known one day ahead. A meeting asked for a later day is pencilled in using everyone's usual hours, then confirmed (and the invites sent) after that night's check-in.
- **Invites.** A Google Calendar event with a Meet link and all attendees. Google sends the emails; Donna needs no mail server.
- **Answers.** Each attendee's yes, late or no (with reason) is stored on the meeting and shown on the board and the Team page.
- **After.** The meeting becomes a progress entry, with Wispr notes if there are any.

## 7. What Donna knows, and how she suggests

Each board keeps:

- the **progress log** (everything that happened);
- a short **rolling summary** that Donna rewrites whenever an entry is added, capped at roughly 1,500 tokens so it fits the Groq limit;
- the **open items**;
- the **stage** and how long the board has been in it.

Once a night, after the plan, Donna makes one model call per active board with the summary, the open items, the stage and the last few entries. She returns up to three suggestions. Each one has a reason the owner can check ("Quote v2 was sent 4 days ago with no reply"), and an action: schedule a meeting, draft a document, or add an open item. Suggestions are saved, so opening a board costs no model calls. A **Refresh** button asks again.

Rough daily cost on Groq for three members and five boards: about 15 requests, against a limit of 1,000.

## 8. Templates

**Board templates** set the stages and starting checklist. Four to start:

| Template | Stages |
|---|---|
| Freelance client project | Lead, Discussion, Quotation, Agreement, Build, Delivery, Support |
| Retainer or support | Onboarding, Active, Review, Renewal |
| Product discovery | Brief, Research, Proposal, Decision |
| Internal project | Idea, Plan, Build, Ship |

**Message templates** are the texts Donna sends: night check-in, nudge, tomorrow's plan, morning brief, "what's the reason?", meeting reminder. Each is editable, with placeholders such as `{name}`, `{day}` and `{meetings}`.

## 9. Running a board from WhatsApp

A member writes `@donna boards`. Donna answers with polls, and most answers are produced in code with no model call, the same way the expenses menu works today:

1. **Which client board?** Only boards the person is on.
2. **What do you need?** Status, Upcoming, Log an update, Team availability, Schedule a meeting, Add a member. Options the person's role does not allow are left out.
3. Status, Upcoming and Team availability are answered directly. Log an update, Schedule a meeting and Add a member take one more message and may create an approval, per the table in section 3.

## 10. Wispr

Wispr Flow has an official remote MCP server (`https://api.wisprflow.ai/connect/mcp`) with browser sign-in, and it can look a meeting up by its calendar event. Donna already supports remote MCP servers, but not ones that need a sign-in. The work is to add that sign-in to Donna's MCP connections (the library Donna uses, fastmcp 3.2, includes it) and keep the tokens in the vault.

It needs Notetaker and MCP access on the Wispr account. If a meeting has no notes, the board admin can paste or dictate a summary instead.

Sources: [Wispr Flow: connect an MCP client](https://docs.wisprflow.ai/articles/9551372685-connect-an-mcp-client-to-wispr-flow-remote-mcp-server), [Nango: Wispr Flow MCP](https://nango.dev/docs/api-integrations/wispr-flow-mcp).

## 11. How it fits into Donna

Most of this reuses what exists.

| Need | Already in Donna |
|---|---|
| Team members, phone, email | Contacts and their capabilities |
| Sending at 9 pm and 8:30 am | The scheduler (cron tasks in the owner's timezone) |
| Polls on WhatsApp | `send_menu`; it is single-choice today, so multi-select is a small addition to verify in OpenWA |
| Menus answered without the model | The expenses menu pattern (`expense_menu.py`) |
| Owner approvals from the phone | `approvals` and `approve CODE` |
| Meet links and email invites | The Google Calendar booking used for meeting requests |
| Free/busy | `suggest_meeting_slots` |

New pieces:

- **Storage** (SQLite, one new migration): `boards`, `board_members`, `board_entries`, `board_items`, `board_meetings`, `meeting_rsvps`, `availability`, `board_suggestions`, `board_templates`.
- **Scheduler**: one new task type for routines run in code (check-in, nudge, plan, brief, notes), added by a new PostgreSQL migration.
- **Capabilities**: `boards.read`, `boards.update`, `boards.schedule`, `boards.manage`, set from the person's role on each board. On a contact's turn, Donna fills in who is asking and which boards they are on, so a tool argument cannot widen access.
- **Tools**: list boards, board status, upcoming, log an update, team availability, propose a meeting, add a member, set stage.
- **Web**: a Boards view and a Team view, two new items in the sidebar.
- **MCP sign-in** for Wispr.

## 12. Phases

Each phase is usable on its own.

1. **Team and daily loop.** Team members with roles, a basic board (name, cover, stage, people, progress log), night check-in, nudge, availability grid, morning brief with answers. This removes the daily manual work first.
2. **Meetings.** The 10:30 pm plan, approval, Calendar and Meet booking, email invites, the calendar tab, decline-with-reason and rescheduling.
3. **Boards from WhatsApp.** The `@donna boards` menu, role permissions, adding members with approval.
4. **Donna knows the board.** Rolling summary, nightly suggestions, Wispr notes into the progress log, templates editor.

## 13. Questions for you

1. **Times.** Are 9:00 pm (ask), 10:00 pm (nudge), 10:30 pm (plan) and 8:30 am (brief) right? Which weekdays?
2. **Who approves the plan?** I assumed only you. Should a board admin be able to approve team-only meetings for their board? (The table says yes.)
3. **Clients.** I kept Donna from messaging clients on WhatsApp; they only get email invites. Do you want client reminders on WhatsApp later?
4. **Roles.** Are the five roles right, or would three (owner, admin, member) be enough for a team of three?
5. **Availability answers.** Time bands in a poll plus free text, as in the demo. Would your team rather type exact times only?
6. **Wispr.** Are client calls recorded there too, or only internal ones? Notes from client calls end up in the board's memory.
7. **Phone number.** Check-ins come from your own WhatsApp number, introduced as Donna. Is that fine for the team?

## 14. What was built (9 Dec 2026)

Built as approved, with the changes you asked for after the demo:

- **Quick actions on every board**: Schedule a Meet, Add members, View members, Members' schedule. Schedule a Meet is also on the boards home.
- **Your own cover photo and profile picture** per board (JPEG, PNG or WebP, up to 6 MB), next to the six built-in covers.
- **"Create a team member" lives in Team; "Add a team member" on a board** picks someone who already exists. A board admin can do the same from WhatsApp.
- **The morning brief carries the Meet link** under each meeting ("Join: https://meet.google.com/…"). WhatsApp has no link-with-other-text, so the address itself is the link.
- Answers to section 13 that were assumed: the four times as proposed, every day; only you approve meetings (a meeting asked for on WhatsApp waits for your "approve M12"); clients get email invites only; five roles.

Different from sections 10 to 12:

| Planned | Built |
|---|---|
| A new scheduler task type and PostgreSQL migration for the routines | A small clock inside Donna (checks every 30 seconds, each routine once a day). No new moving part; boards work even when the scheduler is down. If Donna is restarted during a routine's window, the routine still runs when she is back. |
| Capabilities `boards.*` per contact | The role on each board decides (`boards.CAN`); nothing to configure per contact. |
| Wispr sign-in, notes fetched 20 minutes after a meeting | Not built. Paste the notes on the board's Meeting notes tab. After a booked meeting ends, Donna asks the board's admin on WhatsApp how it went and logs the reply. |
| Template editor | Four fixed templates (freelance, retainer, discovery, internal). |
| Rolling summary written by Donna | "Where things stand" is written by hand. Donna's suggestions come from rules that can be checked (nothing planned, quiet for a week, a stage held for two weeks, an old open item), plus at most one model call per board when "AI suggestions" is on. |

Still to check on the real WhatsApp: the multi-select poll for the evening check-in (OpenWA's `allowMultipleAnswers`). If a phone shows it as single-choice, typed answers ("7 – 9 pm", "1 3") work the same.

Later, as you said: "My board".
