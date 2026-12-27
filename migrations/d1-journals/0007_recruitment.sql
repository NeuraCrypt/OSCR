-- The recruitment of reviewers runs by itself once an editor accepts someone (the owner's request of
-- 2026-12-27): a reviewer asks for their next paper from their account, and the server chooses it
-- (journals/worker/pool.ts). An editor still accepts each person, closes each review and signs each report.
--
-- Which way a dossier goes:
--   authors    a paper its authors submitted, or that an editor opened: the authors answer first (14 days)
--   registry   a published paper the registry knows, chosen because it can be judged without its authors
--              (`oscr journals pick`): open for review at once; its authors may answer until the editor closes it
--   training   a paper every new reviewer trains on: never decided, never published
ALTER TABLE dossiers ADD COLUMN route TEXT NOT NULL DEFAULT 'authors' CHECK (route IN ('authors', 'registry', 'training'));
-- The title and the code's main language, out of the body (up to 600 KB): a list or a choice never reads bodies.
ALTER TABLE dossiers ADD COLUMN title TEXT NOT NULL DEFAULT '';
ALTER TABLE dossiers ADD COLUMN language TEXT NOT NULL DEFAULT '';
UPDATE dossiers SET title = COALESCE(json_extract(body, '$.paper.title'), ''), language = COALESCE(json_extract(body, '$.profile.language'), '');
CREATE INDEX dossiers_route ON dossiers (route, status);

-- Who wrote each paper, by ORCID iD: "my papers", and never an author as a reviewer, without reading a body.
CREATE TABLE dossier_authors (
  orcid       TEXT NOT NULL,
  dossier_id  INTEGER NOT NULL REFERENCES dossiers(id) ON DELETE CASCADE,
  PRIMARY KEY (orcid, dossier_id)
) WITHOUT ROWID;
CREATE INDEX dossier_authors_dossier ON dossier_authors (dossier_id);
INSERT OR IGNORE INTO dossier_authors (orcid, dossier_id)
  SELECT o.value, d.id FROM dossiers d, json_each(d.body, '$.paper.authors_orcid') o WHERE o.value IS NOT NULL;

-- A reviewer gave a paper back (a conflict of interest, a language they do not read, no time): the paper goes
-- to someone else, and never comes back to them.
CREATE TABLE released (
  dossier_id  INTEGER NOT NULL REFERENCES dossiers(id) ON DELETE CASCADE,
  person_id   TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  reason      TEXT NOT NULL CHECK (reason IN ('conflict', 'skills', 'time')),
  at          INTEGER NOT NULL,
  PRIMARY KEY (person_id, dossier_id)
) WITHOUT ROWID;

-- The programming languages a candidate reads (JSON array of names), so that they get papers they can judge.
ALTER TABLE applications ADD COLUMN languages TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(languages) AND length(languages) <= 200);
-- An address given for one message only, the editors' decision, then blanked. Asked only while the journals
-- can send email (mail.ts mailReady).
ALTER TABLE applications ADD COLUMN email TEXT NOT NULL DEFAULT '' CHECK (length(email) <= 254);
