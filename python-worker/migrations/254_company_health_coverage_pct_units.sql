-- Heal company_health coverage_pct units: the scorer wrote a 0-1
-- resolved-leg ratio into a _pct column while every reader renders
-- it as a percent (so 0.85 displayed as "1%" after rounding).
-- All existing rows hold ratios, multiply to 0-100 scale.
-- company_health.py now writes ratio*100 directly.

UPDATE company_health_quarterly
   SET coverage_pct = coverage_pct * 100
 WHERE coverage_pct IS NOT NULL AND coverage_pct <= 1
