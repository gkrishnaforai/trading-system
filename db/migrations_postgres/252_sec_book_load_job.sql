-- SEC history loader — nightly catch-up pass that runs the full
-- EDGAR chain over the tracked universe (book ∪ watchlist ∪
-- promoted) in dependency order. Windowed ~1 year by default via
-- MP_EDGAR_LOOKBACK_DAYS / MP_EDGAR_FACTS_DAYS / MP_EDGAR_QUARTERS.
-- Resumable: ingest_state + dedup mean a killed run continues on
-- the next tick, so the initial bulk load can span multiple nights.

INSERT INTO job_definitions (name, label, purpose, kind, cron,
                             enabled, priority)
VALUES ('sec-book-load',
        'SEC history load — full EDGAR chain over book',
        'Filings-scan → facts-backfill → resolve → health → '
        'narrative for every tracked symbol, ~1yr window, resumable',
        'job', '15 3 * * *', true, 50)
ON CONFLICT (name) DO UPDATE SET cron = EXCLUDED.cron,
    enabled = true, updated_at = NOW();
