-- signal_readiness: audit journal for SignalReadinessValidator.check_readiness.
-- Table was only ever defined in the sqlite migration tree; the writer used
-- sqlite INSERT OR REPLACE syntax and silently failed on postgres.

CREATE TABLE IF NOT EXISTS signal_readiness (
    readiness_id          TEXT PRIMARY KEY,
    symbol                TEXT NOT NULL,
    signal_type           TEXT NOT NULL,
    readiness_status      TEXT NOT NULL,
    required_indicators   JSONB,
    available_indicators  JSONB,
    missing_indicators    JSONB,
    data_quality_score    DOUBLE PRECISION,
    validation_report_id  TEXT,
    readiness_timestamp   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    readiness_reason      TEXT,
    recommendations       JSONB
);

CREATE INDEX IF NOT EXISTS idx_signal_readiness_symbol
    ON signal_readiness (symbol, readiness_timestamp DESC);
