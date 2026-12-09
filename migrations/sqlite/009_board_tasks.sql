-- Board tasks: an open item can belong to someone and have a day it is due.
-- (Scheduled tasks for a board live in PostgreSQL: scheduled_tasks.payload.board_id.)
ALTER TABLE board_items ADD COLUMN assignee TEXT NOT NULL DEFAULT '';   -- '' nobody, 'owner' the owner, else a team member's contact id
ALTER TABLE board_items ADD COLUMN due TEXT NOT NULL DEFAULT '';        -- YYYY-MM-DD in the owner's timezone, '' = no date
