CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS incidents (
    id                SERIAL PRIMARY KEY,
    fingerprint       TEXT NOT NULL,
    alertname         TEXT NOT NULL,
    service           TEXT NOT NULL,
    namespace         TEXT NOT NULL,
    severity          TEXT NOT NULL,
    -- investigating, awaiting_approval, remediating, resolved, rejected, failed
    status            TEXT NOT NULL DEFAULT 'investigating',
    alert             JSONB NOT NULL,
    triage            JSONB,
    rca               JSONB,
    approval          JSONB,
    remediation       JSONB,
    verification      JSONB,
    postmortem        TEXT,
    thread_id         TEXT,
    error             TEXT,
    provider          TEXT NOT NULL,
    model             TEXT NOT NULL,
    iterations        INT NOT NULL DEFAULT 0,
    prompt_tokens     INT NOT NULL DEFAULT 0,
    completion_tokens INT NOT NULL DEFAULT 0,
    cost_usd          NUMERIC(10, 6) NOT NULL DEFAULT 0,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    rca_at            TIMESTAMPTZ,
    resolved_at       TIMESTAMPTZ
);

-- Upgrade an existing Phase 2 database without losing data.
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS triage JSONB;
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS approval JSONB;
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS remediation JSONB;
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS verification JSONB;
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS postmortem TEXT;
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS thread_id TEXT;
ALTER TABLE incidents ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ;

-- Deduplication: at most one open incident per (alertname, service).
DROP INDEX IF EXISTS one_open_incident_per_fingerprint;
CREATE UNIQUE INDEX one_open_incident_per_fingerprint
    ON incidents (fingerprint)
    WHERE status NOT IN ('resolved', 'failed', 'rejected');

CREATE TABLE IF NOT EXISTS tool_calls (
    id          SERIAL PRIMARY KEY,
    incident_id INT NOT NULL REFERENCES incidents (id) ON DELETE CASCADE,
    step        INT NOT NULL,
    tool        TEXT NOT NULL,
    args        JSONB NOT NULL,
    output      TEXT NOT NULL,
    duration_ms INT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS tool_calls_by_incident ON tool_calls (incident_id, step);

-- Runbook chunks embedded with nomic-embed-text (768 dims).
CREATE TABLE IF NOT EXISTS runbook_chunks (
    id         SERIAL PRIMARY KEY,
    source     TEXT NOT NULL,
    heading    TEXT NOT NULL,
    content    TEXT NOT NULL,
    embedding  vector(768) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Past resolved incidents for similarity search.
CREATE TABLE IF NOT EXISTS past_incidents (
    incident_id  INT PRIMARY KEY REFERENCES incidents (id) ON DELETE CASCADE,
    service      TEXT NOT NULL,
    alertname    TEXT NOT NULL,
    category     TEXT NOT NULL,
    summary      TEXT NOT NULL,
    root_cause   TEXT NOT NULL,
    action_taken TEXT NOT NULL,
    embedding    vector(768) NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
