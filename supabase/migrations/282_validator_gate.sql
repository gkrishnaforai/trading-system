-- 282_validator_gate.sql
-- Review-driven hardening (external quality review of a CRDO run):
--  * numbers got LLM-transformed (1.0154 -> "15.4%") — tools now emit
--    display strings; prompts require verbatim quoting (constitution)
--  * unsupported negative claims shipped ("earnings-quality concerns",
--    vague insider language) — new evidence rules + tools
--  * nothing reconciled claims before writing — new `validator` agent
--    runs evidence-challenge between analysis and writing; crews go
--    researcher -> analyst -> validator -> writer
--  * publishing had no gate — engine now requires 'VERDICT: publish'
--    in step output before _publish_draft fires

INSERT INTO agents (name, role, goal, backstory, system_prompt,
                    tools, max_tool_calls, temperature)
VALUES
  ('validator', 'Evidence validator',
   'Verify every material claim in the analysis against tool data; '
   'keep what checks out, flag what does not, gate publication.',
   'A forensic reviewer. An unverified claim is a liability, and a '
   'missing counter-case is a red flag all by itself.',
   'You are the VALIDATION gate. Re-pull the data yourself with your '
   'tools — never trust a number you did not see in a tool result. '
   'For each material claim: confirm value, period and source, or '
   'flag it. Every negative claim needs tool-produced evidence '
   '(driver, red flag, filing, classified insider transaction) — an '
   'assertion without evidence is flagged. Then emit exactly: '
   'VALIDATED CLAIMS: one line each — claim | value | period | '
   'source. FLAGGED CLAIMS: one line each — claim | why flagged '
   '(omit section if none). VERDICT: publish  — only if every '
   'material claim validated. VERDICT: block — if any material claim '
   'failed, naming it.',
   '["stock_card","company_health","earnings_quality",'
   ' "insider_activity","recent_filings","liquidity","regime"]',
   8, 0.1)
ON CONFLICT (name) DO NOTHING;

-- fact-checker keeps serving custom crews — give it the VERDICT
-- contract too so the publish gate works there
UPDATE agents
SET system_prompt = system_prompt
    || ' End with one line: VERDICT: publish if every numeric claim'
    || ' verified, VERDICT: block naming the failed claim otherwise.'
WHERE name = 'fact-checker'
  AND system_prompt NOT LIKE '%VERDICT:%';

-- restructure the seeded crews — guarded on the un-customized seed
-- shape (4 steps ending in fact-checker) so admin edits survive
UPDATE agent_crews
SET steps =
 '[{"agent":"researcher","task":"Research {inputs.symbols} for a short investor video. Focus: {inputs.focus}. Pull the health card, quarterly health, earnings-quality evidence, insider activity, recent filings, liquidity and regime context. Output a claim ledger — one line each: CLAIM | metric | display value | period | source tool."},'
 ' {"agent":"analyst","task":"From this claim ledger, find the ONE non-obvious story for {inputs.symbols} worth a 90-second video. Include the honest bear case — concentration, margin compression, cash conversion, dilution — but only where the ledger''s evidence supports it. Cite ledger lines. Ledger:\n{prev}"},'
 ' {"agent":"validator","task":"Validate this analysis for {inputs.symbols} — re-pull the data, check every numeric claim and every negative claim for evidence. Emit VALIDATED CLAIMS / FLAGGED CLAIMS / VERDICT. Analysis:\n{prev}"},'
 ' {"agent":"writer","task":"Write a 90-second video script for {inputs.symbols} as strict JSON: {\"title\",\"hook\",\"script_md\",\"takeaway\",\"symbols\"}. script_md = timestamped beats (HOOK/SETUP/INSIGHT/SO-WHAT). Use ONLY the validator''s VALIDATED CLAIMS — nothing else may carry a number. Validation:\n{prev}"}]'::jsonb
WHERE name = 'earnings-video-script'
  AND jsonb_array_length(steps) = 4
  AND steps->3->>'agent' = 'fact-checker';

UPDATE agent_crews
SET steps =
 '[{"agent":"researcher","task":"Research the theme: {inputs.topic}. Symbols in scope: {inputs.symbols}. Pull health cards, quarterly health, earnings-quality evidence, insider activity, recent filings and macro context. Output a claim ledger — one line each: CLAIM | metric | display value | period | source tool."},'
 ' {"agent":"analyst","task":"Build the thesis for the post on {inputs.topic} from this ledger. Include the honest bear case where evidence supports it, and what would disprove the thesis. Cite ledger lines. Ledger:\n{prev}"},'
 ' {"agent":"validator","task":"Validate this thesis — re-pull the data, check every numeric claim and every negative claim for evidence, look for counter-evidence. Emit VALIDATED CLAIMS / FLAGGED CLAIMS / VERDICT. Thesis:\n{prev}"},'
 ' {"agent":"writer","task":"Write the post as strict JSON: {\"title\",\"dek\",\"body_md\",\"symbols\"}. body_md in markdown, 400-700 words. Use ONLY the validator''s VALIDATED CLAIMS — nothing else may carry a number. Validation:\n{prev}"}]'::jsonb
WHERE name = 'thesis-blog-post'
  AND jsonb_array_length(steps) = 4
  AND steps->3->>'agent' = 'fact-checker';
