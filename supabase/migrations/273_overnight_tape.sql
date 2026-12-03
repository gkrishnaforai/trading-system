-- Overnight futures tape — Globex index futures (ES/NQ/RTY) are the
-- only equity-direction tape live while US exchanges are dark
-- (20:00-04:00 ET). Journaled 30-min slots h20..h03 + 'final' under
-- the anticipated session's date; measures drift vs the last 16:00
-- ET cash-close print. The equity extended-hours columns stay NULL
-- for 'overnight' rows; futures columns stay NULL for pre/post.

ALTER TABLE session_snapshots
  ADD COLUMN IF NOT EXISTS es_chg  numeric,
  ADD COLUMN IF NOT EXISTS nq_chg  numeric,
  ADD COLUMN IF NOT EXISTS rty_chg numeric;

-- Overnight tape job — cron covers Globex live hours: Sun-Thu
-- evenings 20-23 ET + Mon-Fri early hours 00-03 ET (day-of-week 0-5
-- excludes Saturday entirely; Friday evening slots journal the
-- 17:00 freeze harmlessly under Monday's row).
INSERT INTO job_definitions (name, label, purpose, kind, cron,
                             timezone, enabled, priority)
VALUES ('overnight-tape',
        'Overnight futures tape — ES/NQ/RTY drift vs cash close',
        'Journaled 30-min slots (h20..h03 + final) of Globex '
        'index-futures moves vs the last 16:00 ET cash close + crypto '
        'legs — the overnight third of the day spine while the equity '
        'tape is dark, feeding session_forecast''s overnight leg',
        'job', '*/30 0-3,20-23 * * 0-5', 'America/New_York', true, 45)
ON CONFLICT (name) DO UPDATE SET cron = EXCLUDED.cron,
    timezone = EXCLUDED.timezone, enabled = true, updated_at = NOW();
