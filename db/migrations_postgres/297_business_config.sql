-- 297_business_config.sql — admin-editable engine knobs for the
-- B2B alert surface (signal_triggers, form_d, persona layer).
--
-- Keyed jsonb rows, read live by the engines at run start — an
-- admin disables a noisy rule or raises the Form D alert floor
-- without a deploy. business_cfg.load() merges these over the
-- code defaults so a missing key degrades to code behavior.

CREATE TABLE IF NOT EXISTS business_config (
  key         text        PRIMARY KEY,
  value       jsonb       NOT NULL,
  updated_at  timestamptz NOT NULL DEFAULT now()
);
