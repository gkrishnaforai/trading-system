"""volume_signature — the five-leg institutional tape read.

Pinned behaviours:
  A. an uptrend on demand volume + light pullbacks + high closes +
     defended levels -> 'accumulating'
  B. the mirror -> 'distributing'
  C. verdict requires a core leg (flow or defenses) — 3 peripheral
     bullish legs alone stay neutral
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


def test_accumulating():
    c = VS.compute("ACC", _mk(70, 0.004),
                   {"acc_days": 4, "dist_days": 1,
                    "footprint": "accumulating"}, _etf(), "XLK")
    assert c["verdict"] == "accumulating"
    legs = {l["leg"]: l for l in c["legs"]}
    assert legs["flow"]["bull"] is True
    assert legs["vol_dip"]["bull"] is True
    assert legs["rs"]["bull"] is True


def test_distributing():
    c = VS.compute("DIS", _mk(70, -0.006, pull_vol=2.2, p_up=0.3),
                   {"acc_days": 1, "dist_days": 4,
                    "footprint": "distributing"}, _etf(), "XLK")
    assert c["verdict"] == "distributing"


def test_core_leg_required():
    # all peripheral legs bull but flow bear + no defense -> neutral
    c = VS.compute("N", _mk(70, 0.004),
                   {"acc_days": 0, "dist_days": 4,
                    "footprint": "distributing"}, _etf(), "XLK")
    assert c["verdict"] != "accumulating"
