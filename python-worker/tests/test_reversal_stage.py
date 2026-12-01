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
