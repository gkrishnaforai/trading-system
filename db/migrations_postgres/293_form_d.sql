-- 293_form_d.sql — Regulation D private-offering ledger.
--
-- Form D is the highest-value structured dataset on EDGAR: every
-- private placement filed within 15 days of first sale, as clean XML
-- — issuer, industry group, offering/sold amounts, investor count,
-- related persons (officers + directors = the VC board-seat tell).
-- Private filers have no ticker, so 'symbol' downstream carries
-- 'D:{cik}' — unmistakably private, never collides with tickers.

CREATE TABLE IF NOT EXISTS form_d_offerings (
  id                bigserial PRIMARY KEY,
  cik               text        NOT NULL,
  accn              text        NOT NULL,
  issuer_name       text        NOT NULL,
  entity_type       text,
  industry_group    text,                  -- 'Technology', 'Pooled Investment Fund', ...
  is_pooled_fund    boolean     NOT NULL DEFAULT false,
  is_amendment      boolean     NOT NULL DEFAULT false,
  offering_amount   numeric,
  amount_sold       numeric,
  amount_remaining  numeric,
  investor_count    integer,
  revenue_range     text,
  city              text,
  state_or_country  text,
  year_of_inc       text,
  persons           jsonb,                 -- [{name, relationships[]}]
  filing_date       date,
  filed_at          timestamptz,
  created_at        timestamptz NOT NULL DEFAULT now(),
  UNIQUE (accn)
);
CREATE INDEX IF NOT EXISTS form_d_date_idx
  ON form_d_offerings (filing_date DESC);
CREATE INDEX IF NOT EXISTS form_d_industry_idx
  ON form_d_offerings (industry_group, filing_date DESC);
CREATE INDEX IF NOT EXISTS form_d_geo_idx
  ON form_d_offerings (state_or_country, filing_date DESC);
CREATE INDEX IF NOT EXISTS form_d_sold_idx
  ON form_d_offerings (amount_sold DESC NULLS LAST);

-- daily poll of the getcurrent feed — zero LLM, pure XML
INSERT INTO job_definitions (name, label, purpose, kind, cron,
                             enabled, priority)
VALUES ('formd-scan',
        'Form D scan — Reg D private offerings from EDGAR',
        'Polls the getcurrent atom feed for new D/D-A filings, parses'
        ' the structured XML (issuer, industry, amounts, persons)'
        ' into form_d_offerings, and alerts — the private-side'
        ' funding radar',
        'job', '30 7 * * *', true, 45)
ON CONFLICT (name) DO UPDATE SET cron = EXCLUDED.cron,
    enabled = true, updated_at = NOW();
