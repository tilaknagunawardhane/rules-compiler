-- 002: add a tags colum (comma separated)
ALTER TABLE notes ADD COLUMN tags TEXT NOT NULL DEFAULT '';
