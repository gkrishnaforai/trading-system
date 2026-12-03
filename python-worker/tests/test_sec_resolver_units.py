"""edgar_resolver unit-resolution tests (no DB, no network).

The resolver's metric registry must carry a unit per concept —
EPS resolves under 'USD/shares', share counts under 'shares',
dollars under 'USD'. A wrong unit pick resolves NOTHING (the
observation lives under a different unit key) or mixes bases.
Derived facts must emit under the parent's unit — a Q4 EPS derived
as FY−9M lands in USD/shares, not USD.
"""
from __future__ import annotations

import unittest

from app.signals import edgar_resolver as R


class TestMetricUnits(unittest.TestCase):

    def test_eps_resolves_usd_per_share(self):
        self.assertEqual(R._METRIC_UNIT["eps_diluted"], "USD/shares")
        self.assertEqual(R._METRIC_UNIT["eps_basic"], "USD/shares")

    def test_shares_resolve_share_unit(self):
        self.assertEqual(R._METRIC_UNIT["diluted_shares"], "shares")
        self.assertEqual(R._METRIC_UNIT["basic_shares"], "shares")

    def test_dividends_per_share_resolves_usd_per_share(self):
        self.assertEqual(R._METRIC_UNIT["dividends_per_share"],
                         "USD/shares")

    def test_dollar_fields_default_usd(self):
        for m in ("total_revenue", "gross_profit", "operating_income",
                  "net_income", "cost_of_revenue",
                  "depreciation_amortization", "stock_based_comp",
                  "acquisitions_net", "share_buybacks",
                  "dividends_paid", "operating_lease_liability",
                  "minority_interest", "short_term_debt"):
            self.assertEqual(R._METRIC_UNIT.get(m, "USD"), "USD",
                             f"{m} must resolve under USD")

    def test_every_registered_metric_has_unit_or_default(self):
        all_metrics = (set(R._INCOME) | set(R._INCOME_EXTRA)
                       | set(R._BALANCE) | set(R._CASHFLOW)
                       | set(R._CASHFLOW_EXTRA) | set(R._RATIO_TAGS))
        for m in all_metrics:
            unit = R._METRIC_UNIT.get(m, "USD")
            self.assertIn(unit, ("USD", "USD/shares", "shares",
                                 "pure"),
                          f"{m} unhandled unit {unit}")

    def test_derived_facts_emit_parent_unit(self):
        """_emit_derived must not hardcode 'USD' — a derived EPS
        observation stored under USD would be unfindable for every
        downstream 'USD/shares' resolve."""
        import inspect
        src = inspect.getsource(R._emit_derived)
        self.assertNotIn("'USD'", src.replace('"USD"', ""),
                         "_emit_derived still hardcodes a USD unit")


class TestDurationClass(unittest.TestCase):
    """Quarter-band boundaries — 13/14-week quarters and 52/53-week
    years must land in the right bucket."""

    def _o(self, days, instant=False):
        from datetime import date, timedelta
        if instant:
            return {"period_start": None, "period_end": date.today(),
                    "instant": True}
        return {"period_start": date.today() - timedelta(days=days),
                "period_end": date.today(), "instant": False}

    def test_quarter_band(self):
        for d in (85, 91, 98, 105):     # 13wk and 14wk quarters
            self.assertEqual(R._dur_class(self._o(d)), "quarter")

    def test_nine_month_band(self):
        for d in (265, 273, 290):
            self.assertEqual(R._dur_class(self._o(d)), "nine_month")

    def test_annual_band_includes_53wk(self):
        for d in (350, 364, 371):
            self.assertEqual(R._dur_class(self._o(d)), "annual")

    def test_instant_is_instant(self):
        self.assertEqual(R._dur_class(self._o(0, instant=True)),
                         "instant")


class TestDerivationUnitGate(unittest.TestCase):

    def test_shares_never_derived(self):
        """Share counts are period AVERAGES — YTD/FY differencing
        produces nonsense (AAPL −30.98B vs real 15.24B caught live).
        The gate returns before any db touch."""
        from datetime import date
        self.assertIsNone(
            R._derive_quarter(None, "0000000000", ("Shares",),
                              "shares", date(2026, 9, 30), fy=None))


if __name__ == "__main__":
    unittest.main()
