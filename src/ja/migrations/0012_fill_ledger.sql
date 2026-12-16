-- Completeness accounting (Muse Visaly Bit 2): the reconciled ledger summary
-- for the last step of a fill session — counts by disposition, parked items
-- with reasons, and whether the form may be called filled. Labels and reasons
-- only, never answers.
ALTER TABLE fill_sessions ADD COLUMN ledger_json TEXT NOT NULL DEFAULT '{}';
