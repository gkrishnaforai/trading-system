-- quarter_briefs — grounded AI quarterly summaries. Versioned like
-- every journal: regenerating appends a new version, never
-- overwrites, so the brief history is the audit trail of what the
-- model said when. Every figure in `brief` was postchecked against
-- the input packet — numbers not in the packet landed in
-- dropped_claims, never "fixed" into existence.

CREATE TABLE IF NOT EXISTS quarter_briefs (
    id            BIGSERIAL PRIMARY KEY,
    symbol        TEXT NOT NULL,
    period_end    DATE NOT NULL,
    version       INTEGER NOT NULL,
    brief         JSONB NOT NULL,
    packet_hash   TEXT,
    model         TEXT,
    status        TEXT NOT NULL DEFAULT 'ok',
    dropped_claims JSONB,
    generated_by  TEXT NOT NULL DEFAULT 'ai-quarter-brief',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (symbol, period_end, version)
);

CREATE INDEX IF NOT EXISTS quarter_briefs_symbol_idx
    ON quarter_briefs (symbol, period_end DESC, version DESC);
