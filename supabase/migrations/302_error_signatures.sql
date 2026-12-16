-- 302_error_signatures.sql — the mistake ledger (harness layer).
--
-- One row per error CLASS (job + normalized signature), not per
-- failure — job_runs holds the raw strings; this table answers "has
-- this class failed before, and was it already structurally fixed?"
--
-- status lifecycle:
--   open        — failed, no structural fix recorded
--   remediated  — a fix was recorded (commit/test/rule ref) — if the
--                 signature recurs, status flips back to open and
--                 regressed++ : the "structural fix" wasn't structural
--   ignored     — known noise (transient provider 5xx etc.)
CREATE TABLE IF NOT EXISTS error_signatures (
  signature    text        PRIMARY KEY,
  job          text        NOT NULL,
  error_class  text        NOT NULL,
  sample       text,
  first_seen   timestamptz NOT NULL DEFAULT now(),
  last_seen    timestamptz NOT NULL DEFAULT now(),
  occurrences  int         NOT NULL DEFAULT 1,
  status       text        NOT NULL DEFAULT 'open',
  remediation  text,
  regressed    int         NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS error_signatures_status_idx
  ON error_signatures (status, last_seen DESC);
