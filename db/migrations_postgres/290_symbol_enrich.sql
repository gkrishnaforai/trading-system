-- 290_symbol_enrich.sql — daily sweep for bare stocks rows.
--
-- Vivify (user add / admin admit / focus-track) writes the symbol
-- only; name/sector/exchange arrive later. This job fills them from
-- the profile providers so search, cards and scores stop showing
-- bare tickers. Runs after sec-incremental so newly admitted names
-- get dressed on the same morning pass.

INSERT INTO job_definitions (name, label, purpose, kind, cron,
                             enabled, priority)
VALUES ('symbol-enrich',
        'New-symbol enrichment — company info for vivified rows',
        'Daily sweep: stocks rows missing company_name get profile '
        'data from FMP then Yahoo; keeps request-time adds '
        'latency-free',
        'job', '15 6 * * *', true, 40)
ON CONFLICT (name) DO UPDATE SET cron = EXCLUDED.cron,
    enabled = true, updated_at = NOW();
