-- 262 · Admin-managed LLM configuration + probe journal.
--
-- llm_admin_config: a single-row override layered over env settings.
-- The worker resolves effective LLM config as DB row → env → default,
-- so an admin can rotate a key, swap the model, or cut spend from the
-- board without a redeploy. API keys live here in plaintext (same
-- exposure class as .env on the host) and are MASKED on every read
-- path — the API never returns more than a last-4 hint.
--
-- llm_probe_log: every health probe journaled with the classified
-- failure kind — auth/quota/rate_limit/timeout/network — so the admin
-- surface can distinguish "key expired" from "provider down" and show
-- when the tier last verified.

SELECT pg_advisory_xact_lock(715262);

CREATE TABLE IF NOT EXISTS llm_admin_config (
    id                  SMALLINT PRIMARY KEY DEFAULT 1
                        CHECK (id = 1),          -- single-row table
    enabled             BOOLEAN NOT NULL DEFAULT true,
    model               TEXT,                    -- e.g. gpt-4o-mini,
                                                 -- claude-sonnet-4-5
    openai_api_key      TEXT,
    anthropic_api_key   TEXT,
    litellm_proxy_url   TEXT,
    litellm_master_key  TEXT,
    updated_by          TEXT,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    notes               TEXT
);
INSERT INTO llm_admin_config (id) VALUES (1) ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS llm_probe_log (
    id          BIGSERIAL PRIMARY KEY,
    model       TEXT,
    status      TEXT NOT NULL,     -- up | down | disabled | unconfigured
    error_kind  TEXT,              -- auth | quota | rate_limit | timeout |
                                   -- network | breaker_open | unknown
    error       TEXT,
    latency_ms  INT,
    source      TEXT NOT NULL DEFAULT 'auto',  -- auto | admin | job
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS llm_probe_log_ts
    ON llm_probe_log(created_at DESC);
