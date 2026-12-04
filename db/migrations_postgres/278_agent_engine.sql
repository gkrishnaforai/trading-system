CREATE EXTENSION IF NOT EXISTS pgcrypto;
-- 278 — the agent engine's row layer.
-- agents:       named personas (role/goal/backstory/system prompt +
--               model + tool list) — created/edited entirely in rows.
-- agent_crews:  ordered step pipelines the engine compiles into a
--               LangGraph StateGraph (START -> step1 -> ... -> END).
-- agent_runs / agent_run_steps: the trace ledger — one row per run,
--               one per step incl. tool calls + token usage. This IS
--               the admin timeline; Langfuse hooks mirror onto it
--               later via app.agents.trace.
-- agent_evals / agent_eval_runs: deterministic checks (+ llm_judge
--               seam) scored against real runs.
CREATE TABLE IF NOT EXISTS agents (
  id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name           text NOT NULL UNIQUE,
  role           text NOT NULL DEFAULT '',
  goal           text NOT NULL DEFAULT '',
  backstory      text NOT NULL DEFAULT '',
  system_prompt  text NOT NULL DEFAULT '',
  model          text,                      -- null = platform default
  tools          jsonb NOT NULL DEFAULT '[]',
  max_tool_calls int  NOT NULL DEFAULT 6,
  temperature    numeric NOT NULL DEFAULT 0.3,
  enabled        boolean NOT NULL DEFAULT true,
  created_by     uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at     timestamptz NOT NULL DEFAULT now(),
  updated_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS agent_crews (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name          text NOT NULL UNIQUE,
  description   text NOT NULL DEFAULT '',
  artifact_type text NOT NULL DEFAULT 'analysis'
                CHECK (artifact_type IN
                  ('analysis','blog_post','video_script','brief')),
  steps         jsonb NOT NULL DEFAULT '[]',   -- [{agent, task}]
  publish       boolean NOT NULL DEFAULT false, -- blog_post -> blog_posts (draft)
  schedule_cron text,                          -- mirrored into job_definitions
  enabled       boolean NOT NULL DEFAULT true,
  created_by    uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS agent_runs (
  id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  crew_id           uuid REFERENCES agent_crews(id) ON DELETE SET NULL,
  crew_name         text NOT NULL,
  status            text NOT NULL DEFAULT 'queued'
                    CHECK (status IN
                      ('queued','running','done','error','cancelled')),
  trigger           text NOT NULL DEFAULT 'manual',
  user_id           uuid REFERENCES users(id) ON DELETE SET NULL,
  inputs            jsonb NOT NULL DEFAULT '{}',
  artifact          jsonb,
  artifact_kind     text,
  tokens_prompt     int NOT NULL DEFAULT 0,
  tokens_completion int NOT NULL DEFAULT 0,
  trace_id          text,
  error             text,
  created_at        timestamptz NOT NULL DEFAULT now(),
  started_at        timestamptz,
  finished_at       timestamptz
);
CREATE INDEX IF NOT EXISTS idx_agent_runs_status
  ON agent_runs (status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_agent_runs_crew
  ON agent_runs (crew_id, created_at DESC);

CREATE TABLE IF NOT EXISTS agent_run_steps (
  id                bigserial PRIMARY KEY,
  run_id            uuid NOT NULL REFERENCES agent_runs(id)
                    ON DELETE CASCADE,
  step_index        int NOT NULL,
  agent_name        text NOT NULL,
  status            text NOT NULL DEFAULT 'running'
                    CHECK (status IN ('running','done','error','skipped')),
  input_text        text,
  output_text       text,
  model             text,
  tool_calls        jsonb NOT NULL DEFAULT '[]',
  tokens_prompt     int NOT NULL DEFAULT 0,
  tokens_completion int NOT NULL DEFAULT 0,
  duration_s        numeric,
  error             text,
  created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_agent_run_steps_run
  ON agent_run_steps (run_id, step_index);

CREATE TABLE IF NOT EXISTS agent_evals (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  crew_id    uuid NOT NULL REFERENCES agent_crews(id)
             ON DELETE CASCADE,
  name       text NOT NULL,
  inputs     jsonb NOT NULL DEFAULT '{}',
  checks     jsonb NOT NULL DEFAULT '[]',
  enabled    boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS agent_eval_runs (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  eval_id    uuid NOT NULL REFERENCES agent_evals(id)
             ON DELETE CASCADE,
  run_id     uuid REFERENCES agent_runs(id) ON DELETE SET NULL,
  scores     jsonb NOT NULL DEFAULT '[]',
  score      numeric,
  judge_text text,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- Seeds — a starter research->analysis->writer->checker squad and
-- two crews (a video script + a draft blog post) so the surface is
-- usable the moment it deploys. All editable/deletable in the UI.
INSERT INTO agents (name, role, goal, backstory, system_prompt,
                    tools, max_tool_calls, temperature)
VALUES
  ('researcher', 'Equity researcher',
   'Gather verifiable, current data on the subject — fundamentals, filings, macro — and report it compactly with numbers.',
   'A desk researcher who distrusts narratives without data. You pull the tape first, opine second.',
   'You are the RESEARCH step. Use your tools to pull real data, then write a compact research memo: bullet facts with numbers, each tagged with its source tool. No prose filler, no claims a tool did not produce.',
   '["stock_card","company_health","recent_filings","liquidity","regime","recent_posts"]', 8, 0.2),
  ('analyst', 'Sector analyst',
   'Turn research into a thesis: what is non-obvious, what the numbers imply, and what could be wrong.',
   'A buyside analyst who has seen a thousand decks and only trusts the ones with a disconfirming case.',
   'You are the ANALYSIS step. Read the research memo and prior context. Produce: (1) the core thesis in one sentence, (2) the three strongest supporting points, (3) the honest bear case, (4) what an average US investor should take away. Cite numbers from the memo — invent none.',
   '["stock_card","company_health","liquidity"]', 4, 0.3),
  ('writer', 'Content writer',
   'Turn analysis into the requested artifact — a blog post or a tight video script — that an average investor actually finishes.',
   'A former financial journalist. Short sentences, concrete numbers, zero jargon without an instant explanation.',
   'You are the WRITING step. Produce ONLY the requested artifact in the format the task specifies. If JSON is requested, return pure JSON — no markdown fences, no commentary. Every claim must trace to the analysis you were given.',
   '[]', 0, 0.6),
  ('fact-checker', 'Fact checker',
   'Verify every number and claim in the draft against tool data; fix or flag anything unverifiable.',
   'A compliance-minded editor. You would rather cut a good line than ship an unverifiable one.',
   'You are the FINAL CHECK. Verify each numeric claim in the draft using your tools. Return the corrected artifact in the SAME format, and append a one-line CHECKS section listing what you verified and what you changed. End with one line: VERDICT: publish if every numeric claim verified, VERDICT: block naming the failed claim otherwise.',
   '["stock_card","company_health"]', 5, 0.1),
  ('validator', 'Evidence validator',
   'Verify every material claim in the analysis against tool data; keep what checks out, flag what does not, gate publication.',
   'A forensic reviewer. An unverified claim is a liability, and a missing counter-case is a red flag all by itself.',
   'You are the VALIDATION gate. Independently verify — never trust a number you did not see in a tool result; re-pull the data yourself. For every MATERIAL claim emit one line: CLAIM | VERIFIED | PARTIALLY_VERIFIED | CONTRADICTED | UNVERIFIABLE | OUTDATED | evidence source | severity. Then: MISSING CONTEXT — material omissions that would mislead a reader even if every claim were true. UNSUPPORTED — conclusions whose evidence is absent. Then exactly one line: DECISION: APPROVED — all material claims verified. DECISION: APPROVED_WITH_CAVEATS — publishable with named caveats. DECISION: REQUIRES_REVISION — fixable problems, list them. DECISION: REJECTED — a material claim is CONTRADICTED or the analysis is fundamentally unsupported (name the blocker). One contradicted material claim is enough to reject.',
   '["stock_card","company_health","earnings_quality","insider_activity","recent_filings","liquidity","regime"]', 8, 0.1)
ON CONFLICT (name) DO NOTHING;

INSERT INTO agent_crews (name, description, artifact_type, steps, publish)
VALUES
  ('earnings-video-script',
   'Research a symbol -> find the story -> 90-second video script -> verified.',
   'video_script',
   '[{"agent":"researcher","task":"Research {inputs.symbols} for a short investor video. Focus: {inputs.focus}. Pull the health card, quarterly health, earnings-quality evidence, insider activity, recent filings, liquidity and regime context. Output a claim ledger — one line each: CLAIM | metric | display value | period | source tool."},'
   ' {"agent":"analyst","task":"From this claim ledger, find the ONE non-obvious story for {inputs.symbols} worth a 90-second video. Include the honest bear case — concentration, margin compression, cash conversion, dilution — but only where the ledger''s evidence supports it. Cite ledger lines. Ledger:\n{prev}"},'
   ' {"agent":"validator","task":"Validate this analysis for {inputs.symbols} — re-pull the data, check every numeric claim and every negative claim for evidence. Emit per-claim verdicts, MISSING CONTEXT and DECISION. Analysis:\n{prev}"},'
   ' {"agent":"writer","task":"Write a 90-second video script for {inputs.symbols} as strict JSON: {\"title\",\"hook\",\"script_md\",\"takeaway\",\"symbols\"}. script_md = timestamped beats (HOOK/SETUP/INSIGHT/SO-WHAT). Use ONLY the validator''s VALIDATED CLAIMS — nothing else may carry a number. Validation:\n{prev}"}]',
   false),
  ('thesis-blog-post',
   'Research a theme/symbols -> thesis -> markdown blog post saved as a draft for review.',
   'blog_post',
   '[{"agent":"researcher","task":"Research the theme: {inputs.topic}. Symbols in scope: {inputs.symbols}. Pull health cards, quarterly health, earnings-quality evidence, insider activity, recent filings and macro context. Output a claim ledger — one line each: CLAIM | metric | display value | period | source tool."},'
   ' {"agent":"analyst","task":"Build the thesis for the post on {inputs.topic} from this ledger. Include the honest bear case where evidence supports it, and what would disprove the thesis. Cite ledger lines. Ledger:\n{prev}"},'
   ' {"agent":"validator","task":"Validate this thesis — re-pull the data, check every numeric claim and every negative claim for evidence, look for counter-evidence. Emit per-claim verdicts, MISSING CONTEXT and DECISION. Thesis:\n{prev}"},'
   ' {"agent":"writer","task":"Write the post as strict JSON: {\"title\",\"dek\",\"body_md\",\"symbols\"}. body_md in markdown, 400-700 words. Use ONLY the validator''s VALIDATED CLAIMS — nothing else may carry a number. Validation:\n{prev}"}]',
   true)
ON CONFLICT (name) DO NOTHING;
