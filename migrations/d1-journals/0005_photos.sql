-- A reviewer's or an editor's photo on the reviewers' page (the public site's plan, phase 5): only by the
-- person's own upload, shown only once an editor approved it, deleted at once when the person asks. The
-- picture is in Workers KV (FILES, key "photo/<person id>"); this row says where it stands. One a person.
CREATE TABLE photos (
  person_id    TEXT PRIMARY KEY REFERENCES people(id) ON DELETE CASCADE,
  mime         TEXT NOT NULL CHECK (mime IN ('image/jpeg', 'image/png', 'image/webp')),
  bytes        INTEGER NOT NULL CHECK (bytes BETWEEN 1 AND 307200),
  status       TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'refused')),
  uploaded_at  INTEGER NOT NULL,
  decided_at   INTEGER
) WITHOUT ROWID;
CREATE INDEX photos_status ON photos(status);
