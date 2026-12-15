-- 298_alert_classes.sql — the delivery-entitlement axis for alerts.
--
-- Two gates, matching how intent-data seats are sold (per-seat,
-- persona-scoped): the ROLE sets a ceiling (alert_classes in
-- permissions), and the ADMIN can narrow it per user
-- (users.alert_classes — NULL means "inherit the role ceiling").
--
-- Classes (catalog lives in app/access.py ALERT_CLASSES):
--   equity    — public-market signal feed (the existing inbox)
--   recruiting — agencies/exec-search/RPO: exec moves, layoffs,
--                funded-hiring
--   b2b_sales — funded accounts, expansion, new-exec pitch windows
--   investor  — Form D dealflow, fund raises, M&A
--
-- The 'business' seat gets the /alerts surface + the three business
-- classes — a recruiter should NOT see the equities platform.

ALTER TABLE users ADD COLUMN IF NOT EXISTS alert_classes jsonb;

INSERT INTO roles (name, rank, description, permissions) VALUES
  ('business', 15, 'B2B alerts seat — persona-scoped signal feed',
   '{"surfaces": ["alerts"],
     "notifications": {"alerts": true},
     "alert_classes": ["recruiting", "b2b_sales", "investor"]}'::jsonb)
ON CONFLICT (name) DO NOTHING;

-- Seed the ceiling on existing roles: equity users keep their feed;
-- admin sees everything (they operate the pipeline).
UPDATE roles SET permissions =
  COALESCE(permissions, '{}'::jsonb)
  || '{"alert_classes": ["equity"]}'::jsonb
WHERE name IN ('basic', 'advanced', 'super-user')
  AND NOT (COALESCE(permissions, '{}'::jsonb) ? 'alert_classes');

UPDATE roles SET permissions =
  COALESCE(permissions, '{}'::jsonb)
  || '{"alert_classes": ["equity", "recruiting", "b2b_sales",
        "investor"]}'::jsonb
WHERE name = 'admin'
  AND NOT (COALESCE(permissions, '{}'::jsonb) ? 'alert_classes');
