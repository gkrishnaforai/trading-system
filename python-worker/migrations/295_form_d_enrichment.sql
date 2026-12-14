-- 295_form_d_enrichment.sql — capture the free fields the quarterly
-- datasets + primary_doc.xml already carry: phone/address (contact
-- surface), SIC + exemption list + deal types (signal quality),
-- amendment chains (round history), recipients (placement agents).
-- All in the same files we already fetch — no external enrichment
-- spend until this is exhausted.

ALTER TABLE form_d_offerings
  ADD COLUMN IF NOT EXISTS phone          text,
  ADD COLUMN IF NOT EXISTS street1        text,
  ADD COLUMN IF NOT EXISTS street2        text,
  ADD COLUMN IF NOT EXISTS zip_code       text,
  ADD COLUMN IF NOT EXISTS sic_code       text,
  ADD COLUMN IF NOT EXISTS exemptions     text,   -- '06b,3C.1' — 506c = general solicitation
  ADD COLUMN IF NOT EXISTS deal_types     text,   -- 'equity'|'equity,debt'|...
  ADD COLUMN IF NOT EXISTS previous_accn  text,   -- amendment chain → round history
  ADD COLUMN IF NOT EXISTS sale_date      date,   -- first sale — true raise timing
  ADD COLUMN IF NOT EXISTS min_investment numeric,
  ADD COLUMN IF NOT EXISTS recipients     jsonb;  -- [{name, bd}] placement agents

CREATE INDEX IF NOT EXISTS form_d_prev_accn_idx
  ON form_d_offerings (previous_accn) WHERE previous_accn IS NOT NULL;
