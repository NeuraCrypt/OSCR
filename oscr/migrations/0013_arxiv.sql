-- arXiv papers (2026-12-13, the AI and computer science harvester, oscr/sources/arxiv.py): what arXiv's
-- metadata says of a paper beyond the `article` row. One row per paper read from arXiv, keyed like the
-- article (doi:10.48550/arxiv.<id>). `version`: the latest version read; `versions`: JSON
-- [{v, date, size}] (the date a version appeared: the code added in v2 is dated by it); `categories`:
-- JSON, the primary first; `comments` (where "Accepted at NeurIPS 2025" is written), `journal_ref` and
-- `published_doi` (the published version, when the authors gave it); `read_via`: how the full text was
-- read ('html' the web page, 'latex' the source, 'none' nothing readable). The metadata is CC0.
CREATE TABLE IF NOT EXISTS arxiv_record (
    article_id        TEXT PRIMARY KEY,
    arxiv_id          TEXT NOT NULL,
    version           INTEGER NOT NULL DEFAULT 1,
    categories        TEXT NOT NULL DEFAULT '[]',
    primary_category  TEXT NOT NULL DEFAULT '',
    created           TEXT NOT NULL DEFAULT '',
    updated           TEXT NOT NULL DEFAULT '',
    versions          TEXT NOT NULL DEFAULT '[]',
    comments          TEXT NOT NULL DEFAULT '',
    journal_ref       TEXT NOT NULL DEFAULT '',
    published_doi     TEXT NOT NULL DEFAULT '',
    license_url       TEXT NOT NULL DEFAULT '',
    abstract          TEXT NOT NULL DEFAULT '',
    datestamp         TEXT NOT NULL DEFAULT '',
    read_via          TEXT NOT NULL DEFAULT 'none' CHECK (read_via IN ('html', 'latex', 'none')),
    fetched_at        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS i_arxiv_record_id ON arxiv_record(arxiv_id);
CREATE INDEX IF NOT EXISTS i_arxiv_record_category ON arxiv_record(primary_category);
