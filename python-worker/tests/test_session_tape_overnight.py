"""Overnight session tape — Globex futures drift journaled into
session_snapshots while the equity tape is dark. Verifies the wiring:
futures land in es/nq/rty columns, equity columns stay NULL for
'overnight' rows, and 'pre' rows leave the futures columns NULL."""
from __future__ import annotations

from unittest.mock import patch

from app.signals import premarket


class _DB:
    """Captures upsert params; queries return nothing."""

    def __init__(self):
        self.writes = []

    def execute_query(self, sql, params=None):
        return []

    def execute_update(self, sql, params=None):
        self.writes.append((sql, params))
        return 1


def test_overnight_journals_futures_not_equity():
    db = _DB()
    fut = {"ES=F": 0.001, "NQ=F": 0.002, "RTY=F": -0.001}
    with patch("app.database.db", db), \
         patch.object(premarket, "_fut_move", lambda s: fut[s]), \
         patch.object(premarket, "_crypto_24h", lambda s: 0.01), \
         patch.object(premarket, "_pm_last",
                      side_effect=AssertionError(
                          "equity fetch during overnight session")):
        out = premarket.snapshot(True, "overnight")
    assert out["session"] == "overnight"
    assert set(out["legs"]) == {"ES=F", "NQ=F", "RTY=F"}
    assert out["legs"]["NQ=F"]["chg"] == 0.002
    assert len(db.writes) == 1
    params = db.writes[0][1]
    assert params["es"] == 0.001
    assert params["nq"] == 0.002
    assert params["rty"] == -0.001
    assert params["bc"] == 0.01
    for k in ("qqp", "qqg", "spp", "spg", "smp", "smg"):
        assert params[k] is None, k


def test_pre_session_leaves_futures_columns_null():
    db = _DB()
    with patch("app.database.db", db), \
         patch.object(premarket, "_pm_last", lambda s: 100.0), \
         patch.object(premarket, "_crypto_24h", lambda s: 0.01), \
         patch.object(premarket, "_fut_move",
                      side_effect=AssertionError(
                          "futures fetch during pre session")):
        out = premarket.snapshot(True, "pre")
    assert out["session"] == "pre"
    assert set(out["legs"]) == {"SPY", "QQQ", "SMH"}
    params = db.writes[0][1]
    assert params["qqp"] == 100.0
    for k in ("es", "nq", "rty"):
        assert params[k] is None, k
