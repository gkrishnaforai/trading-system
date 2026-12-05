-- Calendar page cache warm — daily 02:00 ET.
--
-- Timing: the overnight UTC batch (edgar-filings 01:00Z, sec-book
-- 03:15Z, expected-filings 05:30Z, validation 05:45Z ≈ 20:00-00:45
-- ET) is done by ~00:45 ET; pre-market watchers start 12:00Z ≈
-- 07:00 ET and user traffic builds 06:00-09:00 ET. 02:00 ET sits in
-- the quiet gap — warm reflects the batch, serves the morning.
-- TTL is 25h so a late run never strands users on a cold path.
INSERT INTO job_definitions (name, label, purpose, kind, cron,
                             enabled, timezone)
VALUES ('calendar-warm', 'Daily calendar cache warm',
        'Fills the Redis keys /calendar reads — macro events, earnings '
        'window, guidance badges — so page loads are a Redis GET',
        'job', '0 2 * * *', true, 'America/New_York')
ON CONFLICT (name) DO UPDATE SET
  cron = '0 2 * * *',
  enabled = true,
  timezone = 'America/New_York',
  updated_at = now();
