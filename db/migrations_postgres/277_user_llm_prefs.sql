-- user_llm_prefs — per-user model choice + BYOK credentials.
-- mode='platform': user's calls ride the platform key with their
--   model pick (admin override still wins when set).
-- mode='byok': calls pass the user's own api_key/base_url straight
--   through litellm — spend lands on THEIR provider account.
-- One row per user; api_key stored alongside a last-4 hint and
-- never returned by the read API.
CREATE TABLE IF NOT EXISTS user_llm_prefs (
  user_id     uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  mode        text NOT NULL DEFAULT 'platform'
              CHECK (mode IN ('platform','byok')),
  model       text,
  provider    text,
  api_key     text,
  base_url    text,
  key_hint    text,
  enabled     boolean NOT NULL DEFAULT true,
  created_at  timestamptz NOT NULL DEFAULT now(),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  last_used_at timestamptz
);
