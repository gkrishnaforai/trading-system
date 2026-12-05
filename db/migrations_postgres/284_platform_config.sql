-- 284 · Admin-managed platform config — site URL and future
-- deployment-level knobs.
--
-- platform_config: a single-row override layered over env, same
-- resolution pattern as llm_admin_config (DB row → env → default).
-- The mailer resolves app_url this way so the admin can point
-- verification/reset links at the real domain from /admin without
-- a redeploy or compose edit.

SELECT pg_advisory_xact_lock(715284);

CREATE TABLE IF NOT EXISTS platform_config (
    id          SMALLINT PRIMARY KEY DEFAULT 1
                CHECK (id = 1),              -- single-row table
    app_url     TEXT,                        -- e.g. https://www.equityzoom.io
    updated_by  TEXT,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    notes       TEXT
);
INSERT INTO platform_config (id) VALUES (1) ON CONFLICT (id) DO NOTHING;
