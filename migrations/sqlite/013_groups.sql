-- Donna in a Telegram group: she stays only in groups the owner or an Admin added her to, and answers when addressed.
CREATE TABLE chat_groups (
  channel_id TEXT NOT NULL,
  chat_id TEXT NOT NULL,                      -- the group's id on the channel
  title TEXT NOT NULL DEFAULT '',
  board_id TEXT NOT NULL DEFAULT '',          -- a client board's group: only that board is worked on there; '' = a team group
  enabled INTEGER NOT NULL DEFAULT 1,         -- off: Donna stays in the group and never answers
  added_by TEXT NOT NULL DEFAULT '',          -- contact id of who added her
  conversation_id TEXT NOT NULL DEFAULT '',   -- Donna's own thread for this group (what she and the people who addressed her said)
  created_at REAL NOT NULL,
  last_message_at REAL,
  PRIMARY KEY (channel_id, chat_id)
);

-- What was said in a group, text only, kept for `group_memory_days` (Settings; 0 keeps nothing): for "summarize since
-- morning" and for knowing what "this" is. Never photos or files.
CREATE TABLE group_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  channel_id TEXT NOT NULL,
  chat_id TEXT NOT NULL,
  sender_name TEXT NOT NULL DEFAULT '',
  text TEXT NOT NULL,
  created_at REAL NOT NULL
);
CREATE INDEX idx_group_messages ON group_messages(channel_id, chat_id, created_at);
