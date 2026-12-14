-- 296_form_d_domains.sql — issuer-level domain enrichment.
--
-- Domains belong to the ISSUER (cik), not the filing — a company
-- files many Form Ds over time. One row per cik: resolved website
-- + which method found it + verified flag (we fetched the site and
-- the homepage names the company). Free sources only: Wikidata's
-- official-website claim, our own LLM's name guess, deterministic
-- candidate TLDs — every guess verified by a real fetch.

CREATE TABLE IF NOT EXISTS form_d_issuers (
  cik            text        PRIMARY KEY,
  issuer_name    text        NOT NULL,
  website        text,
  domain_source  text,                   -- wikidata|llm|guess
  verified       boolean     NOT NULL DEFAULT false,
  tried_at       timestamptz,            -- last resolution attempt
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now()
);

INSERT INTO job_definitions (name, label, purpose, kind, cron,
                             enabled, priority)
VALUES ('formd-enrich',
        'Form D enrich — free domain resolution per issuer',
        'Resolves form_d_offering issuers to company websites:'
        ' Wikidata official-site claim, LLM name guess, and TLD'
        ' candidates — each verified by fetching the homepage.'
        ' No paid data sources.',
        'job', '0 8 * * *', true, 46)
ON CONFLICT (name) DO UPDATE SET cron = EXCLUDED.cron,
    enabled = true, updated_at = NOW();
