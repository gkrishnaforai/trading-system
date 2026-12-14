-- 292_leadership_changes.sql — structured person extraction from
-- 8-K Item 5.02 (and any leadership claim that names an officer).
--
-- Claims carry the event as prose; this table carries the PERSON —
-- name, title, change direction, verbatim quote — so leadership
-- alerts can answer "who" without re-parsing claim text. One row
-- per (filing, person, change) — dedupe identical to the claims
-- layer beneath it.

CREATE TABLE IF NOT EXISTS leadership_changes (
  id            bigserial PRIMARY KEY,
  symbol        text        NOT NULL,
  cik           text,
  accn          text        NOT NULL,        -- accession that named them
  person_name   text        NOT NULL,
  person_title  text,
  change_type   text        NOT NULL
                CHECK (change_type IN ('departure','appointment',
                       'promotion','board','comp_change','retirement',
                       'interim','other')),
  direction     text,                        -- positive|negative|mixed
  effective     text,                        -- stated date/language
  section       text,                        -- 'leadership' today
  quote         text,                        -- verbatim evidence
  claim_id      text,                        -- → narrative_claims
  filing_date   date,
  created_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (accn, person_name, change_type)
);
CREATE INDEX IF NOT EXISTS leadership_changes_sym_idx
  ON leadership_changes (symbol, filing_date DESC);
CREATE INDEX IF NOT EXISTS leadership_changes_person_idx
  ON leadership_changes (person_name);
