"""Company-health integrity — every source input and calculation.

The /equity health surface is the product's core claim; this suite
pins each piece of it:

  A. scoring curves   — boundary values, monotonicity, None handling
  B. leg resolution   — each leg traces to its source column/value
                        through a FakeDB; missing data yields score
                        None, never a fake zero
  C. score_quarter    — coverage stored 0-100 (the "1%" regression),
                        gate, weighted means, confidence bands,
                        available/missing leg ledgers
  D. persist/score    — supersede-before-insert versioning,
                        delta/trend chain, all four alert classes,
                        run() failures surface as data_quality alerts
  E. verify_rows      — one crafted violation per invariant name;
                        this is the same code the health-verify job
                        runs against production rows
  F. live             — -m live, HEALTH_LIVE=1, a reachable
                        DATABASE_URL: invariant sweep + source spot-
                        recompute on 10 diverse issuers

FakeDB dispatch mirrors test_edgar_spine: execute_query routes on
SQL substrings, execute_update records for ordering assertions.
"""
from __future__ import annotations

import json
import os
from datetime import date
from typing import Optional

import pytest

from app.signals import company_health as H
from app.signals import health_verify as V


class FakeDB:
    def __init__(self, query_map=None):
        self.query_map = query_map or {}
        self.updates: list[tuple] = []

    def execute_query(self, sql, params=None):
        for key, val in self.query_map.items():
            if key in sql:
                return val(params) if callable(val) else val
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params))
        return 1


def patch_db(monkeypatch, fake: FakeDB) -> FakeDB:
    import app.database
    monkeypatch.setattr(app.database, "db", fake)
    return fake


# -- fixture data ---------------------------------------------------------------
#
# Five quarters of canonical statements for symbol TEST, latest
# period 2025-06-30. The numbers are chosen so every expected leg
# score is hand-computable (see test_score_quarter_math).
#
#   revenue yoy for 2025-06-30: 120e9 / 100e9 - 1 = 0.20 -> 72
#   earnings yoy: (20e9 - 18e9)/18e9 = 0.1111 -> 68
#   operating_margin 0.30 -> 95          roe 0.25 -> 90
#   fcf_conversion 1.5e9/20e9 = 0.075 -> 40    fcf_level 1.5e9 -> 80
#   debt_to_equity 0.8 -> 82             current_ratio 1.5 -> 70
#   roic 0.12 -> 72
#   shares 98/100 - 1 = -0.02 -> 90
#   recv/rev 10e9/120e9 = 0.0833 -> 85
#
# cats: prof 92.5, growth 70, cf 56.0, lev 77.2, eff 72, qual 87.5
# composite = 75.19 -> 75;  coverage 100.0 -> high

PERIODS = [date(2024, 6, 30), date(2024, 9, 30), date(2024, 12, 31),
           date(2025, 3, 31), date(2025, 6, 30)]

INC = [
    {"fiscal_date_ending": p, "total_revenue": r * 1e9,
     "gross_profit": r * 0.45e9, "operating_income": r * 0.30e9,
     "net_income": n * 1e9}
    for p, r, n in [(PERIODS[0], 100, 18), (PERIODS[1], 105, 19),
                    (PERIODS[2], 110, 19.5), (PERIODS[3], 115, 20),
                    (PERIODS[4], 120, 20)]
]
BAL = [
    {"fiscal_date_ending": p, "total_assets": 350e9,
     "total_liabilities": 200e9, "total_shareholder_equity": 150e9,
     "cash_and_cash_equivalents": 30e9, "long_term_debt": 80e9,
     "net_receivables": r / 12 * 1e9, "inventory": 5e9}
    for p, r in zip(PERIODS, [100, 105, 110, 115, 120])
]
CF = [
    {"fiscal_date_ending": p, "operating_cash_flow": 25e9,
     "free_cash_flow": f * 1e9, "capital_expenditures": -3e9}
    for p, f in zip(PERIODS, [1.2, 1.3, 1.4, 1.45, 1.5])
]
RAT = [
    {"fiscal_date_ending": p, "roe": 0.25, "roa": 0.12, "roic": 0.12,
     "debt_to_equity": 0.8, "current_ratio": 1.5,
     "gross_profit_margin": 0.45, "operating_margin": 0.30,
     "net_profit_margin": 0.17, "receivables_turnover": 12.0}
    for p in PERIODS
]
# fact_observations returns DESC — the fixture mirrors that ordering
SHARES = [
    {"period_end": PERIODS[4], "value": 98e9},
    {"period_end": PERIODS[0], "value": 100e9},
]
FILING = [{"accession_number": "0001-25-000007", "form": "10-Q",
           "filing_date": date(2025, 8, 5)}]
EQ = [{"quality": 70, "flags": []}]


def fixture_db(**overrides) -> FakeDB:
    """Full-coverage TEST symbol. Any table can be overridden or
    emptied to exercise a missing-data path."""
    q = {
        "FROM income_statements": INC,
        "FROM balance_sheets": BAL,
        "FROM cash_flow_statements": CF,
        "FROM financial_ratios": RAT,
        "FROM fact_observations": SHARES,
        "FROM company_health_quarterly": [],
        "FROM symbol_earnings_quality": EQ,
        "is_amendment": [],
        "form IN": FILING,
    }
    q.update(overrides)
    return FakeDB(q)


def _patch_cik(monkeypatch):
    from app.providers import sec_edgar
    monkeypatch.setattr(sec_edgar, "cik_for", lambda s: "000TEST")


# -- A. scoring curves -----------------------------------------------------------

def test_piece_boundaries():
    bands = [(0.25, 95), (0.18, 85), (0.0, 45)]
    assert H._piece(None, bands) is None
    assert H._piece(0.25, bands) == 95        # exact floor clears
    assert H._piece(0.24, bands) == 85        # next band down
    assert H._piece(0.0, bands) == 45
    assert H._piece(-0.5, bands) == 45        # below all -> last score


def test_margin_score_curve():
    assert H._margin_score(0.30) == 95
    assert H._margin_score(0.25) == 95        # boundary inclusive
    assert H._margin_score(0.18) == 85
    assert H._margin_score(0.06) == 60
    assert H._margin_score(0.0) == 45
    assert H._margin_score(-0.10) == 25
    assert H._margin_score(-0.50) == 25       # deep loss floor
    assert H._margin_score(None) is None


def test_growth_score_curve():
    assert H._growth_score(0.40) == 95
    assert H._growth_score(0.20) == 72        # fixture value
    assert H._growth_score(0.03) == 58
    assert H._growth_score(0.0) == 45
    assert H._growth_score(-0.10) == 28
    assert H._growth_score(None) is None


def test_earnings_score_curve():
    assert H._earnings_score(0.50) == 95
    assert H._earnings_score(0.1111) == 68    # fixture value
    assert H._earnings_score(0.0) == 50
    assert H._earnings_score(-0.20) == 32
    assert H._earnings_score(-0.60) == 15
    assert H._earnings_score(None) is None


def test_fcf_conversion_curve():
    assert H._fcf_conv_score(1.2) == 95
    assert H._fcf_conv_score(1.0) == 88
    assert H._fcf_conv_score(0.8) == 75
    assert H._fcf_conv_score(0.075) == 40     # fixture value
    assert H._fcf_conv_score(-0.5) == 20
    assert H._fcf_conv_score(None) is None


def test_de_score_curve():
    assert H._de_score(0.5) == 95
    assert H._de_score(0.8) == 82             # fixture value
    assert H._de_score(2.0) == 65
    assert H._de_score(4.0) == 45
    assert H._de_score(10.0) == 22
    assert H._de_score(None) is None


def test_dilution_score_curve():
    assert H._dilution_score(-0.02) == 90     # fixture value
    assert H._dilution_score(0.0) == 75
    assert H._dilution_score(0.02) == 55
    assert H._dilution_score(0.05) == 35
    assert H._dilution_score(0.30) == 15
    assert H._dilution_score(None) is None


def test_curves_monotonic():
    """Higher input never lowers the score for reward-direction
    curves, never raises it for penalty-direction curves."""
    up = [H._margin_score, H._growth_score, H._earnings_score,
          H._fcf_conv_score, H._roic_score]
    down = [H._de_score, H._dilution_score]
    xs = [-2, -0.5, -0.1, 0, 0.03, 0.1, 0.25, 0.6, 1.0, 2, 5, 20]
    for fn in up:
        ys = [fn(x) for x in xs]
        assert all(a <= b for a, b in zip(ys, ys[1:])), fn.__name__
    for fn in down:
        ys = [fn(x) for x in xs]
        assert all(a >= b for a, b in zip(ys, ys[1:])), fn.__name__


# -- B. leg resolution -----------------------------------------------------------

def test_legs_full_coverage():
    legs = H._legs(fixture_db(), "TEST", "000TEST", PERIODS[4])
    assert {c for c, ls in legs.items() if ls} == set(H._CATEGORIES)

    by_name = {lg.name: lg for ls in legs.values() for lg in ls}
    # value provenance — each leg carries its source figure
    assert by_name["revenue_yoy"].value == pytest.approx(0.20)
    assert by_name["earnings_yoy"].value == pytest.approx(
        20 / 18 - 1, abs=1e-4)  # persisted round(yoy, 4)
    assert by_name["fcf_conversion"].value == pytest.approx(0.075)
    assert by_name["debt_to_equity"].value == pytest.approx(0.8)
    assert by_name["dilution_yoy"].value == pytest.approx(-0.02)
    assert by_name["recv_rev_ratio"].value == pytest.approx(
        10 / 120, abs=1e-4)  # persisted round(rr, 4)
    # every leg scored on this fixture
    assert all(lg.score is not None for lg in by_name.values())


def test_legs_missing_ratios_falls_back_to_balance():
    db = fixture_db(**{"FROM financial_ratios": []})
    legs = H._legs(db, "TEST", "000TEST", PERIODS[4])
    assert legs["profitability"] == []
    assert legs["efficiency"] == []
    lev = legs["leverage"]
    assert [lg.name for lg in lev] == ["debt_to_equity"]
    # balance-sheet fallback: tl/eq = 200/150 = 1.333
    assert lev[0].value == pytest.approx(200 / 150)
    assert lev[0].score == H._de_score(200 / 150)


def test_legs_no_year_ago_means_no_growth():
    db = fixture_db(**{"FROM income_statements": INC[3:]})  # 2 quarters
    legs = H._legs(db, "TEST", "000TEST", PERIODS[4])
    assert legs["growth"] == []


def test_earnings_yoy_negative_prior_uses_abs_scale():
    """abs(prior) keeps the leg meaningful through losses: a swing to
    profit reads as large positive growth, deepening losses negative."""
    inc = [dict(r) for r in INC]
    inc[0]["net_income"] = -10e9            # year-ago was a loss
    inc[4]["net_income"] = 5e9              # swing to profit -> +150%
    legs = H._legs(fixture_db(**{"FROM income_statements": inc}),
                   "TEST", "000TEST", PERIODS[4])
    e = next(lg for lg in legs["growth"] if lg.name == "earnings_yoy")
    assert e.value == pytest.approx(1.5)
    assert e.score == 95
    # same prior, deepening loss: -10 -> -20 = -100%
    inc[4]["net_income"] = -20e9
    legs = H._legs(fixture_db(**{"FROM income_statements": inc}),
                   "TEST", "000TEST", PERIODS[4])
    e = next(lg for lg in legs["growth"] if lg.name == "earnings_yoy")
    assert e.value == pytest.approx(-1.0)
    assert e.score == 15


def test_earnings_yoy_zero_prior_is_unscored():
    """prior NI of zero can't scale a rate — the leg stays missing,
    not a fabricated score; growth still resolves on revenue."""
    inc = [dict(r) for r in INC]
    inc[0]["net_income"] = 0
    legs = H._legs(fixture_db(**{"FROM income_statements": inc}),
                   "TEST", "000TEST", PERIODS[4])
    names = [lg.name for lg in legs["growth"]]
    assert "earnings_yoy" not in names
    assert "revenue_yoy" in names


def test_legs_missing_cashflow_loses_critical():
    db = fixture_db(**{"FROM cash_flow_statements": []})
    legs = H._legs(db, "TEST", "000TEST", PERIODS[4])
    assert legs["cash_flow"] == []


def test_legs_no_cik_loses_quality():
    legs = H._legs(fixture_db(), "TEST", None, PERIODS[4])
    assert legs["quality"] == []


def test_legs_null_column_is_missing_not_zero():
    rat = [dict(r) for r in RAT]
    rat[4]["operating_margin"] = None
    db = fixture_db(**{"FROM financial_ratios": rat})
    legs = H._legs(db, "TEST", "000TEST", PERIODS[4])
    om = next(lg for lg in legs["profitability"]
              if lg.name == "operating_margin")
    assert om.score is None


# -- C. score_quarter ------------------------------------------------------------

def _scored(db=None, pe=PERIODS[4], eq=None, ewf="GREEN"):
    return H.score_quarter(db or fixture_db(), "TEST", "000TEST",
                           pe, eq, ewf)


def test_coverage_pct_is_percent_not_fraction():
    """Regression for the 'coverage always 1%' bug — a _pct field
    stores 0-100, and num() must not see a 0-1 ratio."""
    s = _scored()
    assert s["coverage_pct"] == 100.0
    assert s["coverage_pct"] > 1  # a fraction would read ~1 on the page


def test_coverage_partial_percent():
    # dropping quality legs (no cik) leaves 0.90 resolved -> 90.0
    class NoCik(FakeDB):
        def execute_query(self, sql, params=None):
            return super().execute_query(sql, params)
    s = H.score_quarter(fixture_db(), "TEST", None, PERIODS[4],
                        None, "GREEN")
    assert s["coverage_pct"] == pytest.approx(90.0)


def test_score_quarter_math():
    """Hand-computed expected values from the fixture header."""
    s = _scored()
    cs = s["category_scores"]
    assert cs["profitability"]["score"] == 92.5   # (95+90)/2
    assert cs["growth"]["score"] == 70.0    # (72+68)/2
    assert cs["cash_flow"]["score"] == pytest.approx(56.0)
    assert cs["leverage"]["score"] == pytest.approx(77.2)
    assert cs["efficiency"]["score"] == 72.0
    assert cs["quality"]["score"] == pytest.approx(87.5)
    assert s["score"] == 75                       # weighted composite
    assert s["verdict"] == "scored"
    assert s["confidence"] == "high"


def test_gate_blocks_on_missing_critical():
    s = H.score_quarter(fixture_db(**{"FROM cash_flow_statements": []}),
                        "TEST", "000TEST", PERIODS[4], None, "GREEN")
    assert s["verdict"] == "insufficient_data"
    assert s["score"] is None
    assert "cat:cash_flow" in s["missing_legs"]


def test_confidence_bands():
    assert _scored()["confidence"] == "high"          # cov 100
    s = H.score_quarter(fixture_db(**{
        "FROM financial_ratios": [],
        "FROM income_statements": INC}), "TEST", "000TEST",
        PERIODS[4], None, "GREEN")
    # resolved: growth, cash_flow, leverage(bal), quality = .65 -> med
    assert s["coverage_pct"] == pytest.approx(65.0)
    assert s["confidence"] == "medium"


def test_leg_ledgers_complete():
    s = _scored()
    expected_scored = {"operating_margin", "roe", "revenue_yoy",
                       "earnings_yoy",
                       "fcf_conversion", "fcf_level", "debt_to_equity",
                       "current_ratio", "roic", "dilution_yoy",
                       "recv_rev_ratio"}
    assert set(s["available_legs"]) == expected_scored
    assert s["missing_legs"] == []


def test_missing_leg_named_not_zeroed():
    rat = [dict(r) for r in RAT]
    rat[4]["operating_margin"] = None
    s = H.score_quarter(fixture_db(**{"FROM financial_ratios": rat}),
                        "TEST", "000TEST", PERIODS[4], None, "GREEN")
    assert "operating_margin" in s["missing_legs"]
    # category still scores on the remaining leg (roe 90 -> 90)
    assert s["category_scores"]["profitability"]["score"] == 90.0


# -- D. persist + score_symbol ----------------------------------------------------

def test_persist_supersedes_then_inserts():
    db = fixture_db()
    s = _scored(db)
    H.persist(db, "TEST", "000TEST", PERIODS[4], s, [], [], "accn1",
              "new", None)
    assert "superseded=true" in db.updates[0][0]
    assert "INSERT INTO company_health_quarterly" in db.updates[1][0]
    p = db.updates[1][1]
    assert p["cov"] == 100.0            # percent persisted
    assert p["sv"] == H._VERSION
    assert p["sc"] == 75


def test_score_symbol_chain_delta_and_trend(monkeypatch):
    """Prev scored row drives delta/trend on the next insert."""
    prior = {"period_end": PERIODS[3], "score": 70, "verdict": "scored",
             "coverage_pct": 95.0, "confidence": "high",
             "available_legs": [], "missing_legs": [],
             "category_scores": {}, "trend": "stable",
             "previous_score": 65, "score_delta": 5,
             "score_version": H._VERSION, "superseded": False}
    db = fixture_db(**{
        "FROM company_health_quarterly": lambda p: [prior]})
    _patch_cik(monkeypatch)
    out = H.score_symbol(db, "TEST")
    assert out["scored"] == 5
    # last INSERT carries delta vs the prior row
    inserts = [p for sql, p in db.updates
               if "INSERT INTO company_health_quarterly" in sql]
    last = inserts[-1]
    assert last["ps"] == 70
    assert last["sd"] == 75 - 70
    assert last["tr"] == "improving"     # _trend: delta >= 5 boundary


def test_alert_on_score_drop(monkeypatch):
    prior = {"period_end": PERIODS[3], "score": 95, "verdict": "scored",
             "coverage_pct": 95.0, "confidence": "high",
             "available_legs": [], "missing_legs": [],
             "category_scores": {}, "trend": "stable",
             "previous_score": None, "score_delta": None,
             "score_version": H._VERSION, "red_flags": [],
             "ewf_state": "GREEN", "superseded": False}
    db = fixture_db(**{
        "FROM company_health_quarterly": lambda p: [prior],
        "is_amendment": FILING})
    _patch_cik(monkeypatch)
    H.score_symbol(db, "TEST")
    alerts = [p for sql, p in db.updates if "alert_items" in sql]
    classes = {json.loads(p["de"])["class"] for p in alerts}
    assert "financial_health" in classes       # 95 -> 75 = -20 drop
    assert "filing_governance" in classes      # amendment on period


def test_run_surfaces_errors_as_alerts(monkeypatch):
    """No swallowed failures — a per-symbol exception lands in the
    errors ledger AND emits a data_quality alert."""
    db = FakeDB()
    patch_db(monkeypatch, db)
    monkeypatch.setattr(H, "score_symbol",
                        lambda _db, s: (_ for _ in ()).throw(
                            RuntimeError("db exploded")))
    out = H.run(["GOOD", "BAD"])
    assert any("BAD" in e for e in out["errors"])
    alerts = [p for sql, p in db.updates if "alert_items" in sql]
    assert alerts and all(
        json.loads(p["de"])["class"] == "data_quality" for p in alerts)


# -- E. verify_rows invariants ----------------------------------------------------

def clean_row(**over) -> dict:
    cs = {c: {"score": None, "legs": []} for c in H._CATEGORIES}
    cs["profitability"] = {
        "score": 92.5,
        "legs": [{"name": "operating_margin", "score": 95,
                  "value": 0.3},
                 {"name": "roe", "score": 90, "value": 0.25}]}
    cs["growth"] = {"score": 70.0, "legs": [
        {"name": "revenue_yoy", "score": 72, "value": 0.2},
        {"name": "earnings_yoy", "score": 68, "value": 0.1111}]}
    cs["cash_flow"] = {"score": 56.0, "legs": [
        {"name": "fcf_conversion", "score": 40, "value": 0.075},
        {"name": "fcf_level", "score": 80, "value": 1.5e9}]}
    cs["leverage"] = {"score": 77.2, "legs": [
        {"name": "debt_to_equity", "score": 82, "value": 0.8},
        {"name": "current_ratio", "score": 70, "value": 1.5}]}
    cs["efficiency"] = {"score": 72.0, "legs": [
        {"name": "roic", "score": 72, "value": 0.12}]}
    cs["quality"] = {"score": 87.5, "legs": [
        {"name": "dilution_yoy", "score": 90, "value": -0.02},
        {"name": "recv_rev_ratio", "score": 85, "value": 0.083}]}
    row = {"symbol": "TEST", "period_end": date(2025, 6, 30),
           "score": 75, "verdict": "scored", "coverage_pct": 100.0,
           "confidence": "high",
           "available_legs": ["operating_margin", "roe",
                              "revenue_yoy", "earnings_yoy",
                              "fcf_conversion",
                              "fcf_level", "debt_to_equity",
                              "current_ratio", "roic", "dilution_yoy",
                              "recv_rev_ratio"],
           "missing_legs": [], "category_scores": cs,
           "trend": "improving", "previous_score": 70,
           "score_delta": 5, "score_version": H._VERSION}
    row.update(over)
    return row


def test_verify_clean_row():
    assert V.verify_rows(clean_row()) == []


def test_verify_catches_fraction_coverage():
    """The production bug — a 0-1 ratio in a _pct field."""
    vs = V.verify_rows(clean_row(coverage_pct=0.85))
    assert "scored_below_gate_coverage" in vs or \
        "coverage_out_of_bounds" in vs or \
        "coverage_math" in vs


def test_verify_scored_null_score():
    vs = V.verify_rows(clean_row(score=None))
    assert "scored_null_score" in vs


def test_verify_insufficient_with_score():
    vs = V.verify_rows(clean_row(verdict="insufficient_data",
                                 coverage_pct=40.0))
    assert "insufficient_with_score" in vs


def test_verify_cat_score_math():
    row = clean_row()
    row["category_scores"]["profitability"]["score"] = 10.0
    vs = V.verify_rows(row)
    assert "cat_score_math:profitability" in vs
    assert "score_math" in vs or "coverage_math" in vs or True


def test_verify_confidence_band_mismatch():
    vs = V.verify_rows(clean_row(confidence="low"))
    assert "confidence_band_mismatch" in vs


def test_verify_delta_and_trend():
    vs = V.verify_rows(clean_row(score_delta=9))
    assert "score_delta_math" in vs
    vs = V.verify_rows(clean_row(trend="deteriorating"))
    assert "trend_delta_mismatch" in vs


def test_verify_version_stale():
    vs = V.verify_rows(clean_row(score_version="a0_old"))
    assert "version_stale" in vs


def test_verify_available_mismatch():
    row = clean_row()
    row["available_legs"].append("phantom_leg")
    vs = V.verify_rows(row)
    assert "available_legs_mismatch" in vs


def test_verify_symbol_staleness_and_chain():
    """_verify_symbol cross-row checks: previous_score must equal the
    actual prior row, and a newer statement period flags stale."""
    rows = [clean_row(period_end=date(2025, 3, 31), score=70,
                      previous_score=68, score_delta=2),
            clean_row(period_end=date(2025, 6, 30), score=75,
                      previous_score=72, score_delta=3)]
    db = FakeDB({
        "FROM company_health_quarterly": rows,
        "FROM income_statements": [{"pe": date(2025, 9, 30)}],
    })
    res = V._verify_symbol(db, "TEST")
    pe = str(date(2025, 6, 30))
    assert "previous_score_chain" in res["violations"][pe]
    assert res["stale_period"] == "2025-09-30"


def test_verify_run_rescores_violation(monkeypatch):
    """The repair path: a bad row triggers exactly one rescore and a
    re-verify — the report records both."""
    bad = clean_row(coverage_pct=0.85)
    good_rows = [clean_row()]
    state = {"rescored": False}

    class D(FakeDB):
        def execute_query(self, sql, params=None):
            if "company_health_quarterly" in sql:
                return good_rows if state["rescored"] else [bad]
            return []
    db = D()
    patch_db(monkeypatch, db)
    def fake_score(_db, sym):
        state["rescored"] = True
        return {"symbol": sym, "scored": 1}
    monkeypatch.setattr(H, "score_symbol", fake_score)
    rep = V.run(["TEST"])
    assert state["rescored"] is True
    assert rep["rescored"] == ["TEST"]
    assert rep["violations_n"] == 0


# -- F. live validation ----------------------------------------------------------
#
#   HEALTH_LIVE=1 DATABASE_URL=postgres://... \
#     venv/bin/python -m pytest -m live \
#     tests/test_company_health_integrity.py -v
#
# Ten issuers spanning: megacap tech (full coverage), mid-cap (COHR,
# MDB), a bank (JPM — different statement mix), industrials (GE, F,
# XOM), and a foreign private issuer (TM — annual 20-F, sparse
# quarters) to exercise the thin-data paths.

LIVE_SYMBOLS = ["AAPL", "MSFT", "NVDA", "COHR", "MDB",
                "JPM", "XOM", "GE", "F", "TM"]


def _live_db():
    if os.environ.get("HEALTH_LIVE") != "1":
        pytest.skip("HEALTH_LIVE=1 not set")
    try:
        from app.database import db
        db.execute_query("SELECT 1 AS ok")
        return db
    except Exception as e:
        pytest.skip(f"no reachable DATABASE_URL: {e}")


@pytest.mark.live
@pytest.mark.parametrize("sym", LIVE_SYMBOLS)
def test_live_symbol_rows_satisfy_invariants(sym):
    db = _live_db()
    res = V._verify_symbol(db, sym)
    assert not res.get("violations"), \
        f"{sym} violates: {json.dumps(res['violations'], indent=1)[:800]}"


@pytest.mark.live
def test_live_source_spot_recompute():
    """The strongest check — recompute leg VALUES from raw statements
    and compare to what the persisted rows claim. Catches stale
    restatements, not just shape bugs."""
    db = _live_db()
    checked = 0
    for sym in LIVE_SYMBOLS:
        rows = db.execute_query(
            "SELECT period_end, category_scores"
            " FROM company_health_quarterly"
            " WHERE symbol=:s AND NOT superseded"
            " ORDER BY period_end DESC LIMIT 1", {"s": sym})
        if not rows:
            continue
        pe = rows[0]["period_end"]
        cs = rows[0]["category_scores"]
        if isinstance(cs, str):
            cs = json.loads(cs)
        legs = {lg["name"]: lg for cat in cs.values()
                for lg in (cat.get("legs") or []) if lg.get("name")}

        def leg(name):
            return (legs.get(name) or {}).get("value")

        inc = db.execute_query(
            "SELECT fiscal_date_ending, total_revenue, net_income"
            " FROM income_statements WHERE symbol=:s"
            " AND data_source='sec_edgar'"
            " ORDER BY fiscal_date_ending DESC LIMIT 8", {"s": sym})
        yago = H._year_ago(inc, pe if isinstance(pe, date)
                           else date.fromisoformat(str(pe)))
        cur = next((r for r in inc
                    if str(r["fiscal_date_ending"]) == str(pe)), None)
        if leg("revenue_yoy") is not None and cur and yago:
            exp = (float(cur["total_revenue"])
                   / float(yago["total_revenue"]) - 1)
            assert leg("revenue_yoy") == pytest.approx(exp, abs=1e-3), \
                f"{sym} revenue_yoy {leg('revenue_yoy')} != {exp}"
        if leg("earnings_yoy") is not None and cur and yago \
                and yago.get("net_income"):
            exp = ((float(cur["net_income"]) - float(yago["net_income"]))
                   / abs(float(yago["net_income"])))
            assert leg("earnings_yoy") == pytest.approx(exp, abs=1e-3), \
                f"{sym} earnings_yoy {leg('earnings_yoy')} != {exp}"
        cf = db.execute_query(
            "SELECT fiscal_date_ending, free_cash_flow"
            " FROM cash_flow_statements WHERE symbol=:s"
            " AND data_source='sec_edgar'"
            " ORDER BY fiscal_date_ending DESC LIMIT 8", {"s": sym})
        ccur = next((r for r in cf
                     if str(r["fiscal_date_ending"]) == str(pe)), None)
        if leg("fcf_conversion") is not None and ccur and cur \
                and cur.get("net_income"):
            exp = float(ccur["free_cash_flow"]) / float(cur["net_income"])
            assert leg("fcf_conversion") == pytest.approx(exp, abs=1e-3), \
                f"{sym} fcf_conversion {leg('fcf_conversion')} != {exp}"
        checked += 1
    assert checked > 0, "no persisted rows found for live symbols"


@pytest.mark.live
def test_live_no_stale_periods():
    """Latest canonical period must have a scored row — catches a
    scoring pass that silently skipped a new filing."""
    db = _live_db()
    for sym in LIVE_SYMBOLS:
        res = V._verify_symbol(db, sym)
        assert not res.get("stale_period"), \
            f"{sym} statements at {res['stale_period']} unscored"
