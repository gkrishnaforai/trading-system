-- 294_persona.sql — the Stage-2 persona layer (Phase 4).
--
-- Claims/triggers stay neutral; subscriber_products describes what
-- a user SELLS and which plays they run, and persona_alerts is the
-- translated output — trigger + play + outreach angle grounded in
-- the verbatim quote. One row per (trigger, product) — idempotent
-- like everything beneath it.

CREATE TABLE IF NOT EXISTS subscriber_products (
  id            bigserial PRIMARY KEY,
  user_id       text        NOT NULL,
  vertical      text        NOT NULL,      -- recruiting|saas|...
  product_desc  text        NOT NULL,      -- what the user sells
  play_types    text[]      NOT NULL DEFAULT '{acquisition}',
  active        boolean     NOT NULL DEFAULT true,
  created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS subscriber_products_user_idx
  ON subscriber_products (user_id) WHERE active;

CREATE TABLE IF NOT EXISTS persona_alerts (
  id            bigserial PRIMARY KEY,
  product_id    bigint      NOT NULL
                REFERENCES subscriber_products(id),
  trigger_id    bigint      NOT NULL
                REFERENCES signal_triggers(id),
  play_type     text        NOT NULL,      -- acquisition|sourcing
  angle         text        NOT NULL,      -- the outreach angle
  quote         text,                      -- verbatim evidence cited
  person_name   text,                      -- leadership triggers
  person_title  text,
  model         text,
  created_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (trigger_id, product_id)
);
CREATE INDEX IF NOT EXISTS persona_alerts_product_idx
  ON persona_alerts (product_id, created_at DESC);
CREATE INDEX IF NOT EXISTS persona_alerts_trigger_idx
  ON persona_alerts (trigger_id);

INSERT INTO job_definitions (name, label, purpose, kind, cron,
                             enabled, priority)
VALUES ('persona-scan',
        'Persona translator — triggers x subscriber products',
        'Joins fresh signal_triggers to active subscriber_products'
        ' via the deterministic category-to-play map, then one LLM'
        ' call per pair writes the outreach angle (verbatim-quote'
        ' grounded) into persona_alerts',
        'job', '15 8 * * *', true, 46)
ON CONFLICT (name) DO UPDATE SET cron = EXCLUDED.cron,
    enabled = true, updated_at = NOW();
