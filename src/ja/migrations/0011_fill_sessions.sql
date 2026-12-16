-- Resumable fill sessions (Muse Visaly Bit 1): one durable record per application
-- whose form is being filled, so a login completed minutes or days later, a closed
-- browser or a restarted app never loses the thread. Prepared answers are the
-- candidate's own form answers (already kept with the application), never a
-- password, code or credential of any kind.
CREATE TABLE fill_sessions (
    app_id TEXT PRIMARY KEY,
    state TEXT NOT NULL CHECK (state IN ('ready', 'filling', 'waiting-login',
        'waiting-user', 'verifying', 'done', 'parked', 'expired')),
    gate_kind TEXT,
    reason TEXT,
    url TEXT NOT NULL,
    host TEXT NOT NULL DEFAULT '',
    portal TEXT NOT NULL DEFAULT '',
    answers_json TEXT NOT NULL DEFAULT '{}',
    filled_json TEXT NOT NULL DEFAULT '[]',
    parked_json TEXT NOT NULL DEFAULT '[]',
    step TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    notified_at TEXT,
    claim_token TEXT,
    claim_until TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX fill_sessions_waiting ON fill_sessions(state, host, created_at);
