-- Bills and payments Donna proposes before anything reaches Pakka (donna/expense_drafts.py).
-- Never edit this file once applied; add 007_*.sql instead.
CREATE TABLE expense_drafts (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  id TEXT UNIQUE,                    -- B12: what the owner and the chat refer to
  kind TEXT NOT NULL,                -- bill | payment
  status TEXT NOT NULL,              -- draft | waiting (owner's approval) | saving | saved | cancelled | superseded | expired | undone
  body TEXT NOT NULL,                -- the create_expense request (JSON), with Pakka person ids
  view TEXT NOT NULL,                -- names, group and people to choose from (JSON), for the card and the chat text
  conversation_id TEXT,              -- the Donna conversation it came from
  channel_id TEXT NOT NULL DEFAULT '',
  channel_conversation_id TEXT,      -- the WhatsApp/Telegram chat, when it came from one
  contact_id TEXT,                   -- the contact it was made for (NULL: the owner)
  approval_id TEXT,                  -- when a contact's bill waits for the owner
  expense_id TEXT,                   -- Pakka's id once saved
  after TEXT NOT NULL DEFAULT '[]',  -- the group's position after saving (JSON list of lines)
  result TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  saved_at REAL
);
CREATE INDEX expense_drafts_chat ON expense_drafts (channel_conversation_id, status);
CREATE INDEX expense_drafts_conv ON expense_drafts (conversation_id, status);
