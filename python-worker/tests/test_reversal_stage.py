"""reversal_stage — the independent trend-reversal classifier.
Sits beside momentum_state, never inside it: 'downtrend' +
confirmed-reversal is the upside case. Pins the four stages +
the tape-eligibility gate."""
from __future__ import annotations

from app.signals.momentum_regime import reversal_stage


def test_confirmed_needs_structure_and_confluence():
    # turning_up + 20ema reclaim + higher lows + weekly confluence
    r = reversal_stage(
        "downtrend",
        {"dip_phase": "turning_up", "ema20_reclaim": True,
         "low_streak": 2, "turn_conf": "weekly",
         "stabilization_score": 72}, "still_falling")
    assert r["stage"] == "confirmed"


def test_structure_without_confluence_is_developing():
    r = reversal_stage(
        "downtrend",
        {"dip_phase": "turning_up", "ema20_reclaim": True,
         "low_streak": 1, "turn_conf": "daily_only"}, "still_falling")
    assert r["stage"] == "developing"


def test_rs_confluence_also_confirms():
    # RS line new high substitutes for weekly stoch
    r = reversal_stage(
        "downtrend",
        {"dip_phase": "turning_up", "ema20_reclaim": True,
         "low_streak": 3, "rs_nh": True}, "still_falling")
    assert r["stage"] == "confirmed"


def test_stabilizing_is_early():
    r = reversal_stage("capitulation", {"dip_phase": "stabilizing"},
                       None)
    assert r["stage"] == "early"


def test_failed_needs_prior_turn():
    # was turning_up, now still_falling → the turn aborted
    r = reversal_stage("downtrend", {"dip_phase": "still_falling"},
                       "turning_up")
    assert r["stage"] == "failed"
    # still_falling with no prior turn → not a failed reversal,
    # just a continuing decline
    assert reversal_stage("downtrend",
                          {"dip_phase": "still_falling"},
                          "still_falling") is None
    assert reversal_stage("downtrend", {"dip_phase": "still_falling"},
                          None) is None


def test_constructive_tape_has_no_reversal():
    for st in ("uptrend", "pullback", "breakout", "basing",
               "rolling_over", "climax"):
        assert reversal_stage(st, {"dip_phase": "turning_up"},
                              None) is None


def test_recovery_is_confirmed_by_definition():
    # px reclaimed 200dma — the reversal already delivered
    r = reversal_stage("recovery", {}, "turning_up")
    assert r["stage"] == "confirmed"


def test_knife_class_tape_eligible():
    r = reversal_stage("knife", {"dip_phase": "stabilizing"}, None)
    assert r["stage"] == "early"


# ---------- extension overlay + precedence ------------------------------
# Setup and extension are orthogonal axes — a fresh 60d-high break at
# euphoric RSI is a breakout CARRYING climax_risk, not a climax. The
# critique was right that the old precedence destroyed the breakout
# information; climax keeps the non-breakout euphoria case.

from types import SimpleNamespace as NS
from app.signals.momentum_regime import classify, extension, detail


def _bars(final_close, hi60=107.0, vol=1e6):
    b = [NS(high=hi60 - i * 0.01, low=95, close=100, open=99,
            volume=vol) for i in range(80)]
    b.append(NS(high=final_close + 1, low=final_close - 2,
                close=final_close, open=final_close - 1,
                volume=vol * 3))
    return b


def test_euphoric_breakout_is_breakout_not_climax():
    tech = {"price": 114, "sma50": 100, "sma200": 90, "rsi14": 78,
            "macd_hist": 1.5, "bollinger": {"pct_b": 0.97},
            "vs_sma50": 0.14, "dd52w": -0.05}
    assert classify(tech, 1.0, _bars(114)) == "breakout"
    assert detail(tech)["extension"] == "climax_risk"


def test_euphoria_without_fresh_high_stays_climax():
    tech = {"price": 103, "sma50": 100, "sma200": 90, "rsi14": 78,
            "macd_hist": 1.5, "bollinger": {"pct_b": 0.97},
            "vs_sma50": 0.03, "dd52w": -0.05}
    assert classify(tech, 1.0, _bars(103)) == "climax"


def test_extension_bands():
    assert extension(78, 0.97, 0.14) == "climax_risk"
    assert extension(70, 0.80, 0.10) == "overextended"
    assert extension(64, 0.60, 0.05) == "extended"
    assert extension(50, 0.40, 0.00) == "normal"
    assert extension(None, None, 0.13) == "overextended"
