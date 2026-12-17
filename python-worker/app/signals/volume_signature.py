"""Volume signature — the institutional tape read.

Five deterministic legs from daily_bars (plus the symbol_flow
journal for the anomaly-day streak), composed into ONE verdict per
symbol — accumulating / distributing / neutral — with every leg
rendered as a named evidence line. A composite you can't decompose
is a black box; this one always shows its work:

  flow        acc-days minus dist-days — up-days on anomalous
              volume vs down-days (flow_footprint journal)
  vol_dip     down-day volume vs the 20d baseline — pullbacks on
              light volume = sellers exhausting, heavy = them
              pressing
  close_pos   share of recent closes in the top third of the daily
              range — institutions mark the close, not the open
  defenses    sessions that TAGGED the 8EMA, 20EMA or anchored VWAP
              (anchor = the 20d swing low) and closed back above —
              repeated defense is the machine's buy zone
  rs          60d return minus sector-ETF 60d return — leading or
              lagging the group it belongs to

Verdict: accumulating >= 3 bullish legs (flow or defenses required)
         distributing >= 3 bearish legs (flow or defenses required)
         neutral otherwise.

Nightly job (chained into `flow`) + journaled to volume_signals —
the regime page reads the journal; an empty journal lazy-evals like
metals-pulse. Pure daily_bars reads — zero provider calls, no LLM.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)

_BARS = 70                    # history pulled per symbol
_DIP_WIN, _DIP_BASE = 15, 20  # pullback window / volume baseline
_CLOSE_WIN = 15               # closes judged for top-third finishes
_DEF_WIN = 25                 # sessions scanned for support defense
_AVWAP_ANCHOR = 20            # swing-low anchor window
_TOUCH = 0.005                # tag tolerance — within 0.5% of level
_TOP = 0.66                   # top-third close threshold
_RS_WIN = 60                  # relative-strength window (sessions)

# sector -> liquid ETF proxy (same map tape_diagnosis uses)
_SECTOR_ETF = {
    "technology": "XLK", "information technology": "XLK",
    "communication services": "XLC",
    "financials": "XLF", "financial services": "XLF",
    "healthcare": "XLV", "health care": "XLV",
    "energy": "XLE", "industrials": "XLI",
    "consumer staples": "XLP", "consumer defensive": "XLP",
    "consumer discretionary": "XLY", "consumer cyclical": "XLY",
    "materials": "XLB", "basic materials": "XLB",
    "real estate": "XLRE", "utilities": "XLU",
}


def _f(v) -> Optional[float]:
    try:
        x = float(v)
        return x if x == x else None     # NaN
    except (TypeError, ValueError):
        return None


def _bars(symbols: list[str], n: int) -> dict[str, list[dict]]:
    from app.database import db
    rows = db.execute_query(
        "SELECT symbol, date, open, high, low, close, volume"
        " FROM (SELECT *, row_number() OVER (PARTITION BY symbol"
        "        ORDER BY date DESC) rn FROM daily_bars"
        "       WHERE symbol = ANY(:s)) t WHERE rn <= :n"
        " ORDER BY symbol, date", {"s": symbols, "n": n}) or []
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["symbol"], []).append(r)
    return out


def _ema(closes: list[float], n: int) -> list[float]:
    """EMA series aligned to closes (None-safe seed = SMA of first n)."""
    k = 2 / (n + 1)
    out: list[float] = []
    e = closes[0]
    for i, c in enumerate(closes):
        e = c if i == 0 else c * k + e * (1 - k)
        out.append(e)
    return out


def _avwap(bars: list[dict], anchor_i: int) -> list[Optional[float]]:
    """Anchored VWAP series from anchor_i forward (typical price)."""
    out: list[Optional[float]] = [None] * len(bars)
    pv = v = 0.0
    for i in range(anchor_i, len(bars)):
        b = bars[i]
        tp = ((b["high"] or 0) + (b["low"] or 0) + (b["close"] or 0)) / 3
        vol = b["volume"] or 0
        pv += tp * vol
        v += vol
        out[i] = pv / v if v else None
    return out


def compute(sym: str, bars: list[dict], flow: dict,
            etf_bars: Optional[list[dict]] = None,
            sector_etf: str = "SPY") -> dict[str, Any]:
    """One symbol -> {verdict, score, legs[], spot}. legs are named
    evidence — the card renders them verbatim."""
    if len(bars) < _DEF_WIN + 5:
        return {"symbol": sym, "verdict": "neutral",
                "legs": [{"leg": "data", "bull": None,
                          "line": "insufficient bars"}]}
    closes = [float(b["close"]) for b in bars]
    vols = [float(b["volume"] or 0) for b in bars]
    spot = closes[-1]
    legs: list[dict] = []

    # 1 — flow streak (journal-backed; up-days on anomalous volume)
    acc = int(flow.get("acc_days") or 0)
    dist = int(flow.get("dist_days") or 0)
    bull = acc - dist >= 2
    bear = dist - acc >= 2
    legs.append({"leg": "flow", "bull": bull if (bull or bear)
                 else None, "line":
                 f"{acc} acc / {dist} dist days"
                 + (f" — {flow['footprint']}" if flow.get("footprint")
                    else "")})

    # 2 — pullback volume vs baseline
    base = [v for v in vols[-_DIP_BASE:] if v > 0]
    dn = [v for v, b in zip(vols[-_DIP_WIN:], bars[-_DIP_WIN:])
          if float(b["close"]) < float(b["open"]) and v > 0]
    vol_dip = (sum(dn) / len(dn)) / (sum(base) / len(base)) \
        if dn and base and sum(base) else None
    if vol_dip is not None:
        legs.append({"leg": "vol_dip",
                     "bull": vol_dip < 0.9 if (vol_dip < 0.9
                                               or vol_dip > 1.1)
                     else None,
                     "line": f"down-days on {vol_dip:.1f}× avg volume"
                             + (" — light" if vol_dip < 0.9
                                else " — heavy" if vol_dip > 1.1
                                else "")})

    # 3 — close position: top-third finishes
    win = bars[-_CLOSE_WIN:]
    tops = sum(1 for b in win
               if (b["high"] or 0) > (b["low"] or 0)
               and (float(b["close"]) - float(b["low"]))
               / (float(b["high"]) - float(b["low"])) >= _TOP)
    bots = sum(1 for b in win
               if (b["high"] or 0) > (b["low"] or 0)
               and (float(b["close"]) - float(b["low"]))
               / (float(b["high"]) - float(b["low"])) <= 1 - _TOP)
    legs.append({"leg": "close_pos",
                 "bull": tops >= 8 if (tops >= 8 or bots >= 8)
                 else None,
                 "line": f"{tops}/{len(win)} closes in top third"
                         + (f", {bots} near lows" if bots >= 8
                            else "")})

    # 4 — support defense: tags of 8EMA/20EMA/AVWAP that held
    e8, e20 = _ema(closes, 8), _ema(closes, 20)
    lo_win = [float(b["low"] or 1e18) for b in bars[-_AVWAP_ANCHOR:]]
    anchor_i = len(bars) - _AVWAP_ANCHOR + lo_win.index(min(lo_win))
    vw = _avwap(bars, anchor_i)
    defs: dict[str, int] = {"8ema": 0, "20ema": 0, "avwap": 0}
    for i in range(len(bars) - _DEF_WIN, len(bars)):
        b = bars[i]
        lo, c = float(b["low"] or 0), float(b["close"])
        for name, lvl in (("8ema", e8[i]), ("20ema", e20[i]),
                          ("avwap", vw[i])):
            if lvl and lo <= lvl * (1 + _TOUCH) and c >= lvl:
                defs[name] += 1
    defended = sum(v > 0 for v in defs.values())
    hits = sum(defs.values())
    legs.append({"leg": "defenses",
                 "bull": defended >= 2 if (defended >= 2
                                          or hits == 0) else None,
                 "line": (f"defended {'/'.join(n for n, v in defs.items() if v)}"
                          f" ×{hits}" if hits else
                          "no defense — never held a level")})

    # 5 — relative strength vs sector ETF
    if len(closes) > _RS_WIN and etf_bars and len(etf_bars) > _RS_WIN:
        ec = [float(b["close"]) for b in etf_bars]
        rs = (closes[-1] / closes[-_RS_WIN] - 1
              - (ec[-1] / ec[-_RS_WIN] - 1)) * 100
        legs.append({"leg": "rs",
                     "bull": rs > 0 if abs(rs) >= 1 else None,
                     "line": f"{rs:+.1f}pp vs {sector_etf} 60d"})

    bulls = sum(1 for l in legs if l["bull"] is True)
    bears = sum(1 for l in legs if l["bull"] is False)
    by_leg = {l["leg"]: l["bull"] for l in legs}
    # the anomaly-day flow streak is the signature leg: a bearish
    # streak vetoes 'accumulating' outright (peripherals can't
    # out-vote distribution days). When flow data is absent, the
    # defense leg stands in as the demand confirmation.
    f, d = by_leg.get("flow"), by_leg.get("defenses")
    core_bull = f is True or (f is None and d is True)
    core_bear = f is False or (f is None and d is False)
    verdict = ("accumulating" if bulls >= 3 and core_bull
               else "distributing" if bears >= 3 and core_bear
               else "neutral")
    return {"symbol": sym, "verdict": verdict,
            "score": bulls - bears, "bulls": bulls, "bears": bears,
            "spot": round(spot, 2), "legs": legs}


def run(symbols: list[str]) -> dict[str, Any]:
    """Nightly journal — tracked universe -> volume_signals."""
    from app.database import db
    ensure_table()
    sectors = {r["symbol"]: (r.get("sector") or "").lower()
               for r in db.execute_query(
                   "SELECT symbol, sector FROM stocks"
                   " WHERE symbol = ANY(:s)", {"s": symbols}) or []}
    etfs = sorted({_SECTOR_ETF.get(sectors.get(s, ""), "SPY")
                   for s in symbols})
    bars = _bars(symbols + etfs, _BARS)
    etf_bars = {e: bars.get(e) for e in etfs}
    flows: dict[str, dict] = {}
    for r in db.execute_query(
            "SELECT DISTINCT ON (symbol) symbol, payload"
            " FROM symbol_flow WHERE symbol = ANY(:s)"
            " ORDER BY symbol, as_of DESC", {"s": symbols}) or []:
        p = r.get("payload")
        flows[r["symbol"]] = (json.loads(p) if isinstance(p, str)
                              else p) or {}
    rows, n = [], 0
    for sym in symbols:
        try:
            c = compute(sym, bars.get(sym) or [],
                        flows.get(sym) or {}, etf_bars.get(
                            _SECTOR_ETF.get(sectors.get(sym, ""),
                                            "SPY")),
                        _SECTOR_ETF.get(sectors.get(sym, ""), "SPY"))
            rows.append(c)
            db.execute_update(
                "INSERT INTO volume_signals (symbol, as_of, verdict,"
                " score, payload, created_at) VALUES"
                " (:s, CURRENT_DATE, :v, :sc, CAST(:p AS jsonb),"
                " now()) ON CONFLICT (symbol, as_of) DO UPDATE SET"
                " verdict=EXCLUDED.verdict, score=EXCLUDED.score,"
                " payload=EXCLUDED.payload",
                {"s": sym, "v": c["verdict"], "sc": c["score"],
                 "p": json.dumps(c)})
            n += 1
        except Exception as exc:                       # noqa: BLE001
            logger.warning("volume-sig %s: %s", sym, exc)
    return {"status": "ok", "computed": n,
            "accumulating": sum(1 for r in rows
                               if r["verdict"] == "accumulating"),
            "distributing": sum(1 for r in rows
                                if r["verdict"] == "distributing")}


def ensure_table() -> None:
    from app.database import db
    db.execute_update(
        "CREATE TABLE IF NOT EXISTS volume_signals ("
        " symbol TEXT NOT NULL, as_of DATE NOT NULL,"
        " verdict TEXT, score INT, payload JSONB,"
        " created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " PRIMARY KEY (symbol, as_of))")


def read() -> list[dict]:
    """Latest journal day — the regime-page list."""
    from app.database import db
    ensure_table()
    rows = db.execute_query(
        "SELECT symbol, verdict, score, payload FROM volume_signals"
        " WHERE as_of = (SELECT MAX(as_of) FROM volume_signals)"
        " ORDER BY score DESC", {}) or []
    out = []
    for r in rows:
        p = r.get("payload")
        d = (json.loads(p) if isinstance(p, str)
             else p) or {}
        d.setdefault("symbol", r["symbol"])
        d.setdefault("verdict", r["verdict"])
        d.setdefault("score", r["score"])
        out.append(d)
    return out
