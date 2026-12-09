-- Board admins on WhatsApp: the welcome message, a board's own nightly "when are you free?", and passing the answers on.
ALTER TABLE board_people ADD COLUMN invited_at REAL;                 -- when Donna told this team member about the board on WhatsApp
ALTER TABLE boards ADD COLUMN ask_time TEXT NOT NULL DEFAULT '';     -- 'HH:MM': each evening Donna asks this board's team about tomorrow ('' = off)
ALTER TABLE boards ADD COLUMN ask_by TEXT NOT NULL DEFAULT '';       -- who set it: 'You' or a board admin's name
ALTER TABLE team_availability ADD COLUMN told_at REAL;               -- when the member's board admins were last sent this answer
