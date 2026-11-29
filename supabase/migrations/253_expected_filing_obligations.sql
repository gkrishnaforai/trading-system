-- Expected filing obligations ledger + SEC schedule split.
-- Predicts legal filing obligations from fiscal-period math plus
-- filer-status deadlines (Reg S-X / Financial Reporting Manual),
-- reconciles against real filings in edgar_filings, and surfaces
-- pending/loaded/overdue status to the UI. No semicolons inside
-- string literals or comments — the migration runner splits on
-- semicolons naively.

CREATE TABLE IF NOT EXISTS expected_filing_obligations (
  id bigserial primary key,
  symbol text not null,
  cik text not null,
  form_type text not null,               -- 10-K | 10-Q | 20-F | 40-F
  period_start date,
  period_end date not null,
  expected_due_date date not null,
  filer_status text not null default 'unknown',
  calculation_method text not null default 'period-end+deadline',
  confidence text not null default 'medium',   -- high | medium | low
  status text not null default 'expected',     -- expected | filed | overdue | exempt
  accession_number text,
  filed_date date,
  attempts int not null default 0,
  last_checked_at timestamptz,
  note text,
  rule_version int not null default 1,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  UNIQUE (cik, form_type, period_end)
);
CREATE INDEX IF NOT EXISTS ix_efo_symbol_status
  ON expected_filing_obligations (symbol, status, period_end);
CREATE INDEX IF NOT EXISTS ix_efo_due
  ON expected_filing_obligations (status, expected_due_date);

-- The heavy chain moves to weekend nights so it does not contend
-- with the weekday job fleet.
UPDATE job_definitions SET cron = '0 2 * * 6,0', updated_at = now()
  WHERE name = 'sec-book-load' AND cron <> '0 2 * * 6,0';

-- Daily light pass: submissions poll over tracked symbols, reconcile
-- obligations, load only what is new. Enabled immediately since the
-- handler ships in the same worker build as this migration.
INSERT INTO job_definitions (name, label, purpose, kind, cron,
                             enabled, priority)
VALUES ('sec-incremental',
        'SEC incremental — expected-vs-loaded reconcile',
        'Daily submissions poll over tracked symbols: match new '
        'filings to expected obligations, load arrivals, flag overdue',
        'job', '30 5 * * *', true, 50)
ON CONFLICT (name) DO UPDATE SET cron = EXCLUDED.cron,
    enabled = true, updated_at = NOW();
