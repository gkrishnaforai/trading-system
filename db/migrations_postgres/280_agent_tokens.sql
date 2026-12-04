-- 280 — agents.max_tokens: per-call completion cap (admin sets the
-- ceiling; engine passes it to litellm as max_tokens). NULL → the
-- engine's default cap applies.
ALTER TABLE agents ADD COLUMN IF NOT EXISTS max_tokens int;
