"""SEC↔FMP parity — live 5-stock verification harness.

Runs the REAL dual-source pipeline for 5 issuers covering the fiscal-
calendar edge cases (Sep-FY, Jun-FY, Jan-FY, Dec-FY calendar, and a
bank — the taxonomy stress case):

    EDGAR companyfacts → fact_observations → edgar_resolver
        → canonical rows (data_source='sec_edgar')
    FMP statement endpoints → fundamental_quarterly journal
    compare_period() diffs every shared (symbol, period_end, field)

    MP_SEC_VERIFY=1 pytest tests/test_sec_fmp_parity_live.py -v -s

The assertions verify the MECHANISM, not universal agreement — JPM's
bank-taxonomy revenue legitimately diverges, and a restatement can
move a dollar figure. What must hold: checks actually ran, the
resolver's new fields (EPS, shares, SBC, D&A) land as non-NULL, and
the core dollar fields agree at a high rate on industrial filers.
"""
from __future__ import annotations

import os
import unittest
from collections import Counter

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("MP_SEC_VERIFY") != "1",
    reason="live EDGAR+FMP integration — run with MP_SEC_VERIFY=1")

SYMBOLS = ["AAPL", "MSFT", "NVDA", "GOOGL", "JPM"]


class _DB:
    db = None

    @classmethod
    def get(cls):
        if cls.db is None:
            from app.database import init_database, db
            init_database()
            cls.db = db
        return cls.db


class TestSecFmpParityLive(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.db = _DB.get()
        from app.signals import edgar_facts, edgar_resolver, \
            fundamental_journal
        from app.providers.financial_modeling_prep.client import \
            EnhancedFMPClient
        from app.validators.sec_fmp_parity import compare_period, \
            FIELD_SPECS
        cls.compare_period = compare_period
        cls.field_specs = FIELD_SPECS
        fmp = EnhancedFMPClient.from_settings()

        cls.diffs: dict[str, list] = {}
        for sym in SYMBOLS:
            edgar_facts.load_symbol(cls.db, sym)
            r = edgar_resolver.load_statements(sym)
            assert r["quarters"] >= 4, \
                f"{sym} resolved only {r['quarters']} quarters"
            fundamental_journal.journal_symbol(fmp, sym)

            sec: dict[str, dict] = {"income": {}, "balance": {},
                                    "cashflow": {}}
            for key, table in (("income", "income_statements"),
                               ("balance", "balance_sheets"),
                               ("cashflow", "cash_flow_statements")):
                for row in cls.db.execute_query(
                        f"SELECT * FROM {table} WHERE symbol=:s"
                        " AND data_source='sec_edgar'", {"s": sym}):
                    sec[key][str(row["fiscal_date_ending"])] = row
            fmp_rows = {str(r["period_end"]): r for r in
                        cls.db.execute_query(
                            "SELECT * FROM fundamental_quarterly"
                            " WHERE symbol=:s", {"s": sym})}
            periods = set().union(*[set(t) for t in sec.values()])
            periods &= set(fmp_rows)
            cls.diffs[sym] = [
                d for pe in sorted(periods)
                for d in compare_period(
                    sym, pe,
                    {k: t.get(pe) or {} for k, t in sec.items()},
                    fmp_rows[pe])]

    def test_a_checks_actually_ran(self):
        total = sum(
            1 for diffs in self.diffs.values() for d in diffs
            if d["status"] != "both_missing")
        self.assertGreater(total, 150,
                           f"only {total} field checks across 5 "
                           "symbols — pipeline produced nothing")

    def test_b_new_fields_resolved(self):
        """The P1 extension must land: eps_diluted per income row,
        SBC/D&A per cash-flow row — non-NULL for ≥4 quarters."""
        for sym in SYMBOLS:
            inc = self.db.execute_query(
                "SELECT eps_diluted, diluted_shares"
                " FROM income_statements WHERE symbol=:s"
                " AND data_source='sec_edgar'"
                " ORDER BY fiscal_date_ending DESC LIMIT 8",
                {"s": sym})
            self.assertGreaterEqual(len(inc), 4,
                                    f"{sym} canonical income rows")
            eps_n = sum(1 for r in inc if r["eps_diluted"] is not None)
            self.assertGreaterEqual(
                eps_n, 4, f"{sym} eps_diluted resolved {eps_n}/"
                          f"{len(inc)} quarters")
            cf = self.db.execute_query(
                "SELECT stock_based_compensation,"
                " depreciation_and_amortization"
                " FROM cash_flow_statements WHERE symbol=:s"
                " AND data_source='sec_edgar'"
                " ORDER BY fiscal_date_ending DESC LIMIT 8",
                {"s": sym})
            sbc_n = sum(1 for r in cf
                        if r["stock_based_compensation"] is not None)
            da_n = sum(1 for r in cf
                       if r["depreciation_and_amortization"]
                       is not None)
            self.assertGreaterEqual(sbc_n, 4,
                                    f"{sym} sbc resolved {sbc_n}"
                                    f"/{len(cf)}")
            self.assertGreaterEqual(da_n, 4,
                                    f"{sym} d&a resolved {da_n}"
                                    f"/{len(cf)}")

    def test_c_core_dollar_parity_industrials(self):
        """revenue / assets / OCF — same reported facts, so the
        industrial filers should agree ≥90% of the time. JPM excluded:
        bank revenue splits across interest taxonomies — that's the
        known-divergent case the findings are FOR."""
        for sym in ("AAPL", "MSFT", "NVDA", "GOOGL"):
            core = [d for d in self.diffs[sym]
                    if d["field"] in ("total_revenue",
                                      "total_assets",
                                      "operating_cash_flow")
                    and d["status"] in ("match", "divergent")]
            self.assertTrue(core, f"{sym} no core checks")
            hits = sum(1 for d in core if d["status"] == "match")
            rate = hits / len(core)
            self.assertGreaterEqual(
                rate, 0.9,
                f"{sym} core parity {rate:.0%} "
                f"({hits}/{len(core)}): "
                + "; ".join(f"{d['field']}@{d['period_end']} "
                            f"sec={d['sec']} fmp={d['fmp']}"
                            for d in core
                            if d["status"] == "divergent"))

    def test_d_report(self):
        """Always-print summary — the artifact you read to judge
        cutover readiness. Asserts only that it rendered."""
        print("\n=== SEC↔FMP parity report ===")
        for sym in SYMBOLS:
            c = Counter(d["status"] for d in self.diffs[sym])
            checked = c["match"] + c["divergent"] + c["sec_missing"] \
                + c["fmp_missing"]
            rate = (c["match"] / checked) if checked else 0
            print(f"  {sym}: {c['match']}/{checked} match "
                  f"({rate:.0%}) | divergent {c['divergent']} | "
                  f"sec_missing {c['sec_missing']} | "
                  f"fmp_missing {c['fmp_missing']}")
            for d in self.diffs[sym]:
                if d["status"] == "divergent":
                    print(f"    ⚠ {d['field']}@{d['period_end']}: "
                          f"sec={d['sec']} fmp={d['fmp']} "
                          f"({d.get('diff_pct', 0):+.1%})")
        self.assertTrue(self.diffs)


if __name__ == "__main__":
    unittest.main()
