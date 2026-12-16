-- Active learning (Muse Visaly Bit 16): a wording lesson the candidate
-- confirmed by answering the parked question. Provenance 'candidate' is
-- local only and never exported in a structure pack.
CREATE TABLE structure_learning_new (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('question_kind', 'kit_driver', 'host_trait')),
    host TEXT NOT NULL DEFAULT '',
    ats TEXT NOT NULL DEFAULT '',
    fingerprint TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    control_kind TEXT NOT NULL DEFAULT '',
    driver_json TEXT NOT NULL DEFAULT '',
    provenance TEXT NOT NULL CHECK (provenance IN ('own', 'imported', 'candidate')),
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
INSERT INTO structure_learning_new SELECT * FROM structure_learning;
DROP TABLE structure_learning;
ALTER TABLE structure_learning_new RENAME TO structure_learning;
CREATE INDEX structure_learning_lookup
    ON structure_learning(kind, fingerprint, host);
CREATE INDEX structure_learning_host ON structure_learning(host);
