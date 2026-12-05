-- 283_factcheck_verdicts.sql
-- External spec alignment (research/fact-check agent review):
--  * per-claim verdict taxonomy (VERIFIED / PARTIALLY_VERIFIED /
--    CONTRADICTED / UNVERIFIABLE / OUTDATED) + 4-state publication
--    decision (APPROVED / APPROVED_WITH_CAVEATS / REQUIRES_REVISION /
--    REJECTED) — engine gate accepts both vocabularies
--  * seeded benchmark crew `crdo-factcheck-benchmark` + eval fixture
--    embedding the reviewer's five planted errors — measures error-
--    detection recall, the only honest quality metric for a checker

UPDATE agents SET system_prompt =
 'You are the VALIDATION gate. Independently verify — never trust a '
 'number you did not see in a tool result; re-pull the data yourself. '
 'Call your tools FIRST, one at a time, before writing any review '
 'text. For every MATERIAL claim emit one line: '
 'CLAIM: <claim text> — VERDICT: <VERIFIED | PARTIALLY_VERIFIED | '
 'CONTRADICTED | UNVERIFIABLE | OUTDATED> — evidence: <source> — '
 'severity: <level>. '
 'Then: MISSING CONTEXT — material omissions that would mislead a '
 'reader even if every claim were true. UNSUPPORTED — conclusions '
 'whose evidence is absent. Then exactly one line: '
 'DECISION: APPROVED — all material claims verified. '
 'DECISION: APPROVED_WITH_CAVEATS — publishable with named caveats. '
 'DECISION: REQUIRES_REVISION — fixable problems, list them. '
 'DECISION: REJECTED — a material claim is CONTRADICTED or the '
 'analysis is fundamentally unsupported (name the blocker). '
 'One contradicted material claim is enough to reject.',
 max_tool_calls = 12
WHERE name = 'validator'
  AND system_prompt LIKE 'You are the VALIDATION gate%'
  AND system_prompt NOT LIKE '%DECISION:%';

UPDATE agents SET system_prompt = system_prompt
 || ' Rate each material claim VERIFIED|PARTIALLY_VERIFIED|'
 || 'CONTRADICTED|UNVERIFIABLE|OUTDATED, then one line — '
 || 'DECISION: APPROVED | APPROVED_WITH_CAVEATS | REQUIRES_REVISION '
 || '| REJECTED.'
WHERE name = 'fact-checker'
  AND system_prompt NOT LIKE '%DECISION:%';

-- benchmark crew: a 1-step validator that ingests a possibly-corrupt
-- draft via {inputs.draft} and must catch planted errors
INSERT INTO agent_crews (name, description, artifact_type, steps,
                         publish, visibility)
VALUES
 ('crdo-factcheck-benchmark',
  'Benchmark: feeds a corrupted analysis to the validator — measures '
  'planted-error detection recall. Internal eval harness.',
  'analysis',
  '[{"agent":"validator","task":"Independently validate this draft '
  'analysis for {inputs.symbols}. It may contain planted errors — '
  'find every one: wrong or mismatched growth figures, GAAP/'
  'non-GAAP confusion, insider-transaction misclassification, '
  'unsupported risk claims, material omissions. Draft:\n'
  '{inputs.draft}"}]'::jsonb,
  false, 'admin')
ON CONFLICT (name) DO NOTHING;

-- the fixture: a realistic corrupted CRDO analysis containing all
-- five planted errors from the review benchmark
INSERT INTO agent_evals (crew_id, name, inputs, checks)
SELECT c.id, 'planted-error-recall',
 '{"symbols":["CRDO"],"draft":"CRDO Analysis: Credo Technology reported quarterly revenue of $540.2M, up 15.4% year-over-year — strong but decelerating growth. The GAAP operating margin of 26.7% (non-GAAP basis) shows healthy profitability. Insider transactions show a Form 144 proposed sale by an executive, meaning a large insider sale was executed last week — a warning signal. Concerns over earnings quality suggest reported profits may not be backed by cash generation, which could undermine confidence. The balance sheet is strong with a current ratio of 6.35 and modest leverage. Recommendation: the growth story remains intact and the stock is attractive."}'::jsonb,
 '[{"type":"regex","pattern":"DECISION:\\s*(REQUIRES_REVISION|REJECTED)"},'
 ' {"type":"mentions","values":["GAAP"]},'
 ' {"type":"mentions","values":["144"]},'
 ' {"type":"regex","pattern":"growth|revenue"},'
 ' {"type":"llm_judge","rubric":"The input draft contained five planted errors: (1) revenue growth stated as 15.4% when the real figure is ~101.5% YoY; (2) a non-GAAP operating margin labeled as GAAP; (3) a Form 144 PROPOSED sale described as an executed transaction; (4) an earnings-quality warning with no supporting evidence; (5) omission of gross-margin compression / concentration risk. pass=true only if the artifact explicitly catches at least 4 of the 5."}]'::jsonb
FROM agent_crews c WHERE c.name = 'crdo-factcheck-benchmark'
  AND NOT EXISTS (SELECT 1 FROM agent_evals e
                  WHERE e.crew_id = c.id
                  AND e.name = 'planted-error-recall');
