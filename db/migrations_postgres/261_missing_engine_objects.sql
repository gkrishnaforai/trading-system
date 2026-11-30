-- 261 · Repair objects that exist only in db/migrations_postgres and
-- never made it into this tree: symbol_reviews (015), the full
-- symbol_thesis contract (019 base + 020 delta columns), and the
-- sec-filings schedule (192's UPDATE raced job registration and
-- matched zero rows — the row was seeded later with enabled=false and
-- no cron, so the 8-K extraction never ran and driver_commitments
-- stayed empty forever).

SELECT pg_advisory_xact_lock(715261);

-- symbol_reviews — event-review journal (015). event_review.maybe_review
-- hard-fails every filing without it.
CREATE TABLE IF NOT EXISTS symbol_reviews (
    id          BIGSERIAL PRIMARY KEY,
    symbol      TEXT NOT NULL,
    as_of       TIMESTAMPTZ NOT NULL DEFAULT now(),
    trigger     TEXT NOT NULL,
    verdict     TEXT NOT NULL,
    score       NUMERIC,
    answers     JSONB NOT NULL,
    reasons     JSONB,
    run_id      TEXT
);
CREATE INDEX IF NOT EXISTS symbol_reviews_sym
    ON symbol_reviews(symbol, as_of DESC);

INSERT INTO job_definitions (name, label, cron, enabled)
VALUES ('weekly-review', 'Weekly 5-question review', '0 10 * * 0', true)
ON CONFLICT (name) DO NOTHING;

-- symbol_thesis — 019 base + 020 delta columns. Some deployments carry
-- a minimal stub (symbol/status/status_dir); CREATE IF NOT EXISTS won't
-- upgrade it, so ALTER each column in. All adds are nullable so
-- existing rows survive; thesis_health upserts fill the rest.
CREATE TABLE IF NOT EXISTS symbol_thesis (
    symbol       TEXT PRIMARY KEY,
    archetype    TEXT,
    secondary    TEXT,
    hypotheses   JSONB NOT NULL DEFAULT '[]',
    status       TEXT NOT NULL DEFAULT 'unknown',
    score        NUMERIC,
    prev_status  TEXT,
    status_dir   TEXT,
    hyp_changes  JSONB,
    status_since DATE,
    vetoes       JSONB,
    detail       JSONB,
    as_of        DATE,
    checked_at   TIMESTAMPTZ,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS archetype TEXT;
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS secondary TEXT;
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS hypotheses JSONB DEFAULT '[]';
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'unknown';
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS score NUMERIC;
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS prev_status TEXT;
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS status_dir TEXT;
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS hyp_changes JSONB;
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS status_since DATE;
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS vetoes JSONB;
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS detail JSONB;
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS as_of DATE;
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS checked_at TIMESTAMPTZ;
ALTER TABLE symbol_thesis ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT now();
-- 204's baseline INSERT reads t.as_of NOT NULL-ward — backfill stub rows.
UPDATE symbol_thesis
   SET as_of = COALESCE(as_of, status_since, CURRENT_DATE)
 WHERE as_of IS NULL;

-- doc_analyses — also created by 015/161; belt for deployments where
-- 136 dropped it and the rest never applied.
CREATE TABLE IF NOT EXISTS doc_analyses (
    id          BIGSERIAL PRIMARY KEY,
    symbol      TEXT NOT NULL,
    url         TEXT,
    title       TEXT,
    thesis      TEXT,
    claims      JSONB,
    dropped     JSONB,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS doc_analyses_sym
    ON doc_analyses(symbol, created_at DESC);

-- sec-filings — 192 intended '0 22 * * 1-5' + enabled, but its UPDATE
-- ran before the job row was registered and matched nothing. INSERT
-- here so an absent row gets the schedule outright; the UPDATE guard
-- still refuses to stomp a row an operator scheduled then disabled.
INSERT INTO job_definitions (name, label, cron, enabled, priority, purpose)
VALUES ('sec-filings', '8-K earnings extraction', '0 22 * * 1-5', true, 15,
        'scan 8-K item 2.02 releases; extract driver claims verbatim')
ON CONFLICT (name) DO UPDATE SET
    cron = '0 22 * * 1-5', enabled = true, priority = 15
WHERE job_definitions.cron IS NULL OR job_definitions.cron = '';

-- guidance consumes the claims — re-declare the dependency (192 twin).
UPDATE job_definitions SET
    depends_on = ARRAY['sec-filings'],
    dep_max_age_h = 30
 WHERE name = 'guidance';
