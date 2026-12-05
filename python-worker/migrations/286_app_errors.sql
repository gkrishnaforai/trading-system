-- app_errors — the error ledger behind the admin runbook.
-- Modeled on custodian-watch's incidents table: one row per error
-- SIGNATURE (not per occurrence — a repeated failure bumps
-- occurrences instead of flooding the view), first/last_seen, an
-- open/resolved lifecycle, and admin_note = the human-written fix
-- steps that persist across recurrences (the runbook learning loop).
--
-- Kinds:
--   client   — unhandled browser errors + render crashes (reported
--              by the frontend's global reporter / error boundary)
--   api      — the worker's global exception handler journals every
--              5xx it sanitizes (ref column = the id the UI showed)
--   contract — middleware/proxy rejections worth triaging
CREATE TABLE IF NOT EXISTS app_errors (
    id              bigserial PRIMARY KEY,
    signature       text NOT NULL,          -- dedupe key: kind|path|norm
    kind            text NOT NULL,          -- client | api | contract
    ref             text,                   -- short id shown to the user
    page_path       text,                   -- UI route it happened on
    api_path        text,                   -- endpoint that failed
    http_status     int,
    message         text,                   -- friendly copy shown
    detail          jsonb DEFAULT '{}'::jsonb, -- raw error + context
    user_id         text,
    email           text,
    role            text,
    user_agent      text,
    occurrences     int NOT NULL DEFAULT 1,
    first_seen      timestamptz NOT NULL DEFAULT now(),
    last_seen       timestamptz NOT NULL DEFAULT now(),
    resolved_at     timestamptz,
    resolved_by     text,
    resolution_note text,
    admin_note      text,                   -- the runbook: survives
                                            -- resolve — applies next
                                            -- time this signature fires
    UNIQUE (signature)
);
CREATE INDEX IF NOT EXISTS app_errors_open_idx
    ON app_errors (resolved_at, last_seen DESC);
CREATE INDEX IF NOT EXISTS app_errors_seen_idx
    ON app_errors (last_seen DESC);
