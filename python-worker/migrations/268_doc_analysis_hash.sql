-- doc_analyses content-hash dedupe — sha256 of the normalized document
-- body. analyze() checks (symbol, doc_hash) BEFORE the LLM call: the
-- same document re-arriving via any path (manual re-paste, syndicated
-- URL, second filing channel) is a cache hit, not a re-extraction.
-- Rows predating the column stay NULL; the partial unique index
-- tolerates them (old rows simply aren't hash-dedupable).
ALTER TABLE doc_analyses ADD COLUMN IF NOT EXISTS doc_hash TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS doc_analyses_hash_uq
    ON doc_analyses(symbol, doc_hash) WHERE doc_hash IS NOT NULL;
