"""sec-fmp-parity — comparator unit tests (no DB, no network).

The parity comparator diffs SEC-resolved canonical values against the
FMP journal (fundamental_quarterly) for the same (symbol, period_end).
Tolerance model per field:

    |sec − fmp| <= max(abs_tol, rel_tol * max(|sec|, |fmp|))

Dollar fields get a small relative band (providers round, filers
restate); EPS gets an absolute floor because a $0.01 print vs $0.02
estimate is noise, not divergence. capex compares MAGNITUDES — FMP
emits it negative on some rows while XBRL tags are positive outflows.

Statuses:
    match          both present, inside tolerance
    divergent      both present, outside tolerance        → Finding fail
    sec_missing    fmp has a value, resolver didn't       → Finding warn
    fmp_missing    resolver has a value, journal doesn't  → Finding warn
    both_missing   neither has it                       → not a check
"""
from __future__ import annotations

import unittest

from app.validators.sec_fmp_parity import (
    FIELD_SPECS, FieldSpec, compare_period, field_diff)


def _sec(**kw):
    return kw


def _fmp(**kw):
    return kw


class TestFieldDiff(unittest.TestCase):

    def test_exact_match(self):
        spec = FieldSpec("income", "total_revenue", "revenue")
        d = field_diff(spec, 100e9, 100e9)
        self.assertEqual(d["status"], "match")

    def test_inside_relative_band(self):
        spec = FieldSpec("income", "total_revenue", "revenue",
                         rel=0.01)
        d = field_diff(spec, 100e9, 100.5e9)     # 0.5% apart
        self.assertEqual(d["status"], "match")

    def test_divergent_outside_band(self):
        spec = FieldSpec("income", "total_revenue", "revenue",
                         rel=0.01)
        d = field_diff(spec, 100e9, 105e9)       # 5% apart
        self.assertEqual(d["status"], "divergent")
        self.assertEqual(d["sec"], 100e9)
        self.assertEqual(d["fmp"], 105e9)

    def test_divergence_is_symmetric(self):
        spec = FieldSpec("income", "net_income", "net_income",
                         rel=0.02)
        self.assertEqual(field_diff(spec, 10e9, 8e9)["status"],
                         "divergent")
        self.assertEqual(field_diff(spec, 8e9, 10e9)["status"],
                         "divergent")

    def test_eps_absolute_floor(self):
        """EPS compares on max(abs_tol, rel band) — a 2-cent print
        difference is rounding noise, not divergence."""
        spec = FieldSpec("income", "eps_diluted", "eps_diluted",
                         rel=0.02, abs_tol=0.02)
        self.assertEqual(field_diff(spec, 0.49, 0.51)["status"],
                         "match")
        self.assertEqual(field_diff(spec, 0.49, 0.60)["status"],
                         "divergent")

    def test_capex_magnitude_normalizes_sign(self):
        """FMP capex can arrive negative (outflow convention); XBRL
        PaymentsToAcquire* is positive. Magnitudes compare."""
        spec = FieldSpec("cashflow", "capital_expenditures", "capex",
                         rel=0.01, abs_cmp=True)
        self.assertEqual(field_diff(spec, 4.0e9, -4.0e9)["status"],
                         "match")
        self.assertEqual(field_diff(spec, 4.0e9, -4.5e9)["status"],
                         "divergent")

    def test_sec_missing_is_coverage_gap(self):
        spec = FieldSpec("income", "total_revenue", "revenue")
        d = field_diff(spec, None, 100e9)
        self.assertEqual(d["status"], "sec_missing")

    def test_fmp_missing_is_journal_gap(self):
        spec = FieldSpec("income", "total_revenue", "revenue")
        d = field_diff(spec, 100e9, None)
        self.assertEqual(d["status"], "fmp_missing")

    def test_both_missing_not_a_check(self):
        spec = FieldSpec("income", "total_revenue", "revenue")
        d = field_diff(spec, None, None)
        self.assertEqual(d["status"], "both_missing")

    def test_zero_values_compare(self):
        """0 vs small nonzero must not be silently 'match' — 0 revenue
        vs 5B revenue is a real divergence, not a band case."""
        spec = FieldSpec("income", "total_revenue", "revenue",
                         rel=0.01)
        self.assertEqual(field_diff(spec, 0, 5e9)["status"],
                         "divergent")
        self.assertEqual(field_diff(spec, 0, 0)["status"], "match")


class TestComparePeriod(unittest.TestCase):

    def test_full_match_period(self):
        sec = {
            "income": _sec(total_revenue=100e9, net_income=25e9,
                           eps_diluted=1.60),
            "balance": _sec(total_assets=350e9),
            "cashflow": _sec(operating_cash_flow=30e9,
                             capital_expenditures=4e9,
                             free_cash_flow=26e9),
        }
        fmp = _fmp(revenue=100.2e9, net_income=25.1e9,
                   eps_diluted=1.61, total_assets=350.5e9,
                   operating_cf=30.1e9, capex=-4e9, free_cf=26.2e9)
        diffs = compare_period("TEST", "2025-09-27", sec, fmp)
        self.assertTrue(diffs)
        provided = [d for d in diffs if d["status"] != "both_missing"]
        self.assertTrue(provided)
        self.assertTrue(all(d["status"] == "match" for d in provided),
                        [d for d in provided if d["status"] != "match"])

    def test_divergence_carries_context(self):
        sec = {"income": _sec(total_revenue=100e9),
               "balance": {}, "cashflow": {}}
        fmp = _fmp(revenue=90e9)
        diffs = compare_period("TEST", "2025-09-27", sec, fmp)
        bad = [d for d in diffs if d["status"] == "divergent"]
        self.assertEqual(len(bad), 1)
        d = bad[0]
        self.assertEqual(d["symbol"], "TEST")
        self.assertEqual(d["period_end"], "2025-09-27")
        self.assertEqual(d["field"], "total_revenue")
        self.assertIn("diff_pct", d)

    def test_missing_fields_still_enumerated(self):
        """A period with only revenue on both sides still reports the
        revenue comparison — sparse rows don't zero the check count."""
        sec = {"income": _sec(total_revenue=100e9),
               "balance": {}, "cashflow": {}}
        fmp = _fmp(revenue=100e9)
        diffs = compare_period("TEST", "2025-09-27", sec, fmp)
        statuses = {d["field"]: d["status"] for d in diffs}
        self.assertEqual(statuses["total_revenue"], "match")
        self.assertIn("both_missing", statuses.values())


class TestFieldSpecIntegrity(unittest.TestCase):
    """The spec map is the contract between resolver columns and
    journal columns — drift here silently un-verifies a field."""

    def test_every_spec_names_real_journal_column(self):
        journal_cols = {
            "revenue", "gross_profit", "operating_income",
            "net_income", "eps_diluted", "shares_diluted",
            "total_assets", "total_liabilities", "equity",
            "total_debt", "cash", "operating_cf", "capex",
            "free_cf",
        }
        for spec in FIELD_SPECS:
            self.assertIn(spec.fmp_col, journal_cols,
                          f"{spec.fmp_col} not a fundamental_quarterly"
                          " column")

    def test_every_spec_names_a_statement_table(self):
        for spec in FIELD_SPECS:
            self.assertIn(spec.table,
                          ("income", "balance", "cashflow"),
                          f"{spec.table} unknown statement")

    def test_core_fields_all_mapped(self):
        """The fields the flywheel consumes must all be covered —
        an unmapped field is an unverified field."""
        mapped = {s.sec_col for s in FIELD_SPECS}
        for col in ("total_revenue", "gross_profit",
                    "operating_income", "net_income", "eps_diluted",
                    "total_assets", "total_liabilities",
                    "total_shareholder_equity",
                    "cash_and_cash_equivalents",
                    "operating_cash_flow", "capital_expenditures",
                    "free_cash_flow"):
            self.assertIn(col, mapped, f"{col} unmapped")


if __name__ == "__main__":
    unittest.main()
