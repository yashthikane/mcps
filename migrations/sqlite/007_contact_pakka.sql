-- Which Pakka person a contact is (donna/pakka.py serving): their bills, groups and "me" in expense talk.
-- Linked explicitly, so the contact's name in Donna doesn't have to match the name in Pakka.
-- Never edit this file once applied; add 008_*.sql instead.
ALTER TABLE contacts ADD COLUMN pakka_person_id TEXT NOT NULL DEFAULT '';
-- When the shared-expenses menu was last sent in a chat (donna/expense_menu.py): a typed "1".."4" answers it for 30 min.
ALTER TABLE channel_conversations ADD COLUMN expense_menu_at REAL;
