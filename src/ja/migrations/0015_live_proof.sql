-- Live proof scorecard (Muse Visaly Bit 11): one row per measured run on a
-- real form. Structure and counts only — host (never a URL), system, bit
-- exercised, outcome, field counts, elapsed time, stalls, and one failure
-- category from the fixed taxonomy. No answers, values, prose or notes:
-- there is deliberately no free-text column for them to hide in. The
-- application is a short hash so runs group without the internal id.
CREATE TABLE live_proof_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at TEXT NOT NULL,
    app_ref TEXT NOT NULL DEFAULT '',
    host TEXT NOT NULL DEFAULT '',
    ats TEXT NOT NULL DEFAULT 'unknown',
    feature TEXT NOT NULL DEFAULT 'general',
    failure TEXT NOT NULL DEFAULT '',
    outcome TEXT NOT NULL CHECK (outcome IN ('filled-check', 'left-for-you',
        'route-stop', 'expired', 'error')),
    found INTEGER NOT NULL DEFAULT 0,
    filled INTEGER NOT NULL DEFAULT 0,
    parked INTEGER NOT NULL DEFAULT 0,
    wrong INTEGER NOT NULL DEFAULT 0,
    required_unaccounted INTEGER NOT NULL DEFAULT 0,
    elapsed_s REAL,
    stalls INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX live_proof_runs_recorded ON live_proof_runs(recorded_at);
