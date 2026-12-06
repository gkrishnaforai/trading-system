-- 289_role_default_capital.sql — per-tier starting-capital preset.
--
-- The create-book form hardcoded 100000 for everyone; the preset
-- belongs in role_limits next to the other caps (256's convention —
-- tuning is an UPDATE, not a deploy). It's a DEFAULT, not a ceiling:
-- a basic user can still type 50k.
ALTER TABLE role_limits
  ADD COLUMN IF NOT EXISTS default_initial_capital NUMERIC;

UPDATE role_limits SET default_initial_capital = CASE role
  WHEN 'basic'      THEN 10000
  WHEN 'advanced'   THEN 100000
  WHEN 'super-user' THEN 500000
  WHEN 'admin'      THEN 1000000
  ELSE default_initial_capital END;
