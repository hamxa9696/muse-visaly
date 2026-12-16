-- Multi-step & conditional forms (Muse Visaly Bit 7): the step graph for a
-- fill session — steps seen in order, progress, per-step dispositions,
-- branch labels, stale steps after an earlier answer changed, review
-- verdict. Labels and dispositions only, never answers.
ALTER TABLE fill_sessions ADD COLUMN steps_json TEXT NOT NULL DEFAULT '{}';
