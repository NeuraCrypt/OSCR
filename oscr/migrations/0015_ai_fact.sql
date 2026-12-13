-- What the registry says of an AI paper's code (2026-12-13, phase 6 of the AI and computer science
-- harvester, oscr/aifacts.py). One row per arXiv paper. `promise`: the paper's own sentence promising its
-- code ('' when it promises nothing); `promise_state`: delivered | empty | dead | missing ('' without a
-- promise); `days_to_code`: from the first arXiv version (`v1_date`) to the creation of the code
-- repository (`repo_created`, GitHub), negative when the repository came first; `days_to_last_commit`: to
-- its latest commit. `repro`: the eight reproducibility facts of the code repository (JSON of booleans,
-- aifacts.REPRO_KEYS), `repro_score` how many hold (NULL without a living repository). `hf_models`, `hf_datasets`: how many Hugging Face models and datasets cite the paper
-- (the tag arxiv:<id>), with the 20 most downloaded names (JSON); `hf_checked_at`: when Hugging Face was
-- last asked (NULL: never).
CREATE TABLE IF NOT EXISTS ai_fact (
    article_id           TEXT PRIMARY KEY,
    promise              TEXT NOT NULL DEFAULT '',
    promise_state        TEXT NOT NULL DEFAULT '' CHECK (promise_state IN ('', 'delivered', 'empty', 'dead', 'missing')),
    v1_date              TEXT NOT NULL DEFAULT '',
    repo                 TEXT NOT NULL DEFAULT '',
    repo_created         TEXT NOT NULL DEFAULT '',
    days_to_code         INTEGER,
    last_commit          TEXT NOT NULL DEFAULT '',
    days_to_last_commit  INTEGER,
    repro                TEXT NOT NULL DEFAULT '{}',
    repro_score          INTEGER,
    hf_models            INTEGER,
    hf_model_names       TEXT NOT NULL DEFAULT '[]',
    hf_datasets          INTEGER,
    hf_dataset_names     TEXT NOT NULL DEFAULT '[]',
    hf_checked_at        REAL,
    computed_at          REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS i_ai_fact_promise ON ai_fact(promise_state);
