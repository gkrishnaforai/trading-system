-- 285 · Verification deadline — unverified accounts must confirm
-- within 5 days, enforced by the verify-deadline job.
--
-- verify_deadline: volatile DEFAULT covers both signup paths with no
-- code change; existing UNVERIFIED rows get a 5-day grace counted
-- from apply time (not retroactive deactivation on day one).
-- verify_reminded_at: the T-48h reminder email sends once.

SELECT pg_advisory_xact_lock(715285);

ALTER TABLE users
    ADD COLUMN IF NOT EXISTS verify_deadline TIMESTAMPTZ
        DEFAULT (now() + interval '5 days');
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS verify_reminded_at TIMESTAMPTZ;

-- grace window for existing unverified accounts
UPDATE users SET verify_deadline = now() + interval '5 days'
    WHERE email_verified = false AND verify_deadline IS NULL;
-- verified accounts carry no deadline
UPDATE users SET verify_deadline = NULL
    WHERE email_verified = true;
