-- Authors submit their paper (a PDF or a Word file) and its code repository (the owner's decision of
-- 2026-12-14). The file itself waits in Workers KV (binding FILES) until the Mac takes it, then leaves
-- Cloudflare; the Mac reads it as text and builds the review dossier (oscr/journalsintake.py).
--
-- The submitter's email address is the only one the journals keep: asked for this submission alone, used
-- for three messages (received, dossier ready for the authors' answers, report published or the
-- submission closed), and blanked after the last one.
CREATE TABLE submissions (
  id           INTEGER PRIMARY KEY,
  person_id    TEXT NOT NULL REFERENCES people(id),
  title        TEXT NOT NULL CHECK (length(title) BETWEEN 5 AND 400),
  doi          TEXT NOT NULL DEFAULT '' CHECK (length(doi) <= 200),
  repo         TEXT NOT NULL CHECK (length(repo) BETWEEN 10 AND 300),
  licence      TEXT NOT NULL CHECK (licence IN ('cc-by', 'none')),
  email        TEXT NOT NULL DEFAULT '' CHECK (length(email) <= 254),
  file_type    TEXT NOT NULL DEFAULT '' CHECK (file_type IN ('', 'pdf', 'docx')),
  file_bytes   INTEGER NOT NULL DEFAULT 0,
  file_sha256  TEXT NOT NULL DEFAULT '',
  status       TEXT NOT NULL DEFAULT 'waiting_file'
               CHECK (status IN ('waiting_file', 'received', 'taken', 'dossier', 'closed')),
  note         TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 2000),
  dossier_id   INTEGER REFERENCES dossiers(id),
  created_at   INTEGER NOT NULL,
  updated_at   INTEGER NOT NULL
);
CREATE INDEX submissions_person ON submissions(person_id);
CREATE INDEX submissions_status ON submissions(status);
CREATE UNIQUE INDEX submissions_dossier ON submissions(dossier_id) WHERE dossier_id IS NOT NULL;
