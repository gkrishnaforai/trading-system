-- 264: per-user notification preferences — the user's own switches
-- inside the role ceiling (ROLE_NOTIFICATIONS in user_universe.py).
-- digest = the daily calendar email; alerts = real-time event alerts.
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS notification_prefs jsonb
    DEFAULT '{"digest": true, "alerts": true}';
