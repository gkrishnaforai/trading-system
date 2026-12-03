"""fundamentals_source — SEC-primary read path for flywheel legs.

The abstraction returns FMP-shaped dicts so _fundamental_accel /
_balance_health keep identical math; only the fetch changes.

Modes (MP_FUNDAMENTALS_SOURCE):
    fmp   — provider calls only (pre-cutover behavior)
    sec   — canonical data_source='sec_edgar' rows only
    dual  — SEC when the symbol resolves ≥6 income quarters, with
            NULL fields filled from the same-period FMP row; thin
            SEC coverage falls back to FMP wholesale
    MP_DATA_MODE=public_only forces sec — the licensed door is shut
    anyway, SEC read returns data instead of nothing.
"""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from app.signals import fundamentals_source as F


class FakeDB:
    """execute_query stub keyed by table name in the SQL."""

    def __init__(self, income=(), cashflow=(), balance=(), ratios=()):
        self.tables = {"income_statements": list(income),
                       "cash_flow_statements": list(cashflow),
                       "balance_sheets": list(balance),
                       "financial_ratios": list(ratios)}
        self.queries = []

    def execute_query(self, sql, params=None):
        self.queries.append(sql)
        # the EBITDA legs query joins income+cashflow — emulate the
        # join so fixtures exercise OI + D&A, not OI alone
        if "LEFT JOIN cash_flow_statements" in sql:
            cf = {str(r["fiscal_date_ending"]): r
                  for r in self.tables["cash_flow_statements"]}
            out = [dict(r, **{"depreciation_and_amortization":
                              cf.get(str(r["fiscal_date_ending"]), {})
                              .get("depreciation_and_amortization")})
                   for r in self.tables["income_statements"]]
        else:
            out = []
            for t, rows in self.tables.items():
                if f"FROM {t}" in sql:
                    out = [dict(r) for r in rows]
                    break
        # emulate LIMIT :n — FakeDB ignores SQL otherwise and
        # silently doubles aggregates (TTM legs, top-1 balances)
        if params and isinstance(params.get("n"), int):
            out = out[:params["n"]]
        return out


def _inc(pe, **kw):
    r = {"fiscal_date_ending": pe, "total_revenue": 100e9,
         "gross_profit": 40e9, "operating_income": 25e9,
         "net_income": 20e9, "eps_diluted": 1.5,
         "research_and_development": 8e9, "cost_of_revenue": 60e9,
         "sga_expense": 6e9, "interest_expense": 1e9,
         "income_tax_expense": 4e9, "diluted_shares": 15e9}
    r.update(kw)
    return r


def _cf(pe, **kw):
    r = {"fiscal_date_ending": pe, "operating_cash_flow": 30e9,
         "capital_expenditures": 4e9, "free_cash_flow": 26e9,
         "depreciation_and_amortization": 3e9,
         "stock_based_compensation": 2e9, "acquisitions_net": 5e9}
    r.update(kw)
    return r


def _bal(pe, **kw):
    r = {"fiscal_date_ending": pe, "total_assets": 350e9,
         "total_liabilities": 200e9,
         "total_shareholder_equity": 150e9,
         "cash_and_cash_equivalents": 50e9, "long_term_debt": 80e9,
         "short_term_debt": 10e9}
    r.update(kw)
    return r


def _ratios(pe, **kw):
    r = {"fiscal_date_ending": pe, "roe": 0.4, "roic": 0.3,
         "debt_to_equity": 1.33}
    r.update(kw)
    return r


QUARTERS = ["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31",
            "2025-09-30", "2025-06-30", "2025-03-31", "2024-12-31"]


def _full_db():
    return FakeDB(income=[_inc(p) for p in QUARTERS],
                  cashflow=[_cf(p) for p in QUARTERS],
                  balance=[_bal(p) for p in QUARTERS],
                  ratios=[_ratios(p) for p in QUARTERS])


class _RaisingFMP:
    """Any provider call fails — proves the SEC path never touched it."""
    def _make_request(self, *a, **k):
        raise AssertionError("FMP called in sec mode")

    def get_cash_flow_statement(self, *a, **k):
        raise AssertionError("FMP called in sec mode")

    def get_key_metrics_ttm(self, *a, **k):
        raise AssertionError("FMP called in sec mode")

    def get_key_metrics(self, *a, **k):
        raise AssertionError("FMP called in sec mode")


class TestMode(unittest.TestCase):

    def _mode(self, env, public=False):
        envs = {F.MODE_ENV: env} if env is not None else {}
        with patch.dict(os.environ, envs, clear=False), \
                patch.object(F, "public_only", return_value=public):
            os.environ.pop(F.MODE_ENV, None) if env is None else None
            return F.mode()

    def test_default_is_dual(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(F.MODE_ENV, None)
            with patch.object(F, "public_only", return_value=False):
                self.assertEqual(F.mode(), "dual")

    def test_explicit_modes(self):
        self.assertEqual(self._mode("sec"), "sec")
        self.assertEqual(self._mode("fmp"), "fmp")
        self.assertEqual(self._mode("dual"), "dual")

    def test_public_only_forces_sec(self):
        self.assertEqual(self._mode("fmp", public=True), "sec")
        self.assertEqual(self._mode("dual", public=True), "sec")


class TestSecNormalization(unittest.TestCase):

    def test_income_rows_are_fmp_shaped(self):
        db = _full_db()
        b = F.statements("TEST", fmp=_RaisingFMP(), n=8, db=db,
                         mode="sec")
        row = b["income"][0]
        for key in ("revenue", "grossProfit", "operatingIncome",
                    "netIncome", "epsDiluted", "eps",
                    "researchAndDevelopmentExpenses", "costOfRevenue",
                    "sellingGeneralAndAdministrativeExpenses",
                    "weightedAverageShsOutDil", "date"):
            self.assertIn(key, row, f"{key} missing from FMP shape")
        self.assertEqual(row["revenue"], 100e9)
        self.assertEqual(row["eps"], row["epsDiluted"])

    def test_newest_first_ordering(self):
        db = _full_db()
        b = F.statements("TEST", fmp=_RaisingFMP(), n=8, db=db,
                         mode="sec")
        dates = [r["date"] for r in b["income"]]
        self.assertEqual(dates, QUARTERS[:len(dates)])

    def test_cashflow_rows_are_fmp_shaped(self):
        db = _full_db()
        b = F.statements("TEST", fmp=_RaisingFMP(), n=8, db=db,
                         mode="sec")
        row = b["cashflow"][0]
        for key in ("operatingCashFlow", "capitalExpenditure",
                    "freeCashFlow", "depreciationAndAmortization",
                    "stockBasedCompensation", "acquisitionsNet"):
            self.assertIn(key, row, f"{key} missing")
        self.assertEqual(row["operatingCashFlow"], 30e9)


class TestDualFill(unittest.TestCase):

    def test_thin_sec_falls_back_to_fmp(self):
        """<6 SEC income quarters can't drive the accel math —
        dual returns the FMP bundle instead of a half-empty SEC one."""
        db = FakeDB(income=[_inc(p) for p in QUARTERS[:3]])
        calls = []

        class FMP:
            def _make_request(self, ep, params=None):
                calls.append(ep)
                return [{"revenue": 1e9, "grossProfit": 4e8,
                         "operatingIncome": 2e8, "netIncome": 1e8,
                         "date": "2026-09-30"}]

            def get_cash_flow_statement(self, *a, **k):
                return [{"operatingCashFlow": 1e8}]

        b = F.statements("TEST", fmp=FMP(), n=8, db=db, mode="dual")
        self.assertTrue(calls, "FMP not consulted for thin SEC")
        self.assertEqual(b["income"][0]["revenue"], 1e9)

    def test_dual_fills_null_fields_same_period(self):
        """SEC-primary in dual: a NULL SEC field fills from the FMP
        row at the same period_end (FMP-synthesized fields like
        GOOGL gross profit still flow through in dual)."""
        inc = [_inc(p) for p in QUARTERS]
        inc[0]["gross_profit"] = None          # GOOGL-style gap
        db = FakeDB(income=inc,
                    cashflow=[_cf(p) for p in QUARTERS])

        class FMP:
            def _make_request(self, ep, params=None):
                return [{"date": "2026-09-30", "grossProfit": 41e9}]

            def get_cash_flow_statement(self, *a, **k):
                return []

        b = F.statements("TEST", fmp=FMP(), n=8, db=db, mode="dual")
        row = b["income"][0]
        self.assertEqual(row["grossProfit"], 41e9,
                         "NULL SEC field not filled from FMP in dual")
        self.assertEqual(row["revenue"], 100e9,
                         "SEC value must not be overwritten by FMP")

    def test_sec_mode_never_calls_fmp(self):
        db = _full_db()
        b = F.statements("TEST", fmp=_RaisingFMP(), n=8, db=db,
                         mode="sec")
        self.assertEqual(len(b["income"]), 8)


class TestSecMetrics(unittest.TestCase):
    """The key-metrics the flywheel's leverage leg needs, derived
    from canonical rows:

        net_debt_ebitda = (ltd + short_term_debt − cash)
                          / TTM(operating_income + D&A)
        debt_to_equity  = (ltd + short_term_debt) / equity
        roe / roic      — financial_ratios (already resolved)
    """

    def test_metrics_from_sec_rows(self):
        db = _full_db()
        m = F.metrics("TEST", fmp=_RaisingFMP(), db=db, mode="sec")
        # ebitda_ttm = 4 × (25e9 + 3e9) = 112e9
        # net_debt = 80 + 10 − 50 = 40e9 → nde ≈ 0.3571
        self.assertAlmostEqual(m["netDebtToEBITDATTM"], 40e9 / 112e9,
                               places=3)
        self.assertAlmostEqual(m["debtToEquityTTM"], 90e9 / 150e9,
                               places=3)
        self.assertEqual(m["returnOnEquity"], 0.4)
        self.assertEqual(m["returnOnInvestedCapital"], 0.3)

    def test_negative_ebitda_yields_none(self):
        cf = [_cf(p, depreciation_and_amortization=3e9)
              for p in QUARTERS]
        inc = [_inc(p, operating_income=-30e9) for p in QUARTERS]
        db = FakeDB(income=inc, cashflow=cf,
                    balance=[_bal(p) for p in QUARTERS],
                    ratios=[_ratios(p) for p in QUARTERS])
        m = F.metrics("TEST", fmp=_RaisingFMP(), db=db, mode="sec")
        self.assertIsNone(m["netDebtToEBITDATTM"],
                          "negative TTM EBITDA must not produce a "
                          "meaningless leverage ratio")


if __name__ == "__main__":
    unittest.main()
