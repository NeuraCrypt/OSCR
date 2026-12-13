-- Papers with Code's frozen links (2026-12-13, phase 7 of the AI and computer science harvester,
-- oscr/pwc.py): the public dataset pwc-archive/links-between-paper-and-code, one row per (arXiv paper,
-- repository), with Papers with Code's own flags, and OSCR's check of the repository today (`state`:
-- '' not checked yet, alive, dead; `checked_at`). `year`: the year of the arXiv id.
CREATE TABLE IF NOT EXISTS pwc_link (
    arxiv_id             TEXT NOT NULL,
    repo                 TEXT NOT NULL,
    url                  TEXT NOT NULL,
    is_official          INTEGER NOT NULL DEFAULT 0,
    mentioned_in_paper   INTEGER NOT NULL DEFAULT 0,
    mentioned_in_github  INTEGER NOT NULL DEFAULT 0,
    framework            TEXT NOT NULL DEFAULT '',
    title                TEXT NOT NULL DEFAULT '',
    year                 INTEGER,
    state                TEXT NOT NULL DEFAULT '' CHECK (state IN ('', 'alive', 'dead')),
    commit_id            TEXT NOT NULL DEFAULT '',
    checked_at           REAL,
    imported_at          REAL NOT NULL,
    PRIMARY KEY (arxiv_id, repo)
);
CREATE INDEX IF NOT EXISTS i_pwc_link_repo ON pwc_link(repo);
CREATE INDEX IF NOT EXISTS i_pwc_link_year ON pwc_link(year, state);
