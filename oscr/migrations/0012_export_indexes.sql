-- The facts of the scripts without their text (2026-12-13): the nightly export reads each file's
-- facts (its kind, language, size, lines, digest, truncated, note, whether it has a text) for every
-- file, every night. In the table they sit around the text (note and truncated after it), so each
-- read went through the text's pages: 21 GB read to learn a few numbers. This index holds them, the
-- text's presence included, so those reads never touch the text (catalog.script_lots, the counts of
-- catalog_data and paperpage).
CREATE INDEX IF NOT EXISTS file_facts ON file(repo, kind, path, language, size, lines, digest, truncated, note, text IS NULL);

-- The papers in scope (catalog.IN_SCOPE): the export counts and selects them a few dozen times
-- (catalog.figures, catalog.IN_SCOPE_IDS, entities.PAGES_SQL), each time a scan of the whole table,
-- 14 s each. This index holds what those reads use, so each is a scan of the index alone.
CREATE INDEX IF NOT EXISTS article_scope ON article(withdrawn, on_topic, scanned_at, id, status, type, has_fulltext, code_on_request);
