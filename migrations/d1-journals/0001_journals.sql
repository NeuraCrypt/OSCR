-- OSCR Journals' own database (`oscr_journals`), separate from the registry's (plan of 2026-12-14:
-- its own application, its own subdomain, its own database). No email address in any table: people
-- sign in with ORCID only (scope openid), and every free text is masked for addresses before it is kept.

-- People: anyone who signed in. Their role grows with the review's own steps (candidate, reviewer, alumni);
-- the editors are named by the Worker's EDITOR_ORCIDS setting, never by a row.
CREATE TABLE people (
    id            TEXT PRIMARY KEY,                       -- random, never shown
    orcid         TEXT NOT NULL UNIQUE,                   -- 0000-0000-0000-000X
    display_name  TEXT NOT NULL DEFAULT '' CHECK (length(display_name) <= 100),
    role          TEXT NOT NULL DEFAULT 'none' CHECK (role IN ('none', 'candidate', 'reviewer', 'alumni')),
    cohort        TEXT REFERENCES cohorts(id),
    term_ends     INTEGER,                                -- a reviewer's 6-month term
    public        INTEGER NOT NULL DEFAULT 0 CHECK (public IN (0, 1)),  -- listed on the Team page, by consent
    created_at    INTEGER NOT NULL
) WITHOUT ROWID;

CREATE TABLE sessions (
    id_hash          TEXT PRIMARY KEY,                    -- hex SHA-256 of the cookie's id
    user_id          TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    created_at       INTEGER NOT NULL,
    expires_at       INTEGER NOT NULL,
    last_seen_at     INTEGER NOT NULL,
    user_agent_hint  TEXT NOT NULL DEFAULT '' CHECK (length(user_agent_hint) <= 40)
) WITHOUT ROWID;
CREATE INDEX sessions_user ON sessions (user_id, expires_at);

-- Cohorts ("promotions"), named after long-dead pioneers of science.
CREATE TABLE cohorts (
    id          TEXT PRIMARY KEY CHECK (id GLOB '[a-z0-9-]*' AND length(id) BETWEEN 2 AND 40),
    name        TEXT NOT NULL CHECK (length(name) BETWEEN 2 AND 100),
    opens_at    INTEGER NOT NULL,
    created_at  INTEGER NOT NULL
) WITHOUT ROWID;

-- Applications to review: long on purpose (the owner's decision: open to all, but copious).
CREATE TABLE applications (
    person_id    TEXT PRIMARY KEY REFERENCES people(id) ON DELETE CASCADE,
    answers      TEXT NOT NULL CHECK (json_valid(answers) AND length(answers) <= 40000),
    sponsor      TEXT NOT NULL DEFAULT '',                -- an optional sponsor's ORCID iD
    status       TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'declined')),
    submitted_at INTEGER NOT NULL,
    decided_at   INTEGER,
    note         TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 2000)
) WITHOUT ROWID;

-- One paper's dossier, as `oscr findings dossier` wrote it (format oscr-journals-dossier-2), uploaded by
-- an editor. Its life: authors (they answer the facts, 14 days), review, decided, published.
CREATE TABLE dossiers (
    id           INTEGER PRIMARY KEY,
    doi          TEXT NOT NULL CHECK (length(doi) BETWEEN 4 AND 300),
    body         TEXT NOT NULL CHECK (json_valid(body) AND length(body) <= 600000),
    status       TEXT NOT NULL DEFAULT 'authors' CHECK (status IN ('authors', 'review', 'decided', 'published')),
    authors_due  INTEGER NOT NULL,
    created_at   INTEGER NOT NULL
);
CREATE INDEX dossiers_doi ON dossiers (doi);

CREATE TABLE assignments (
    dossier_id   INTEGER NOT NULL REFERENCES dossiers(id) ON DELETE CASCADE,
    person_id    TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    assigned_at  INTEGER NOT NULL,
    due_at       INTEGER NOT NULL,
    PRIMARY KEY (dossier_id, person_id)
) WITHOUT ROWID;
CREATE INDEX assignments_person ON assignments (person_id);

-- A reviewer's answer to one question: written once, never changed (the review's protections).
CREATE TABLE answers (
    dossier_id    INTEGER NOT NULL,
    person_id     TEXT NOT NULL,
    card          TEXT NOT NULL CHECK (length(card) <= 8),
    answer        TEXT NOT NULL CHECK (length(answer) <= 40),
    justification TEXT NOT NULL CHECK (length(justification) <= 8000),
    opened_at     INTEGER,                                -- when the question was first shown, by the server's clock
    recorded_at   INTEGER NOT NULL,
    PRIMARY KEY (dossier_id, person_id, card),
    FOREIGN KEY (dossier_id, person_id) REFERENCES assignments(dossier_id, person_id) ON DELETE CASCADE
) WITHOUT ROWID;

CREATE TABLE opened (
    dossier_id  INTEGER NOT NULL,
    person_id   TEXT NOT NULL,
    card        TEXT NOT NULL CHECK (length(card) <= 8),
    at          INTEGER NOT NULL,
    PRIMARY KEY (dossier_id, person_id, card),
    FOREIGN KEY (dossier_id, person_id) REFERENCES assignments(dossier_id, person_id) ON DELETE CASCADE
) WITHOUT ROWID;

-- "The machine is wrong here", on one fact, with the reviewer's reason.
CREATE TABLE flags (
    dossier_id  INTEGER NOT NULL,
    person_id   TEXT NOT NULL,
    fact        TEXT NOT NULL CHECK (length(fact) <= 8),
    why         TEXT NOT NULL CHECK (length(why) <= 4000),
    at          INTEGER NOT NULL,
    PRIMARY KEY (dossier_id, person_id, fact),
    FOREIGN KEY (dossier_id, person_id) REFERENCES assignments(dossier_id, person_id) ON DELETE CASCADE
) WITHOUT ROWID;

-- A reviewer's signed end of review.
CREATE TABLE reviews (
    dossier_id   INTEGER NOT NULL,
    person_id    TEXT NOT NULL,
    assessment   TEXT NOT NULL CHECK (length(assessment) <= 4000),
    missed       TEXT NOT NULL DEFAULT '' CHECK (length(missed) <= 4000),
    signed_name  TEXT NOT NULL CHECK (length(signed_name) BETWEEN 2 AND 100),
    score        INTEGER,
    coverage     INTEGER,
    finished_at  INTEGER NOT NULL,
    PRIMARY KEY (dossier_id, person_id),
    FOREIGN KEY (dossier_id, person_id) REFERENCES assignments(dossier_id, person_id) ON DELETE CASCADE
) WITHOUT ROWID;

-- The authors' answer to a fact or to the dossier as a whole (fact = ''), before the review.
CREATE TABLE author_replies (
    dossier_id  INTEGER NOT NULL REFERENCES dossiers(id) ON DELETE CASCADE,
    person_id   TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
    fact        TEXT NOT NULL DEFAULT '' CHECK (length(fact) <= 8),
    text        TEXT NOT NULL CHECK (length(text) <= 4000),
    at          INTEGER NOT NULL,
    PRIMARY KEY (dossier_id, person_id, fact)
) WITHOUT ROWID;

-- A published report: the public record. Its body is what the report page shows, frozen at publication.
CREATE TABLE reports (
    id            TEXT PRIMARY KEY CHECK (id GLOB 'OSCR-CR-[0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9]'),
    dossier_id    INTEGER NOT NULL UNIQUE REFERENCES dossiers(id),
    doi           TEXT NOT NULL,
    level         INTEGER NOT NULL CHECK (level IN (1, 2)),
    score         INTEGER,
    body          TEXT NOT NULL CHECK (json_valid(body) AND length(body) <= 200000),
    published_at  INTEGER NOT NULL,
    zenodo_doi    TEXT NOT NULL DEFAULT ''
) WITHOUT ROWID;
CREATE INDEX reports_published ON reports (published_at DESC);
CREATE INDEX reports_doi ON reports (doi);
