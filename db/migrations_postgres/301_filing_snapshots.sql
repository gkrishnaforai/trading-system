-- 301_filing_snapshots.sql — the deterministic 2-minute filing brief
-- + the earnings-day SEC watch job.
--
-- filing_snapshots: one row per accession — the composed brief
-- (headline + sections jsonb) built by signals/filing_snapshot.py.
-- Idempotent on accn; a filing is briefed exactly once.

CREATE TABLE IF NOT EXISTS filing_snapshots (
  id            serial PRIMARY KEY,
  symbol        text        NOT NULL,
  accn          text        NOT NULL,             -- accession number (dedupe key)
  form          text        NOT NULL,
  filing_date   date,
  report_period date,
  brief         jsonb       NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (accn)
);
CREATE INDEX IF NOT EXISTS filing_snapshots_symbol_idx
  ON filing_snapshots (symbol, filing_date DESC);

-- Earnings-day watch — every 30 min during US market + after-hours
-- windows on weekdays: for symbols reporting today (or whose
-- provider date hasn't rolled, ±2d), poll EDGAR submissions and run
-- the fresh chain (facts -> resolve -> health -> snapshot) on
-- arrivals. The calendar IS the schedule — a print at 5pm ET gets
-- its 8-K/10-Q pulled within ~30 min of acceptance instead of the
-- next nightly pass.
INSERT INTO job_definitions (name, label, purpose, kind, cron,
                             enabled, priority)
VALUES ('sec-earnings-watch',
        'Earnings-day SEC watch',
        'On earnings day (+2d lag window) poll EDGAR every 30m during '
        'US hours for tracked reporters; new 8-K/10-Q triggers the '
        'fresh chain + a deterministic filing brief',
        'job', '*/30 13-23 * * 1-5', true, 52)
ON CONFLICT (name) DO UPDATE SET cron = EXCLUDED.cron,
    enabled = true, updated_at = NOW();
