-- 265: role permissions as data — surfaces + notification classes
-- per role, edited from /admin/access instead of code edits in
-- middleware/nav/mailer. 'surfaces': ['*'] = unrestricted (admin).
-- The JWT stamps a 'surfaces' claim at login so the edge gate and
-- nav render the same list the DB holds — single source, no drift.
ALTER TABLE roles ADD COLUMN IF NOT EXISTS permissions jsonb
    DEFAULT '{"surfaces": [], "notifications": {}}';

UPDATE roles SET permissions =
    '{"surfaces": ["portfolio-equity", "equity", "calendar"],
       "notifications": {"digest": true, "alerts": true}}'
    WHERE name = 'basic';

UPDATE roles SET permissions =
    '{"surfaces": ["portfolio-equity", "equity", "calendar"],
       "notifications": {"digest": true, "alerts": true}}'
    WHERE name IN ('advanced', 'super-user');

UPDATE roles SET permissions =
    '{"surfaces": ["*"],
       "notifications": {"digest": true, "alerts": true}}'
    WHERE name = 'admin';
