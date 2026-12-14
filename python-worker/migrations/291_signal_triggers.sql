-- 291_signal_triggers.sql — deterministic trigger layer over
-- fact_observations + edgar_filings items.
--
-- One row per (symbol, rule, period): presence rules (a restructuring
-- charge reported where none was), delta rules (SG&A/R&D/capex
-- breaches vs the standalone quarter), and form-event rules (8-K item
-- 5.02 leadership changes, NT late-filings). Rows are evidence —
-- alerts fan out via alert_items fingerprinted the same way, so
-- amendments/restated facts never double-fire.

CREATE TABLE IF NOT EXISTS signal_triggers (
  id           bigserial PRIMARY KEY,
  symbol       text        NOT NULL,
  cik          text,
  rule_id      text        NOT NULL,   -- 'restructuring_charge'
  category     text        NOT NULL,   -- COST_REDUCTION|M_AND_A|...
  severity     text        NOT NULL
               CHECK (severity IN ('high','medium','low')),
  period_end   date        NOT NULL,   -- fact period; filing_date for
                                       -- form-event triggers (dedupe)
  accn         text,                   -- accession that carried it
  form_type    text,                   -- '10-Q','8-K','NT 10-Q' — no
                                       -- edgar_filings join needed
  filed_at     timestamptz,            -- when it landed (latency)
  metric       text,                   -- us-gaap tag when fact-driven
  value        numeric,
  prior_value  numeric,
  delta_pct    numeric,                -- signed ratio, not percent
  unit         text,
  evidence     jsonb,                  -- the fact/filing rows that fired
  status       text        NOT NULL DEFAULT 'new',
  created_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (symbol, rule_id, period_end)
);
CREATE INDEX IF NOT EXISTS signal_triggers_sym_idx
  ON signal_triggers (symbol, created_at DESC);
CREATE INDEX IF NOT EXISTS signal_triggers_cat_idx
  ON signal_triggers (category, created_at DESC);
CREATE INDEX IF NOT EXISTS signal_triggers_cik_idx
  ON signal_triggers (cik, period_end DESC);

-- standalone backstop sweep — the incremental SEC job already runs
-- the engine inline on fresh symbols; this catches symbols whose
-- facts landed via other paths (scoped kicks, book-load weekend).
INSERT INTO job_definitions (name, label, purpose, kind, cron,
                             enabled, priority)
VALUES ('trigger-scan',
        'Filing triggers — deterministic event rules over XBRL facts',
        'Presence + delta rules over fact_observations and 8-K items;'
        ' emits alert_items on new fires — the numbers-first alert'
        ' layer ahead of narrative extraction',
        'job', '45 6 * * *', true, 45)
ON CONFLICT (name) DO UPDATE SET cron = EXCLUDED.cron,
    enabled = true, updated_at = NOW();
