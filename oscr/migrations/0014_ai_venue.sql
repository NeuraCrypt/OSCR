-- Where an arXiv paper was published (2026-12-13, phase 2 of the AI and computer science harvester,
-- oscr/aipaper.py). One row per paper read from arXiv, keyed like the article. `venue`: the short name
-- ("NeurIPS", "TMLR") or the journal's name; `kind`: conference | journal | ''; `status`: published (the
-- journal reference, Crossref or DBLP), accepted or workshop (the authors' comments only), submitted
-- (the comments say so: never shown as the paper's venue); `source`: journal_ref | crossref | dblp |
-- comments | '' (nothing found yet); `evidence`: the words that decided it; `checked_at`: when it was
-- last asked, so the network pass asks again only after aipaper.RECHECK_DAYS.
CREATE TABLE IF NOT EXISTS ai_venue (
    article_id     TEXT PRIMARY KEY,
    venue          TEXT NOT NULL DEFAULT '',
    kind           TEXT NOT NULL DEFAULT '',
    year           INTEGER,
    status         TEXT NOT NULL DEFAULT '' CHECK (status IN ('', 'published', 'accepted', 'workshop', 'submitted')),
    source         TEXT NOT NULL DEFAULT '' CHECK (source IN ('', 'journal_ref', 'crossref', 'dblp', 'comments')),
    evidence       TEXT NOT NULL DEFAULT '',
    published_doi  TEXT NOT NULL DEFAULT '',
    dblp_key       TEXT NOT NULL DEFAULT '',
    checked_at     REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS i_ai_venue_venue ON ai_venue(venue, year);
