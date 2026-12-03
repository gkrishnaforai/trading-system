-- Professional intake fields — who is asking and for which firm.
-- Role drives proposal routing; firm scopes the engagement.
ALTER TABLE customization_requests
  ADD COLUMN IF NOT EXISTS role text
    CHECK (role IN ('fund-manager','ria','analyst',
                    'individual','other')),
  ADD COLUMN IF NOT EXISTS firm text;
