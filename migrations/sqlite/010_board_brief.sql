-- The client brief on a board: who the client is, what we are offering them, and context to remember.
ALTER TABLE boards ADD COLUMN about TEXT NOT NULL DEFAULT '';
ALTER TABLE boards ADD COLUMN offer TEXT NOT NULL DEFAULT '';
ALTER TABLE boards ADD COLUMN context TEXT NOT NULL DEFAULT '';
