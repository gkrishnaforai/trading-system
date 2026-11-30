-- 258_portfolio_currency_default.sql — NULL currency 500'd the v2
-- /portfolios list for anyone who could see the row (admin sees all).
-- Migration 038 added the column nullable + one-time backfill, but
-- the auto-book inserts (symbol_tiers futures/universe books,
-- index_book) never set it. Backfill, default, and ENFORCE — a
-- nullable currency has no meaning anywhere in the system.
UPDATE portfolios SET currency = 'USD' WHERE currency IS NULL;
ALTER TABLE portfolios ALTER COLUMN currency SET DEFAULT 'USD';
ALTER TABLE portfolios ALTER COLUMN currency SET NOT NULL;
