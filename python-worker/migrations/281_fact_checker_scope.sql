-- 281_fact_checker_scope.sql
-- The seeded fact-checker tasks received only {prev} — no symbol scope.
-- When upstream steps come back thin, the checker can rubber-stamp a
-- draft about the WRONG company (observed: "Corindus Vascular
-- Robotics" shipped for symbols=CRDO). Re-anchor both seeded tasks on
-- {inputs.symbols} and require a mismatch flag/rewrite.
-- jsonb_set is guarded on the old task prefix so a crew the admin has
-- already customized is left untouched.

UPDATE agent_crews
SET steps = jsonb_set(
    steps, '{3,task}',
    to_jsonb(E'Verify every number in this script for {inputs.symbols} against tool data — pull the card/health for each symbol yourself. If the script is about a different company than the symbols in scope, rewrite it around the real symbol\'s data or flag the mismatch. Return the corrected JSON in the same shape, then a CHECKS line. Script:\n{prev}'::text))
WHERE name = 'earnings-video-script'
  AND jsonb_array_length(steps) = 4
  AND steps->3->>'task' LIKE 'Verify every number in this script against tool data%';

UPDATE agent_crews
SET steps = jsonb_set(
    steps, '{3,task}',
    to_jsonb(E'Verify the numbers in this post JSON against tool data for {inputs.symbols} (theme: {inputs.topic}) — pull the card/health for each symbol yourself. If the post is about a different company than the symbols in scope, rewrite or flag the mismatch. Return corrected JSON in the same shape plus a CHECKS line. Post:\n{prev}'::text))
WHERE name = 'thesis-blog-post'
  AND jsonb_array_length(steps) = 4
  AND steps->3->>'task' LIKE 'Verify the numbers in this post JSON against tool data%';
