-- One figure of the reviewed paper on its report (the public site's plan, decision 1 of 2026-12-15): only when
-- the paper is under CC BY or CC0 (never ND, NC or SA), fetched by the Mac (`oscr journals figures`), resized,
-- and kept in Workers KV (binding FILES, key "fig/<report>"). This row holds its credit line and licence; the
-- picture is served at /figures/<report> (journals/worker/figures.ts). One figure a report, at most.
CREATE TABLE figures (
  report_id   TEXT PRIMARY KEY REFERENCES reports(id),
  mime        TEXT NOT NULL CHECK (mime IN ('image/jpeg', 'image/png', 'image/webp')),
  bytes       INTEGER NOT NULL CHECK (bytes BETWEEN 1 AND 716800),
  width       INTEGER NOT NULL CHECK (width BETWEEN 16 AND 2400),
  height      INTEGER NOT NULL CHECK (height BETWEEN 16 AND 2400),
  alt         TEXT NOT NULL CHECK (length(alt) BETWEEN 10 AND 600),
  label       TEXT NOT NULL DEFAULT '' CHECK (length(label) <= 60),
  credit      TEXT NOT NULL CHECK (length(credit) BETWEEN 10 AND 600),
  licence     TEXT NOT NULL CHECK (licence IN ('cc-by', 'cc0')),
  source_url  TEXT NOT NULL CHECK (length(source_url) BETWEEN 10 AND 400),
  added_at    INTEGER NOT NULL
);
