-- 299_persona_formd.sql — Form D raises become persona-alertable.
--
-- persona_translate only consumed signal_triggers, so the flagship
-- business signal — "private company just raised, will hire" —
-- produced a feed row but NO outreach angle. form_d_offerings rows
-- aren't signal_triggers, so trigger_id goes nullable + a source
-- discriminator + accn link; dedupe is one angle per offering×product
-- (same shape as trigger dedupe).

ALTER TABLE persona_alerts ALTER COLUMN trigger_id DROP NOT NULL;
ALTER TABLE persona_alerts ADD COLUMN IF NOT EXISTS
  source text NOT NULL DEFAULT 'trigger';
ALTER TABLE persona_alerts ADD COLUMN IF NOT EXISTS
  form_d_accn text;

CREATE UNIQUE INDEX IF NOT EXISTS persona_alerts_formd_uq
  ON persona_alerts (form_d_accn, product_id)
  WHERE form_d_accn IS NOT NULL;

CREATE INDEX IF NOT EXISTS persona_alerts_formd_idx
  ON persona_alerts (form_d_accn) WHERE form_d_accn IS NOT NULL;
