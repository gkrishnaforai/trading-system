-- Open-findings triage — run against the prod DB:
--   docker exec -i <pg-container> psql -U <user> -d <db> < scripts/triage_findings.sql
-- Every section answers one question; paste all output back.

\pset pager off

\echo ''
\echo '===== A. landscape — open findings by validator/rule ====='
-- open = latest report newer than latest resolution (point-in-time
-- semantics; 'suppressed' resolutions hide until reopened)
SELECT f.validator, f.rule,
       count(DISTINCT f.entity_id)  AS entities,
       count(*)                     AS raw_rows,
       max(f.created_at)            AS last_reported
FROM validation_findings f
WHERE NOT EXISTS (
  SELECT 1 FROM (
    SELECT DISTINCT ON (fingerprint) fingerprint, kind, resolved_at
    FROM finding_resolutions ORDER BY fingerprint, resolved_at DESC
  ) s
  WHERE s.fingerprint = f.fingerprint
    AND (s.kind = 'suppressed'
         OR (s.kind IN ('auto','manual')
             AND s.resolved_at >= f.created_at)))
GROUP BY 1, 2
ORDER BY 4 DESC;

\echo ''
\echo '===== B. test-suite — which TEST FILES fail (the ghost-schema map) ====='
SELECT split_part(f.entity_id, '::', 1) AS test_file,
       count(*)                        AS findings,
       min(f.created_at)               AS first_seen,
       max(f.created_at)               AS last_seen
FROM validation_findings f
WHERE f.validator = 'test-suite'
  AND NOT EXISTS (SELECT 1 FROM finding_resolutions r
                  WHERE r.fingerprint = f.fingerprint
                    AND r.resolved_at >= f.created_at)
GROUP BY 1
ORDER BY 2 DESC;

\echo ''
\echo '===== C. service-catalog — planned features missing tables ====='
SELECT DISTINCT f.entity_id AS service_or_table,
       f.detail->>'table'   AS missing_table,
       f.suggested_action
FROM validation_findings f
WHERE f.validator = 'service-catalog'
  AND NOT EXISTS (SELECT 1 FROM finding_resolutions r
                  WHERE r.fingerprint = f.fingerprint
                    AND r.resolved_at >= f.created_at)
ORDER BY 1;

\echo ''
\echo '===== D. golden-company-health — symbols lacking score rows ====='
SELECT DISTINCT f.entity_id AS symbol, f.rule, f.suggested_action
FROM validation_findings f
WHERE f.validator = 'golden-company-health'
  AND NOT EXISTS (SELECT 1 FROM finding_resolutions r
                  WHERE r.fingerprint = f.fingerprint
                    AND r.resolved_at >= f.created_at)
ORDER BY 1;

\echo ''
\echo '===== E. amendment_orphan — REAL ingestion issue; count by filer CIK ====='
SELECT split_part(f.entity_id, '-', 1) AS filer_cik,
       count(*)                        AS orphan_amendments
FROM validation_findings f
WHERE f.validator = 'sec-ingestion'
  AND f.rule = 'amendment_orphan'
  AND NOT EXISTS (SELECT 1 FROM finding_resolutions r
                  WHERE r.fingerprint = f.fingerprint
                    AND r.resolved_at >= f.created_at)
GROUP BY 1
ORDER BY 2 DESC;

\echo ''
\echo '===== F. duplicate_observation — sample rows on the hot entity ====='
SELECT f.entity_id, f.detail, f.created_at
FROM validation_findings f
WHERE f.rule = 'duplicate_observation'
  AND NOT EXISTS (SELECT 1 FROM finding_resolutions r
                  WHERE r.fingerprint = f.fingerprint
                    AND r.resolved_at >= f.created_at)
ORDER BY f.created_at DESC
LIMIT 5;

\echo ''
\echo '===== G. last run per validator — staleness check ====='
SELECT DISTINCT ON (validator) validator, status, outcome,
       findings_n, checks_run, scope_type, started_at
FROM validation_runs
ORDER BY validator, started_at DESC;

\echo ''
\echo '===== H. do the planned-feature tables exist? ====='
SELECT table_name FROM information_schema.tables
WHERE table_name IN (
  'watchlist_items','watchlist_performance','watchlist_alerts',
  'portfolio_signals','market_movers','multi_timeframe_data',
  'llm_generated_reports','analyst_consensus','blog_topics',
  'blog_topic_candidates','alert_subscriptions')
ORDER BY 1;
