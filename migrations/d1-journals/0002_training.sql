-- Training reviews (plan part 6: a new reviewer does 3 supervised reviews before a real one). A training
-- review may be done on any dossier, even a published one; it never counts in a report, a score or an
-- agreement, and is never public. The editor writes the reviewer a note on it (feedback), shown to them only.
ALTER TABLE assignments ADD COLUMN training INTEGER NOT NULL DEFAULT 0 CHECK (training IN (0, 1));
ALTER TABLE assignments ADD COLUMN feedback TEXT NOT NULL DEFAULT '' CHECK (length(feedback) <= 4000);
ALTER TABLE assignments ADD COLUMN feedback_at INTEGER;
