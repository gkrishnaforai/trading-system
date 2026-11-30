-- 260_thesis_watches_repair.sql — repair schema drift on the guidance
-- write path.
--
-- thesis_watches.expected_direction was added only in the postgres-dir
-- 019 file — the supabase tree (which run_migrations actually uses)
-- never carried the ALTER, so every driver_commitment → thesis_watch
-- mirror insert failed with UndefinedColumn, and the analyze() error
-- meant sec_filings_processed never landed — the same 8-K re-spent an
-- LLM call on every run forever.
--
-- doc_analyses: dropped by 136, restored by 161 — but 161 failed on
-- every init (JSON ':40' inside a literal parsed as a bindparam until
-- the runner moved to exec_driver_sql). Belt recreate so DBs where
-- 161 already drifted-applied still get the table.

ALTER TABLE thesis_watches
  ADD COLUMN IF NOT EXISTS expected_direction text;

CREATE TABLE IF NOT EXISTS doc_analyses (
    id          bigserial PRIMARY KEY,
    symbol      text NOT NULL,
    url         text,
    title       text,
    thesis      text,
    claims      jsonb,
    dropped     jsonb,
    created_at  timestamptz DEFAULT now()
);
