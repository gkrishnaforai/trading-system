-- 256_role_limits.sql — per-tier object caps as data.
--
-- The roles catalog (240) made tiers data; this makes what each tier
-- is ALLOWED TO CREATE data too — tuning a plan's limits is an
-- UPDATE, not a deploy. NULL means unlimited (admin).
--
-- Portfolio write paths enforce these at request time (soft wall —
-- hitting a cap never deletes anything, it just stops adds).

CREATE TABLE IF NOT EXISTS role_limits (
  role                        TEXT PRIMARY KEY REFERENCES roles(name),
  max_portfolios              INT,
  max_holdings_per_portfolio  INT
);

INSERT INTO role_limits (role, max_portfolios, max_holdings_per_portfolio) VALUES
  ('basic',      2,    15),
  ('advanced',   5,    50),
  ('super-user', 10,   100),
  ('admin',      NULL, NULL)
ON CONFLICT (role) DO NOTHING;
