-- Validation control plane + user feedback intake.
-- Immutable runs/findings (audit history); resolution lives in the
-- append-only finding_resolutions table, never by mutating findings.
-- Scope-safe: the runner resolves a fingerprint only for entities a
-- newer run actually evaluated. Status vs outcome stay separate —
-- a run can complete cleanly and still report 20 findings.

CREATE TABLE IF NOT EXISTS validation_runs (
  id bigserial primary key,
  run_id text not null,
  job_run_id text,
  validator text not null,
  validator_version text,
  scope_type text not null default 'all',
  scope jsonb,
  scope_hash text,
  triggered_by text not null default 'manual'
    CHECK (triggered_by IN ('manual','scheduled','validate-all')),
  status text not null default 'running'
    CHECK (status IN ('running','completed','failed','cancelled')),
  outcome text
    CHECK (outcome IN ('pass','pass_with_warnings','fail',
                       'insufficient_data')),
  checks_run int not null default 0,
  checks_passed int not null default 0,
  checks_failed int not null default 0,
  checks_warned int not null default 0,
  checks_skipped int not null default 0,
  findings_n int not null default 0,
  summary jsonb,
  actions jsonb,
  error text,
  data_snapshot_at timestamptz,
  started_at timestamptz not null default now(),
  completed_at timestamptz
);
CREATE INDEX IF NOT EXISTS validation_runs_validator_idx
  ON validation_runs (validator, started_at DESC);
CREATE INDEX IF NOT EXISTS validation_runs_run_id_idx
  ON validation_runs (run_id);

CREATE TABLE IF NOT EXISTS validation_findings (
  id bigserial primary key,
  run_id text not null,
  validator text not null,
  rule text not null,
  severity text not null
    CHECK (severity IN ('fail','warn','error')),
  entity_type text,
  entity_id text,
  fingerprint text not null,
  expected jsonb,
  actual jsonb,
  detail jsonb,
  evidence_refs jsonb,
  suggested_action text,
  created_at timestamptz not null default now()
);
CREATE INDEX IF NOT EXISTS validation_findings_fp_idx
  ON validation_findings (fingerprint);
CREATE INDEX IF NOT EXISTS validation_findings_entity_idx
  ON validation_findings (validator, entity_id);
CREATE INDEX IF NOT EXISTS validation_findings_run_idx
  ON validation_findings (run_id);

CREATE TABLE IF NOT EXISTS finding_resolutions (
  fingerprint text not null,
  resolved_by_run_id text not null,
  resolved_at timestamptz not null default now(),
  note text,
  primary key (fingerprint, resolved_by_run_id)
);

CREATE TABLE IF NOT EXISTS feedback_items (
  id bigserial primary key,
  user_id text,
  kind text not null
    CHECK (kind IN ('bug','feedback','feature')),
  title text not null,
  body text,
  page_url text,
  context jsonb,
  status text not null default 'new'
    CHECK (status IN ('new','triaged','planned','done','wontfix')),
  admin_note text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
CREATE INDEX IF NOT EXISTS feedback_items_status_idx
  ON feedback_items (status, created_at DESC);

-- Nightly validation sweep — runs after sec-book-load's 03:15 slot
-- so validators check fresh data
INSERT INTO job_definitions (name, label, purpose, kind, cron,
                             enabled, priority)
VALUES ('validate-all',
        'Nightly validation sweep — all registered validators',
        'Runs every validator in the registry — findings persist to '
        'validation_findings, resolutions via finding_resolutions',
        'job', '45 5 * * *', true, 60)
ON CONFLICT (name) DO UPDATE SET cron = EXCLUDED.cron,
    enabled = true, updated_at = NOW()
