-- 259_filing_extractions.sql — Phase 0 of the intelligence brain.
--
-- The canonical extraction contract + the filing-diff ledger.
--
--   filing_extractions  every grounded claim/fact the brain knows —
--                       one row per extraction, full provenance
--                       (accession + section + verbatim span + source
--                       hash). Point-in-time: first_observed_at is when
--                       WE saw it. Backtests must filter on that, not
--                       filing_date — a backfilled filing is not
--                       retroactive knowledge.
--   thesis_events       the "what changed" ledger — deterministic diffs
--                       between a filing and its predecessor of the same
--                       form (new claim, dropped claim, direction flip).
--                       Pure SQL over extractions — never an LLM.
--
-- normalized_claim is the diff key: a stable snake_case subject slug
-- (customer_concentration, supply_constraints, pricing_power...) the
-- extractor emits per claim. v1 rows backfill with NULL — provenance
-- complete but not diff-able; v2+ filings diff going forward.

CREATE TABLE IF NOT EXISTS filing_extractions (
  id                   bigserial PRIMARY KEY,
  cik                  text NOT NULL,           -- stable company identity
  symbol               text,
  accession_number     text NOT NULL,
  filing_type          text,                    -- 10-Q | 10-K | 8-K | ...
  filing_date          date,
  report_period        date,
  section              text,                    -- mda | risk_factors | ...
  source_span          text,                    -- verbatim grounded quote
  claim_type           text NOT NULL,
  raw_claim            text NOT NULL,
  normalized_claim     text,                    -- subject slug = diff key
  reported_or_derived  text NOT NULL DEFAULT 'reported',
  confidence           numeric,
  metric               text,
  value                numeric,
  prior_value          numeric,
  period               text,
  direction            text,                    -- positive|negative|mixed
  extraction_version   text NOT NULL,
  source_hash          text,                    -- sha256 of source text
  first_observed_at    timestamptz NOT NULL DEFAULT now(),
  effective_period     date,                    -- period the claim is ABOUT
  claim_id             text,                    -- → narrative_claims
  created_at           timestamptz DEFAULT now()
);
-- same claim text + type in the same filing/section = same extraction
CREATE UNIQUE INDEX IF NOT EXISTS filing_extractions_uidx
  ON filing_extractions (accession_number, section, claim_type,
                         md5(raw_claim));
CREATE INDEX IF NOT EXISTS filing_extractions_cik_idx
  ON filing_extractions (cik, filing_type, filing_date DESC);
CREATE INDEX IF NOT EXISTS filing_extractions_topic_idx
  ON filing_extractions (cik, section, normalized_claim)
  WHERE normalized_claim IS NOT NULL;
CREATE INDEX IF NOT EXISTS filing_extractions_accn_idx
  ON filing_extractions (accession_number);

CREATE TABLE IF NOT EXISTS thesis_events (
  id                     bigserial PRIMARY KEY,
  cik                    text NOT NULL,
  symbol                 text,
  accession_number       text NOT NULL,       -- the new filing
  prior_accession_number text,                -- what it diffs against
  filing_type            text,
  section                text,
  event_type             text NOT NULL,       -- new_claim|dropped_claim|
                                            -- direction_flip
  normalized_claim       text NOT NULL,       -- the subject that changed
  direction              text,                -- of the new claim
  prior_direction        text,
  summary                text,
  new_extraction_id      bigint,
  prior_extraction_id    bigint,
  detected_at            timestamptz DEFAULT now(),
  UNIQUE (accession_number, section, normalized_claim, event_type)
);
CREATE INDEX IF NOT EXISTS thesis_events_cik_idx
  ON thesis_events (cik, detected_at DESC);
CREATE INDEX IF NOT EXISTS thesis_events_symbol_idx
  ON thesis_events (symbol, detected_at DESC);

-- diff resume cursor lives on the extraction journal row
ALTER TABLE filing_narratives
  ADD COLUMN IF NOT EXISTS diffed_at timestamptz;

-- backfill: existing claim_evidence rows become extractions so the
-- provenance record is continuous. normalized_claim stays NULL —
-- v1 extractions had no topic; they anchor history but never diff.
INSERT INTO filing_extractions (cik, symbol, accession_number,
  filing_type, filing_date, report_period, section, source_span,
  claim_type, raw_claim, reported_or_derived, confidence, direction,
  extraction_version, source_hash, effective_period, claim_id,
  first_observed_at)
SELECT fn.cik, ce.symbol, ce.accession_number,
       fn.form, coalesce(ef.filing_date, fn.filing_date),
       coalesce(ef.report_period, fn.report_period),
       ce.section, ce.quote,
       coalesce(nc.claim_type, 'reported_fact'),
       coalesce(nc.claim, ce.quote, ''),
       'reported', nc.evidence_confidence, nc.direction,
       coalesce(ce.parser_version, 'legacy'), md5(coalesce(ce.quote,'')),
       coalesce(ef.report_period, fn.report_period), ce.claim_id,
       coalesce(ce.created_at, now())
FROM claim_evidence ce
JOIN filing_narratives fn ON fn.accession_number = ce.accession_number
LEFT JOIN edgar_filings ef ON ef.accession_number = ce.accession_number
LEFT JOIN LATERAL (
  SELECT n.claim, n.claim_type, n.direction, n.evidence_confidence
  FROM narrative_claims n WHERE n.claim_id = ce.claim_id
  ORDER BY n.version DESC LIMIT 1) nc ON true
ON CONFLICT DO NOTHING;

INSERT INTO job_definitions (name, label, purpose, kind, cron,
                             enabled, priority)
VALUES ('filing-diff',
        'Filing diff → thesis events',
        'Brain P0 — deterministic new/dropped/flipped claim diffs '
        'between a filing and its predecessor (2x/wk, post-narrative)',
        'job', '30 2 * * 2,5', true, 67)
ON CONFLICT (name) DO UPDATE SET cron = EXCLUDED.cron,
                                 enabled = EXCLUDED.enabled;
