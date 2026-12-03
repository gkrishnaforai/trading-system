-- Customization requests — the "build your own intelligence" intake.
-- Anonymous-friendly lead capture from /customize (user_id NULL for
-- signed-out visitors; email is the contact key). Templates seed the
-- three standardized offerings; 'custom' is the bespoke path.

CREATE TABLE IF NOT EXISTS customization_requests (
  id         bigserial primary key,
  user_id    text,                              -- attached when signed in
  name       text not null,
  email      text not null,
  template   text not null
    CHECK (template IN ('future-leaders','portfolio-guardian',
                        'opportunity-radar','custom')),
  prompt     text not null,                     -- what they want to understand
  focus      text,                              -- companies/themes/signals named
  cadence    text
    CHECK (cadence IN ('daily','weekly','event-driven','continuous')),
  context    jsonb,                             -- ua, page_url, signup state
  status     text not null default 'new'
    CHECK (status IN ('new','contacted','in-progress',
                      'delivered','declined')),
  admin_note text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

CREATE INDEX IF NOT EXISTS customization_requests_status_idx
  ON customization_requests (status, created_at DESC);
