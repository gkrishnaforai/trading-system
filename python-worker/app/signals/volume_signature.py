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

Two outputs, two questions: the verdict answers "is there demand?";
the entry state answers "is NOW a valid buy point?" — a name can
accumulate while too extended to enter. For accumulating names:
  breakout            above the prior 20d high on >=1.2x volume
  breakout_unconfirmed broke the level without the volume to back it
  breakout_watch      within ~3% under the prior 20d high
  pullback_ready      sitting on a defended level on light volume
  wait_pullback       extended >8% above the 20EMA — not a buy point
  recovery_watch      accumulating legs but still below the 50EMA
breakout + pullback_ready are the entry_ready states.

The journal is point-in-time, so past rows get scored: +5/+10/+20d
forward returns and max-adverse-excursion are backfilled into each
row's payload, and read() aggregates them into a live track record
(hit rate + breakout continuation) instead of a one-off backtest.
Pure daily_bars reads — zero provider calls, no LLM.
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


def _entry_state(bars: list[dict], closes: list[float],
                 vols: list[float], spot: float,
                 e8: float, e20: float, vw: Optional[float],
                 vol_dip_ok: Optional[bool]) -> dict[str, Any]:
    """Is NOW a valid buy point? — orthogonal to the demand verdict.
    A name can accumulate while too extended to enter; the advisor
    split: ACCUMULATING (demand evidence) vs ENTRY_READY (demand +
    a supported pullback or a volume-confirmed breakout)."""
    prior = bars[-21:-1]
    hi20 = max(float(b["high"] or 0) for b in prior) if prior else 0
    vb = [v for v in vols[-21:-1] if v > 0]
    relvol = (vols[-1] / (sum(vb) / len(vb))
              if vb and vols[-1] else None)
    e50 = _ema(closes, 50)[-1] if len(closes) >= 50 else None
    below = [x for x in (e8, e20, vw) if x and x <= spot]
    near_sup = bool(below) and spot <= max(below) * 1.02
    if e50 and spot < e50:
        st, line = "recovery_watch", (
            f"below 50EMA {e50:.2f} — recovery, not a leader yet")
    elif spot > hi20:
        ok = (relvol or 0) >= 1.2
        st = "breakout" if ok else "breakout_unconfirmed"
        line = (f"broke the prior 20d high {hi20:.2f} on {relvol:.1f}x"
                f" volume" + ("" if ok else
                              " — under 1.2x, unconfirmed"))
    elif spot >= hi20 * 0.97:
        st, line = "breakout_watch", (
            f"{(spot / hi20 - 1) * 100:+.1f}% vs prior 20d high"
            f" {hi20:.2f}")
    elif near_sup and vol_dip_ok is True:
        st, line = "pullback_ready", (
            f"holding {max(below):.2f} support on light volume")
    elif spot > e20 * 1.08:
        st, line = "wait_pullback", (
            f"{(spot / e20 - 1) * 100:+.1f}% above the 20EMA"
            " — extended, not a buy point")
    else:
        st, line = "watch", "mid-range — no clean setup"
    return {"state": st, "line": line,
            "relvol": round(relvol, 2) if relvol else None,
            "hi20": round(hi20, 2) if hi20 else None,
            "entry_ready": st in ("breakout", "pullback_ready")}


def compute(sym: str, bars: list[dict], flow: dict,
            benchmarks: Optional[dict[str, list[dict]]] = None,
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

    # 5 — relative strength vs sector ETF AND the broad tape (SPY).
    # bull requires leading both — a sector-only leader can just be
    # a hot group; a market laggard isn't carrying its own demand.
    if len(closes) > _RS_WIN and benchmarks:
        spr = {}
        for name, eb in benchmarks.items():
            if eb and len(eb) > _RS_WIN:
                ec = [float(b["close"]) for b in eb]
                spr[name] = (closes[-1] / closes[-_RS_WIN] - 1
                             - (ec[-1] / ec[-_RS_WIN] - 1)) * 100
        if spr:
            vals = list(spr.values())
            bull, bear = (all(v > 1 for v in vals),
                          all(v < -1 for v in vals))
            legs.append({"leg": "rs",
                         "bull": bull if (bull or bear) else None,
                         "line": " · ".join(f"{v:+.1f}pp vs {n}"
                                           for n, v in spr.items())
                                 + f" {_RS_WIN}d"})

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
    out = {"symbol": sym, "verdict": verdict,
           "score": bulls - bears, "bulls": bulls, "bears": bears,
           "spot": round(spot, 2), "legs": legs}
    if verdict == "accumulating":
        vd = next((l["bull"] for l in legs if l["leg"] == "vol_dip"),
                  None)
        out["entry"] = _entry_state(
            bars, closes, vols, spot, e8[-1], e20[-1], vw[-1], vd)
    return out


def run(symbols: list[str]) -> dict[str, Any]:
    """Nightly journal — tracked universe -> volume_signals."""
    from app.database import db
    ensure_table()
    sectors = {r["symbol"]: (r.get("sector") or "").lower()
               for r in db.execute_query(
                   "SELECT symbol, sector FROM stocks"
                   " WHERE symbol = ANY(:s)", {"s": symbols}) or []}
    etfs = sorted({_SECTOR_ETF.get(sectors.get(s, ""), "SPY")
                   for s in symbols} | {"SPY"})
    bars = _bars(symbols + etfs, _BARS)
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
            sec = _SECTOR_ETF.get(sectors.get(sym, ""), "SPY")
            bench = {b: bars.get(b)
                     for b in ({sec, "SPY"} - {None})}
            c = compute(sym, bars.get(sym) or [],
                        flows.get(sym) or {}, bench, sec)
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
    _backfill_outcomes(db)
    return {"status": "ok", "computed": n,
            "accumulating": sum(1 for r in rows
                               if r["verdict"] == "accumulating"),
            "distributing": sum(1 for r in rows
                                if r["verdict"] == "distributing")}


def _backfill_outcomes(db) -> int:
    """Score past verdicts — the live backtest. For each journaled
    row old enough to have forward tape, record close-to-close
    +5/+10/+20 session returns and max adverse excursion (lowest
    low vs the signal close). The journal is point-in-time, so this
    is honest scoring, not a curve-fit lookback."""
    rows = db.execute_query(
        "SELECT symbol, as_of FROM volume_signals"
        " WHERE as_of <= CURRENT_DATE - 10"
        " AND (payload -> 'outcomes') IS NULL"
        " ORDER BY as_of DESC LIMIT 300") or []
    done = 0
    for r in rows:
        sym, d0 = r["symbol"], r["as_of"]
        px = db.execute_query(
            "SELECT date, close, low FROM daily_bars"
            " WHERE symbol = %s AND date >= %s"
            " ORDER BY date LIMIT 26", [sym, d0]) or []
        if len(px) < 6:
            continue
        e, fw = float(px[0]["close"]), px[1:]
        if not e:
            continue
        o = {}
        for n_fwd in (5, 10, 20):
            if len(fw) >= n_fwd:
                o[f"r{n_fwd}"] = round(
                    100 * (float(fw[n_fwd - 1]["close"]) / e - 1), 2)
        lows = [_f(b.get("low")) for b in fw[:20]]
        lows = [x for x in lows if x]
        if lows:
            o["mae"] = round(100 * (min(lows) / e - 1), 2)
        db.execute_update(
            "UPDATE volume_signals SET payload = payload"
            " || CAST(:o AS jsonb)"
            " WHERE symbol = :s AND as_of = :d",
            {"o": json.dumps({"outcomes": o}),
             "s": sym, "d": d0})
        done += 1
    return done


def ensure_table() -> None:
    from app.database import db
    db.execute_update(
        "CREATE TABLE IF NOT EXISTS volume_signals ("
        " symbol TEXT NOT NULL, as_of DATE NOT NULL,"
        " verdict TEXT, score INT, payload JSONB,"
        " created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " PRIMARY KEY (symbol, as_of))")


def _median(xs: list[float]) -> Optional[float]:
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return None
    return round(xs[n // 2] if n % 2 else (xs[n // 2 - 1]
                                           + xs[n // 2]) / 2, 2)


def _track(db) -> dict[str, Any]:
    """Aggregate the backfilled outcomes — the honest answer to
    'does this signal actually work?': hit rate + median forward
    return per verdict, and continuation/failure for the entry
    states that claimed a buy point."""
    rows = db.execute_query(
        "SELECT verdict, payload FROM volume_signals"
        " WHERE payload ? 'outcomes' ORDER BY as_of DESC"
        " LIMIT 500") or []
    by_v: dict[str, list[dict]] = {}
    by_e: dict[str, list[dict]] = {}
    for r in rows:
        p = r.get("payload")
        p = (json.loads(p) if isinstance(p, str) else p) or {}
        o = p.get("outcomes") or {}
        if "r10" not in o:
            continue
        by_v.setdefault(r["verdict"], []).append(o)
        st = ((p.get("entry") or {}).get("state"))
        if st:
            by_e.setdefault(st, []).append(o)

    def agg(os: list[dict]) -> dict:
        r10 = [o["r10"] for o in os if o.get("r10") is not None]
        mae = [o["mae"] for o in os if o.get("mae") is not None]
        return {"n": len(r10),
                "r10_med": _median(r10),
                "win_pct": (round(100 * sum(1 for x in r10
                                            if x > 0) / len(r10))
                            if r10 else None),
                "mae_med": _median(mae)}

    return {"verdicts": {v: agg(o) for v, o in by_v.items()},
            "entries": {s: agg(o) for s, o in by_e.items()}}


def read() -> dict[str, Any]:
    """Latest journal day — the regime-page list + track record."""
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
    return {"symbols": out, "track": _track(db)}
