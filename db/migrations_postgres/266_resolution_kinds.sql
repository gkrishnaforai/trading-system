-- finding_resolutions.kind — resolution semantics, append-only:
--   auto       validator re-check found it clean (the normal fix path)
--   manual     human marked fixed — re-opens if a later run re-reports
--   suppressed won't-fix/acknowledged — stays hidden until 'reopened'
--   reopened   undoes a suppression/manual resolve (ledger entry)
ALTER TABLE finding_resolutions
  ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'auto';
DO $$ BEGIN
  ALTER TABLE finding_resolutions
    ADD CONSTRAINT finding_resolutions_kind_chk
    CHECK (kind IN ('auto','manual','suppressed','reopened'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
