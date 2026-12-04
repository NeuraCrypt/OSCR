-- The scripts' text archive (2026-12-04, oscr/textarchive.py): the text of a file fetched long ago
-- leaves the database for a sealed segment on the external disk, written once a night. `archived`
-- names where it is ("<segment>:<sha256>", empty while the text is in the row); `text_archive` lists
-- each archived text once (its SHA-256 and segment), and can be rebuilt from the segments.
ALTER TABLE file ADD COLUMN archived TEXT NOT NULL DEFAULT '';
CREATE TABLE IF NOT EXISTS text_archive (
    sha256     TEXT PRIMARY KEY,
    segment    INTEGER NOT NULL,
    size       INTEGER NOT NULL,
    stored_at  REAL NOT NULL
) WITHOUT ROWID;
