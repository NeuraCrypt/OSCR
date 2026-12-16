-- The contact form (the public site's plan, phase 6; the owner's decision of 2026-12-15): a message goes to the
-- editor's desk, never by email. A signed-in person reads the answer in their account; a visitor who does not
-- sign in passes Cloudflare Turnstile and gets no private answer (no address is asked). Kept 12 months after
-- it is closed, then deleted.
CREATE TABLE messages (
  id          INTEGER PRIMARY KEY,
  person_id   TEXT REFERENCES people(id) ON DELETE CASCADE,
  topic       TEXT NOT NULL CHECK (topic IN ('question', 'correction', 'appeal', 'withdraw', 'press', 'accessibility', 'other')),
  report_id   TEXT NOT NULL DEFAULT '' CHECK (length(report_id) <= 20),
  text        TEXT NOT NULL CHECK (length(text) BETWEEN 30 AND 4000),
  answer      TEXT NOT NULL DEFAULT '' CHECK (length(answer) <= 4000),
  status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
  created_at  INTEGER NOT NULL,
  closed_at   INTEGER
);
CREATE INDEX messages_status ON messages(status, created_at);
CREATE INDEX messages_person ON messages(person_id);
