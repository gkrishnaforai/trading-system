"""_growth_streaks — strict-SEC "beat last year" streaks.

  A. revenue  — YoY compare on canonical quarterly income rows;
                beats/misses counted only where BOTH periods exist
  B. eps      — standalone-quarter observations only (75-105d spans;
                YTD/annual excluded, EPS isn't additive); diluted
                preferred over basic for the same period
  C. honesty  — a quarter with no prior-year comparator shrinks the
                denominator instead of pretending a miss; empty
                data → total 0, never a fake streak
  D. endpoint — the /company-health/{sym} payload carries `growth`
"""
from datetime import date

import app.api.board_api as ba


def _rows(dates_vals):
    return [{"pe": d, "v": v} for d, v in dates_vals]


class Fake:
    def __init__(self, income=None, obs=None):
        self.income = income or []
        self.obs = obs or []

    def execute_query(self, sql, params=None):
        if "income_statements" in sql:
            return self.income
        if "fact_observations" in sql:
            return self.obs
        return []


def _obs(pe, ps, v, tag="EarningsPerShareDiluted", filed="2025-01-01"):
    return {"pe": pe, "ps": ps, "v": v, "tag": tag, "filed_at": filed}


Q = [(date(2025, 9, 30), 130e6), (date(2025, 6, 30), 120e6),
     (date(2025, 3, 31), 115e6), (date(2024, 12, 31), 110e6),
     (date(2024, 9, 30), 100e6), (date(2024, 6, 30), 95e6),
     (date(2024, 3, 31), 90e6),  (date(2023, 12, 31), 80e6),
     (date(2023, 9, 30), 70e6)]


def test_revenue_yoy_beats_counted():
    r = ba._growth_streaks(Fake(income=_rows(Q)), "T", 10)
    rev = r["revenue"]
    assert rev["total"] == 5          # 9 rows, 5th-from-top has
    assert rev["beats"] == 5          # no prior-year → excluded
    assert all(q["beat"] for q in rev["quarters"])
    assert rev["quarters"][0]["prior_year_value"] == 100e6


def test_revenue_miss_detected():
    rows = [(date(2025, 9, 30), 90e6), (date(2024, 9, 30), 100e6)]
    r = ba._growth_streaks(Fake(income=_rows(rows)), "T", 10)
    assert r["revenue"]["beats"] == 0
    assert r["revenue"]["quarters"][0]["beat"] is False


def test_no_prior_year_shrinks_denominator():
    rows = [(date(2025, 9, 30), 90e6)]          # only one quarter —
    r = ba._growth_streaks(Fake(income=_rows(rows)), "T", 10)
    assert r["revenue"]["total"] == 0           # honest empty, not a
    assert r["revenue"]["beats"] == 0           # fake 0-of-1 miss


def test_eps_diluted_preferred_over_basic():
    obs = [
        _obs(date(2025, 9, 30), date(2025, 7, 1), 1.9,
             "EarningsPerShareDiluted"),
        _obs(date(2025, 9, 30), date(2025, 7, 1), 2.0,
             "EarningsPerShareBasic"),
        _obs(date(2024, 9, 30), date(2024, 7, 1), 1.8),
    ]
    r = ba._growth_streaks(Fake(obs=obs), "T", 10)
    eps = r["eps"]
    assert eps["total"] == 1 and eps["beats"] == 1
    assert eps["quarters"][0]["value"] == 1.9   # diluted, not basic 2.0


def test_eps_ytd_spans_excluded():
    obs = [
        _obs(date(2025, 9, 30), date(2025, 7, 1), 1.9),          # Q
        _obs(date(2025, 9, 30), date(2025, 1, 1), 5.0),          # 9mo
        _obs(date(2024, 9, 30), date(2024, 7, 1), 1.8),
    ]
    r = ba._growth_streaks(Fake(obs=obs), "T", 10)
    q0 = r["eps"]["quarters"][0]
    assert q0["value"] == 1.9 and len(r["eps"]["quarters"]) == 1


def test_fiscal_drift_matches_within_tolerance():
    # quarter-end shifted 8 days year over year — still YoY-paired
    rows = [(date(2025, 10, 8), 110e6), (date(2024, 9, 30), 100e6)]
    r = ba._growth_streaks(Fake(income=_rows(rows)), "T", 10)
    assert r["revenue"]["total"] == 1 and r["revenue"]["beats"] == 1


def test_empty_is_zero_not_error():
    r = ba._growth_streaks(Fake(), "T", 10)
    assert r["revenue"]["total"] == 0 and r["eps"]["total"] == 0
    assert r["definition"].startswith("beat =")


def test_endpoint_returns_growth():
    import inspect
    src = inspect.getsource(ba.company_health_symbol)
    assert '"growth"' in src and "_growth_streaks" in src
