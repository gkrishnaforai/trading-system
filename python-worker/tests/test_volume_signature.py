"""volume_signature — the five-leg institutional tape read +
the entry-state second output.

Pinned behaviours:
  A. an uptrend on demand volume + light pullbacks + high closes +
     defended levels -> 'accumulating'
  B. the mirror -> 'distributing'
  C. verdict requires a core leg (flow or defenses) — 3 peripheral
     bullish legs alone stay neutral
  D. entry states: a high-volume break of the prior 20d high ->
     breakout (entry_ready); the same break on weak volume ->
     breakout_unconfirmed; extended above the 20EMA ->
     wait_pullback
  E. RS is dual-benchmark — leading the sector but lagging SPY is
     not a bull leg
"""
import random
from app.signals import volume_signature as VS


def _mk(n, drift, pull_vol=1.0, seed=7, p_up=None):
    random.seed(seed)
    out, px = [], 100.0
    for i in range(n):
        up = random.random() < (p_up if p_up is not None
                                else 0.62 if drift > 0 else 0.38)
        px *= 1 + drift
        o = px * (1 + (random.random() - 0.5) * 0.004)
        hi = o * (1 + random.random() * 0.01)
        c = (o + (hi - o) * (0.7 + random.random() * 0.3) if up
             else o - (hi - o) * (0.6 + random.random() * 0.3))
        lo = min(o, c) * (1 - random.random() * 0.006)
        v = 1e6 * (pull_vol if c < o else 1.6)
        out.append({"date": f"d{i}", "open": o, "high": hi,
                    "low": lo, "close": c, "volume": v})
    return out


def _etf(n=70):
    return [{"date": f"d{i}", "open": 100.0, "high": 100.5,
             "low": 99.5, "close": 100.0, "volume": 1e6}
            for i in range(n)]


_BENCH = {"XLK": _etf(), "SPY": _etf()}


def _breakout_tail(vol=3.0):
    """Last bar: closes above the prior 20d high on `vol`x volume."""
    bars = _mk(70, 0.002)
    hi = max(b["high"] for b in bars[-21:-1])
    c = hi * 1.02
    bars[-1] = {"date": "d69", "open": c * 0.99, "high": c * 1.005,
                "low": c * 0.985, "close": c,
                "volume": 1e6 * vol}
    return bars


def test_accumulating():
    c = VS.compute("ACC", _mk(70, 0.004),
                   {"acc_days": 4, "dist_days": 1,
                    "footprint": "accumulating"}, _BENCH, "XLK")
    assert c["verdict"] == "accumulating"
    legs = {l["leg"]: l for l in c["legs"]}
    assert legs["flow"]["bull"] is True
    assert legs["vol_dip"]["bull"] is True
    assert legs["rs"]["bull"] is True
    assert "entry" in c


def test_distributing():
    c = VS.compute("DIS", _mk(70, -0.006, pull_vol=2.2, p_up=0.3),
                   {"acc_days": 1, "dist_days": 4,
                    "footprint": "distributing"}, _BENCH, "XLK")
    assert c["verdict"] == "distributing"
    assert "entry" not in c          # entry is an accumulating-side read


def test_core_leg_required():
    # all peripheral legs bull but flow bear + no defense -> neutral
    c = VS.compute("N", _mk(70, 0.004),
                   {"acc_days": 0, "dist_days": 4,
                    "footprint": "distributing"}, _BENCH, "XLK")
    assert c["verdict"] != "accumulating"


def test_entry_breakout_confirmed():
    c = VS.compute("BO", _breakout_tail(vol=3.0),
                   {"acc_days": 4, "dist_days": 1}, _BENCH, "XLK")
    assert c["verdict"] == "accumulating"
    assert c["entry"]["state"] == "breakout"
    assert c["entry"]["entry_ready"] is True


def test_entry_breakout_unconfirmed():
    # same level break, volume under the 1.2x gate -> not ready
    c = VS.compute("BO", _breakout_tail(vol=0.8),
                   {"acc_days": 4, "dist_days": 1}, _BENCH, "XLK")
    assert c["entry"]["state"] == "breakout_unconfirmed"
    assert c["entry"]["entry_ready"] is False


def test_rs_dual_benchmark():
    # leading the sector but lagging SPY is NOT a bull leg
    spy = _etf()
    for i, b in enumerate(spy):          # SPY runs hot: +60% over 60d
        b["close"] = 100.0 * (1.01 ** i)
    c = VS.compute("MIX", _mk(70, 0.004),
                   {"acc_days": 4, "dist_days": 1},
                   {"XLK": _etf(), "SPY": spy}, "XLK")
    legs = {l["leg"]: l for l in c["legs"]}
    assert legs["rs"]["bull"] is not True
