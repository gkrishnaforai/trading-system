-- 270_sec_stmt_fields.sql — extend canonical statements with the
-- fields the flywheel currently buys from FMP: per-share income legs,
-- margin decomposition, and the cash-flow extras (D&A for EBITDA,
-- SBC for the GAAP-vs-adjusted gap, M&A cash for the organic check,
-- short-term debt for net-debt). All resolved from fact_observations
-- by edgar_resolver under data_source='sec_edgar'.

ALTER TABLE income_statements
  ADD COLUMN IF NOT EXISTS cost_of_revenue BIGINT,
  ADD COLUMN IF NOT EXISTS sga_expense BIGINT,
  ADD COLUMN IF NOT EXISTS eps_diluted NUMERIC(14,4),
  ADD COLUMN IF NOT EXISTS eps_basic NUMERIC(14,4),
  ADD COLUMN IF NOT EXISTS diluted_shares BIGINT;

ALTER TABLE balance_sheets
  ADD COLUMN IF NOT EXISTS short_term_debt BIGINT;

ALTER TABLE cash_flow_statements
  ADD COLUMN IF NOT EXISTS depreciation_and_amortization BIGINT,
  ADD COLUMN IF NOT EXISTS stock_based_compensation BIGINT,
  ADD COLUMN IF NOT EXISTS acquisitions_net BIGINT;
