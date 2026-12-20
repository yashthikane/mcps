-- Donna as the team's agent: a workspace role per teammate, per-person switches, and one-time links to join on Telegram.
ALTER TABLE team_members ADD COLUMN role TEXT NOT NULL DEFAULT 'member';   -- admin | lead | member | intern (donna/roles.py); the owner is the super admin
ALTER TABLE team_members ADD COLUMN rights TEXT NOT NULL DEFAULT '{}';     -- this person's own switches, on top of the role: {"meetings": "off"}

CREATE TABLE team_invites (
  code_hash TEXT PRIMARY KEY,                -- sha256 of the code in the link; the code itself is shown once and never stored
  kind TEXT NOT NULL DEFAULT 'member' CHECK (kind IN ('member', 'owner')),
  contact_id TEXT NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
  channel_id TEXT NOT NULL DEFAULT 'telegram',
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  used_at REAL,                              -- single use: set by a conditional UPDATE
  used_by TEXT NOT NULL DEFAULT ''           -- the Telegram user id that claimed it
);
CREATE INDEX team_invites_contact ON team_invites(contact_id);
