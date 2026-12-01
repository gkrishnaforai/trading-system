-- Extended-hours session tape — premarket_snapshots generalizes into
-- session_snapshots: one journal covering the full day spine
-- (pre/rth/post). A 'session' column splits the slots; existing rows
-- are all 'pre'.
ALTER TABLE premarket_snapshots RENAME TO session_snapshots;
ALTER TABLE session_snapshots
  ADD COLUMN IF NOT EXISTS session text NOT NULL DEFAULT 'pre';
ALTER TABLE session_snapshots DROP CONSTRAINT premarket_snapshots_pkey;
ALTER TABLE session_snapshots
  ADD PRIMARY KEY (date, session, slot);

-- After-hours tape job — mirrors premarket-tape: journaled hourly
-- slots h16..h19 + 'final' (20:00) measuring drift vs today's RTH
-- close. INSERT so a missing row can't silently no-op the schedule.
INSERT INTO job_definitions (name, label, purpose, kind, cron,
                             timezone, enabled, priority)
VALUES ('afterhours-tape',
        'After-hours session tape — extended-hours drift vs RTH close',
        'Journaled hourly slots (h16..h19 + final) of SPY/QQQ/SMH '
        'extended-hours moves vs today''s close + crypto legs — the '
        'evening half of the day spine, feeding base rates later',
        'job', '*/30 16-20 * * 1-5', 'America/New_York', true, 45)
ON CONFLICT (name) DO UPDATE SET cron = EXCLUDED.cron,
    timezone = EXCLUDED.timezone, enabled = true, updated_at = NOW();
