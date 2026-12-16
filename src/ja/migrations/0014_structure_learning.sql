-- The learning database (Muse Visaly Bit 9): anonymised form structure only.
-- A wording is kept as a hash, never its words, no answer, candidate value,
-- prose, screenshot or URL is stored. Host only where the lesson is per-site.
CREATE TABLE structure_learning (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('question_kind', 'kit_driver', 'host_trait')),
    host TEXT NOT NULL DEFAULT '',
    ats TEXT NOT NULL DEFAULT '',
    fingerprint TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    control_kind TEXT NOT NULL DEFAULT '',
    driver_json TEXT NOT NULL DEFAULT '',
    provenance TEXT NOT NULL CHECK (provenance IN ('own', 'imported')),
    confidence REAL NOT NULL DEFAULT 0.8,
    ok INTEGER NOT NULL DEFAULT 0,
    failed INTEGER NOT NULL DEFAULT 0,
    local_ok INTEGER NOT NULL DEFAULT 0,
    streak INTEGER NOT NULL DEFAULT 0,
    quarantined INTEGER NOT NULL DEFAULT 0,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    last_verified TEXT
);
CREATE INDEX structure_learning_lookup
    ON structure_learning(kind, fingerprint, host);
CREATE INDEX structure_learning_host ON structure_learning(host);
