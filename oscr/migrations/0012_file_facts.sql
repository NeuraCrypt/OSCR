-- The facts of the scripts without their text (2026-12-13): the nightly export reads each file's
-- facts (its kind, language, size, lines, digest, truncated, note, whether it has a text) for every
-- file, every night. In the table they sit around the text (note and truncated after it), so each
-- read went through the text's pages: 21 GB read to learn a few numbers. This index holds them, the
-- text's presence included, so those reads never touch the text (catalog.script_lots, the counts of
-- catalog_data and paperpage).
CREATE INDEX IF NOT EXISTS file_facts ON file(repo, kind, path, language, size, lines, digest, truncated, note, text IS NULL);
