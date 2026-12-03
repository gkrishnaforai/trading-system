-- 272_capital_lease_obligations.sql — finance + operating lease
-- obligations as their own canonical field. Providers (FMP) fold
-- these into totalDebt when the issuer presents lease lines; keeping
-- the component column preserves the leverage decomposition.

ALTER TABLE balance_sheets
  ADD COLUMN IF NOT EXISTS capital_lease_obligations BIGINT;
