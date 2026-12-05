-- 287_portfolio_default_book.sql — first book = default book.
-- Industry convention (watchlists already carry is_default): the
-- primary book is implicit — add-stock actions target it without
-- asking, and the list orders it first.
ALTER TABLE portfolios
    ADD COLUMN IF NOT EXISTS is_default boolean NOT NULL DEFAULT false;

-- backfill: oldest active book per user becomes default where none
-- has been marked yet
UPDATE portfolios p SET is_default = true
WHERE p.is_active
  AND p.created_at = (
      SELECT MIN(created_at) FROM portfolios q
      WHERE q.user_id = p.user_id AND q.is_active)
  AND NOT EXISTS (
      SELECT 1 FROM portfolios q
      WHERE q.user_id = p.user_id AND q.is_default);

-- one default per user — the flag can only live on a single row
CREATE UNIQUE INDEX IF NOT EXISTS portfolios_one_default_per_user
    ON portfolios(user_id) WHERE is_default;

-- surface the flag through the summary view (OR REPLACE appends the
-- column at the end — existing column order preserved)
CREATE OR REPLACE VIEW portfolio_summary AS
SELECT
  p.id, p.user_id, p.name, p.description, p.portfolio_type,
  p.initial_capital, p.currency, p.is_active, p.created_at, p.updated_at,
  COUNT(ph.id) AS holdings_count,
  COALESCE(SUM(ph.shares_held * ph.average_cost), 0) AS total_invested,
  p.is_default
FROM portfolios p
LEFT JOIN portfolio_holdings ph
  ON p.id = ph.portfolio_id AND ph.status = 'active'
GROUP BY
  p.id, p.user_id, p.name, p.description, p.portfolio_type,
  p.initial_capital, p.currency, p.is_active, p.created_at, p.updated_at,
  p.is_default;
