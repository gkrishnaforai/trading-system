-- 300_product_targeting.sql — per-product lead targeting.
--
-- The seat declares coverage once (industries + states + raise
-- floor) and both sides honor it: persona_translate SKIPS offerings
-- outside a product's scope (no LLM spend on out-of-ICP pairs) and
-- the /alerts feed re-applies the same filter at read so a settings
-- change narrows the feed instantly. NULL column = no constraint
-- on that axis.

ALTER TABLE subscriber_products
  ADD COLUMN IF NOT EXISTS industries text[],
  ADD COLUMN IF NOT EXISTS states     text[],
  ADD COLUMN IF NOT EXISTS min_sold   numeric;
