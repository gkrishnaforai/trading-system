-- Login activity + session revocation + table-driven featured list.
--
-- user_sessions journals one row per sign-in (device, IP, coarse geo)
-- so admins can see who logged in from where and revoke sessions.
-- The JWT stays stateless — jti joins the token to its row, and
-- users.sessions_invalidated_at is the per-user min-iat watermark:
-- tokens minted before it are rejected by get_current_user, which now
-- re-checks the users row per request (is_active + watermark + jti
-- revocation). The JWT itself is never stored — jti only.

CREATE TABLE IF NOT EXISTS user_sessions (
  id            bigserial primary key,
  jti           text not null unique,
  user_id       uuid not null,
  created_at    timestamptz not null default now(),
  last_seen_at  timestamptz,
  ip            text,
  user_agent    text,
  device_label  text,                            -- 'Chrome · macOS' parsed from ua
  ip_country    text,
  ip_city       text,
  revoked_at    timestamptz
);
CREATE INDEX IF NOT EXISTS user_sessions_user_idx
  ON user_sessions (user_id, created_at DESC);

ALTER TABLE users
  ADD COLUMN IF NOT EXISTS sessions_invalidated_at timestamptz;

-- Featured companies — the symbols the public landing/explore surface
-- shows. Editable on /admin so the roster rotates without a deploy.
CREATE TABLE IF NOT EXISTS featured_symbols (
  symbol   text primary key,
  ord      int not null default 0,
  enabled  boolean not null default true
);
INSERT INTO featured_symbols (symbol, ord) VALUES
  ('NVDA', 1), ('MSFT', 2), ('GOOGL', 3), ('AMZN', 4),
  ('META', 5), ('AAPL', 6), ('TSLA', 7)
ON CONFLICT (symbol) DO NOTHING;
