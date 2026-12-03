-- 271_sec_stmt_fields2.sql — second extraction pass for fundamentals
-- health from SEC: capital-return cash legs (buybacks, dividends),
-- true-leverage components (operating leases, NCI, derived
-- total_debt), and per-share detail (basic shares, DPS declared).

ALTER TABLE income_statements
  ADD COLUMN IF NOT EXISTS basic_shares BIGINT,
  ADD COLUMN IF NOT EXISTS dividends_per_share NUMERIC(12,4);

ALTER TABLE balance_sheets
  ADD COLUMN IF NOT EXISTS operating_lease_liability BIGINT,
  ADD COLUMN IF NOT EXISTS minority_interest BIGINT,
  ADD COLUMN IF NOT EXISTS total_debt BIGINT;   -- derived: ltd + st

ALTER TABLE cash_flow_statements
  ADD COLUMN IF NOT EXISTS share_buybacks BIGINT,
  ADD COLUMN IF NOT EXISTS dividends_paid BIGINT;
