-- The scripts' text archive (2026-12-28, oscr/textarchive.py): the text of a file fetched long ago
-- leaves the database for a sealed segment on the external disk, written once a night. `file.archived`
-- names where it is ("<segment>:<sha256>", empty while the text is in the row; the column is made by
-- textarchive.ensure_schema, before the migrations); `text_archive` lists each archived text once.
CREATE TABLE IF NOT EXISTS text_archive (
    sha256     TEXT PRIMARY KEY,
    segment    INTEGER NOT NULL,
    size       INTEGER NOT NULL,
    stored_at  REAL NOT NULL
) WITHOUT ROWID;
-- The files' facts (0012): "has no text" now means neither in the row nor in the archive.
DROP INDEX IF EXISTS file_facts;
CREATE INDEX file_facts ON file(repo, kind, path, language, size, lines, digest, truncated, note, (text IS NULL AND archived = ''));
