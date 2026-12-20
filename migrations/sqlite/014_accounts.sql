-- Signing in to the web app (donna/auth.py): the owner (super admin) and the teammates he invites.
-- Until the owner creates his account nothing asks for a sign-in (Donna on one laptop, as before).
CREATE TABLE accounts (
  id TEXT PRIMARY KEY,
  email TEXT NOT NULL COLLATE NOCASE UNIQUE,
  name TEXT NOT NULL DEFAULT '',
  password TEXT NOT NULL DEFAULT '',          -- scrypt hash; '' until they open their link and choose one
  is_owner INTEGER NOT NULL DEFAULT 0,
  contact_id TEXT REFERENCES contacts(id) ON DELETE CASCADE,   -- the team member this sign-in is for (NULL: the owner)
  created_at REAL NOT NULL,
  last_login_at REAL
);
CREATE UNIQUE INDEX accounts_contact ON accounts(contact_id) WHERE contact_id IS NOT NULL;
CREATE UNIQUE INDEX accounts_owner ON accounts(is_owner) WHERE is_owner = 1;

CREATE TABLE account_sessions (
  token_hash TEXT PRIMARY KEY,                -- sha256 of the cookie's value; the value itself is never stored
  account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  created_at REAL NOT NULL,
  seen_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  agent TEXT NOT NULL DEFAULT ''
);
CREATE INDEX account_sessions_account ON account_sessions(account_id);

CREATE TABLE account_links (                  -- one-time links: "choose your password" (an invite, or a reset)
  code_hash TEXT PRIMARY KEY,
  account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  used_at REAL                                -- single use: set by a conditional UPDATE
);

-- A web chat belongs to whoever started it: '' is the owner, otherwise the teammate's account.
ALTER TABLE conversations ADD COLUMN account_id TEXT NOT NULL DEFAULT '';
