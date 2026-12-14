-- 001: notes table
CREATE TABLE notes (
  id         SERIAL PRIMARY KEY,
  title      VARCHAR(100) NOT NULL,
  body       TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
