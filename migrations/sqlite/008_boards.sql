-- Client boards and the team's daily loop (docs/Donna_Client_Board_Scope.md; donna/boards.py, donna/team_loop.py).

-- A team member is a contact plus what the daily loop needs: an email for calendar invites and their usual job hours.
CREATE TABLE team_members (
  contact_id TEXT PRIMARY KEY REFERENCES contacts(id) ON DELETE CASCADE,
  email TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',             -- what they do: "Backend", "Design"
  job_hours TEXT NOT NULL DEFAULT '{}',       -- usually busy: {"days": [0-6, Monday=0], "start": "10:00", "end": "19:00"}
  checkin INTEGER NOT NULL DEFAULT 1,         -- gets the nightly "when are you free tomorrow?"
  created_at REAL NOT NULL
);

CREATE TABLE boards (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  tagline TEXT NOT NULL DEFAULT '',
  template TEXT NOT NULL DEFAULT 'freelance',
  stages TEXT NOT NULL DEFAULT '[]',          -- the template's stages, copied so the template can change later
  stage TEXT NOT NULL DEFAULT '',
  stage_since REAL,
  cover TEXT NOT NULL DEFAULT '',             -- an uploaded file in data/boards, "builtin:<key>", or ''
  icon TEXT NOT NULL DEFAULT '',              -- an uploaded file in data/boards, or '' (the initial is drawn)
  props TEXT NOT NULL DEFAULT '{}',           -- client, value, start_date…
  summary TEXT NOT NULL DEFAULT '',           -- "where things stand", rewritten by Donna or by hand
  archived INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);

-- People on a board. Team people point at a contact (who must be a team member); client people are only
-- stored: Donna never starts a WhatsApp chat with them, they get calendar invites by email.
CREATE TABLE board_people (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  board_id TEXT NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK (kind IN ('team', 'client')),
  contact_id TEXT REFERENCES contacts(id) ON DELETE CASCADE,
  name TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '',
  phone TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT 'member',        -- team: admin | lead | poc | member; client: free text ("Client owner")
  created_at REAL NOT NULL
);
CREATE UNIQUE INDEX board_people_member ON board_people(board_id, contact_id) WHERE contact_id IS NOT NULL;

CREATE TABLE board_entries (                  -- the progress log
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  board_id TEXT NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
  kind TEXT NOT NULL DEFAULT 'update' CHECK (kind IN ('update', 'meeting', 'decision', 'stage', 'note')),
  text TEXT NOT NULL,
  author TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'web' CHECK (source IN ('web', 'whatsapp', 'donna', 'notes')),
  meeting_id INTEGER,
  at REAL NOT NULL
);
CREATE INDEX board_entries_board ON board_entries(board_id, at);

CREATE TABLE board_items (                    -- open items
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  board_id TEXT NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
  text TEXT NOT NULL,
  done INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  done_at REAL
);

CREATE TABLE board_meetings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  board_id TEXT REFERENCES boards(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  day TEXT NOT NULL,                          -- YYYY-MM-DD in the owner's timezone
  start TEXT NOT NULL DEFAULT '',             -- HH:MM; '' until a time is picked
  minutes INTEGER NOT NULL DEFAULT 30,
  status TEXT NOT NULL DEFAULT 'suggested' CHECK (status IN ('suggested', 'booked', 'done', 'cancelled')),
  attendees TEXT NOT NULL DEFAULT '[]',       -- [{"contact_id", "name", "email", "kind": "team"|"client"|"owner"}]
  event_id TEXT NOT NULL DEFAULT '',
  meet_link TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',              -- why this time, or why none was found
  requested_by TEXT NOT NULL DEFAULT '',
  reminded_at REAL,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE INDEX board_meetings_day ON board_meetings(day);

CREATE TABLE meeting_rsvps (
  meeting_id INTEGER NOT NULL REFERENCES board_meetings(id) ON DELETE CASCADE,
  contact_id TEXT NOT NULL,
  answer TEXT NOT NULL CHECK (answer IN ('yes', 'late', 'no')),
  reason TEXT NOT NULL DEFAULT '',
  at REAL NOT NULL,
  PRIMARY KEY (meeting_id, contact_id)
);

CREATE TABLE team_availability (              -- one row per member per day, from the night check-in
  contact_id TEXT NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
  day TEXT NOT NULL,
  slots TEXT NOT NULL DEFAULT '[]',           -- free time as [[startMinute, endMinute], …]
  raw TEXT NOT NULL DEFAULT '',               -- what they said
  asked_at REAL,
  nudged_at REAL,
  answered_at REAL,
  PRIMARY KEY (contact_id, day)
);

CREATE TABLE team_prompts (                   -- the one question Donna is waiting on in a member's chat
  contact_id TEXT PRIMARY KEY REFERENCES contacts(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  ref TEXT NOT NULL DEFAULT '',
  asked_at REAL NOT NULL
);

CREATE TABLE team_runs (                      -- each routine runs once per day
  routine TEXT NOT NULL,
  day TEXT NOT NULL,
  at REAL NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (routine, day)
);

CREATE TABLE board_suggestions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  board_id TEXT NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
  text TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL DEFAULT 'note' CHECK (action IN ('meeting', 'item', 'note')),
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'dismissed')),
  created_at REAL NOT NULL
);

-- The trigger word is no longer needed by default (people write normally): drop a saved "on" so the new
-- default applies. It can still be switched on in Settings → Messaging.
DELETE FROM settings WHERE key = 'require_trigger';
