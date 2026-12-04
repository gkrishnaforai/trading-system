-- 279 — crew visibility: which signed-in users can see + execute a
-- crew on /agents. 'admin' (default) = builder surface only;
-- 'all' = every signed-in user; 'users' = the id list.
-- Runs carry the user's id → their BYOK key pays their spend.
ALTER TABLE agent_crews
  ADD COLUMN IF NOT EXISTS visibility text NOT NULL DEFAULT 'admin';
ALTER TABLE agent_crews
  ADD COLUMN IF NOT EXISTS visible_user_ids uuid[] NOT NULL DEFAULT '{}';
