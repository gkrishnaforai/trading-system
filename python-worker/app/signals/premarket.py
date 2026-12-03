"""Extended-hours session tape — the gap/drift read that journaled
RTH tape leaves dark outside 9:30–16:00 ET.

Two sessions share this machinery, journaled hourly into
session_snapshots (date, session, slot):

    'pre'   04:00–09:30 ET — slots h04..h08 + 'final': extended price
            vs the PRIOR RTH close (the overnight gap)
    'post'  16:00–20:00 ET — slots h16..h19 + 'final': extended price
            vs TODAY's RTH close (the post-close drift)
    'overnight' 20:00–04:00 ET — slots h20..h03 + 'final': Globex
            index futures (ES/NQ/RTY) drift vs the last 16:00 ET cash
            close — the only equity-direction tape live while the
            exchanges are dark. The session belongs to the trading day
            it anticipates (Tue evening + Wed early-morning both
            journal under Wednesday).

The slot drift is the signal: a gap that fades through pre-market is
weaker evidence than one that holds; an after-hours move that decays
into the evening is thinner than one that extends.

Equity legs come from yfinance extended-hours bars (prepost=True);
the overnight leg uses Globex futures hourly bars — equity extended
hours end at 20:00, futures keep trading through the night; crypto
legs are 24h changes — BTC/ETH trade through the night, so they're
the other risk-sentiment gauge live while equities sleep.

Once enough (date, session, slot, gap → day_ret) history accrues, the
gaps join base_rates as a conditioning leg — journaled first, measured
against outcomes, never asserted.
"""

import json
from datetime import datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

from app import market_clock

_ET = ZoneInfo("America/New_York")


def _pm_last(sym: str) -> Optional[float]:
    """Most recent extended-hours price for an equity ETF."""
    import yfinance as yf
    df = yf.download(sym, period="2d", interval="5m",
                     prepost=True, progress=False, timeout=30)
    if df is None or df.empty:
        return None
    closes = df["Close"]
    if hasattr(closes, "columns"):          # MultiIndex (sym,) shape
        closes = closes.iloc[:, 0]
    v = closes.dropna().iloc[-1]
    return float(v)


def _rth_close_from_series(sym: str) -> Optional[float]:
    """Last regular-session close in the extended-hours series — the
    reference for after-hours when daily_bars hasn't landed today's
    bar yet (16:00 ingestion lag)."""
    import yfinance as yf
    df = yf.download(sym, period="2d", interval="5m",
                     prepost=True, progress=False, timeout=30)
    if df is None or df.empty:
        return None
    closes = df["Close"]
    if hasattr(closes, "columns"):
        closes = closes.iloc[:, 0]
    closes = closes.dropna()
    if closes.empty:
        return None
    idx = closes.index.tz_convert(_ET)
    rth = closes[[(d.weekday() < 5
                   and market_clock.RTH_OPEN <= t < market_clock.RTH_CLOSE)
                  for d, t in zip(idx.date, idx.time)]]
    if rth.empty:
        return None
    return float(rth.iloc[-1])


def _fut_move(sym: str) -> Optional[float]:
    """Globex index-futures move vs the last 16:00 ET cash-close
    print — the overnight drift the equity tape can't see. Ref is the
    close of the last hourly bar that STARTS before the most recent
    16:00 ET anchor (the 15:00 bar closes at ~16:00)."""
    import yfinance as yf
    df = yf.download(sym, period="5d", interval="1h",
                     progress=False, timeout=30)
    if df is None or df.empty:
        return None
    closes = df["Close"]
    if hasattr(closes, "columns"):          # MultiIndex (sym,) shape
        closes = closes.iloc[:, 0]
    closes = closes.dropna()
    if len(closes) < 2:
        return None
    idx = closes.index
    idx = (idx.tz_convert(_ET) if idx.tz
           else idx.tz_localize("UTC").tz_convert(_ET))
    now = datetime.now(_ET)
    anchor = now.replace(hour=16, minute=0, second=0, microsecond=0)
    if now < anchor:
        anchor -= timedelta(days=1)
    ref_rows = closes[[t < anchor for t in idx]]
    if ref_rows.empty:
        return None
    ref = float(ref_rows.iloc[-1])
    return float(closes.iloc[-1]) / ref - 1 if ref else None


def _crypto_24h(sym: str) -> Optional[float]:
    """24h change for a 24/7 asset — the overnight risk-sentiment leg."""
    import yfinance as yf
    df = yf.download(sym, period="2d", interval="1h",
                     progress=False, timeout=30)
    if df is None or len(df) < 20:
        return None
    closes = df["Close"]
    if hasattr(closes, "columns"):
        closes = closes.iloc[:, 0]
    c = closes.dropna()
    if len(c) < 20:
        return None
    now_p, prev_p = float(c.iloc[-1]), float(c.iloc[-24])
    return now_p / prev_p - 1 if prev_p else None


def snapshot(persist: bool = True, session: str = "pre") -> dict[str, Any]:
    """Journal one extended-hours row for this session's slot.

    'pre': gap vs prior close (daily_bars latest).
    'post': move vs today's RTH close — daily_bars may lag the 16:00
    print, so it falls back to the last regular bar in the extended
    series itself.
    'overnight': Globex futures drift vs the last cash close + crypto;
    equity extended-hours ends at 20:00 so the equity legs stay dark."""
    from app.database import db
    now_et = datetime.now(_ET)
    target, slot = market_clock.journal_target(now_et, session)
    overnight = session == "overnight"

    prior: dict[str, Optional[float]] = {}
    if not overnight:
        for s in ("SPY", "QQQ", "SMH"):
            if session == "post":
                # vs the TARGET session's RTH close — daily_bars can lag
                # the 16:00 print, so fall back to the series below
                r = db.execute_query(
                    "SELECT close FROM daily_bars WHERE symbol=:s"
                    " AND date=:d", {"s": s, "d": target})
            else:
                r = db.execute_query(
                    "SELECT close FROM daily_bars WHERE symbol=:s"
                    " ORDER BY date DESC LIMIT 1", {"s": s})
            prior[s] = float(r[0]["close"]) if r else None

    legs: dict[str, dict] = {}
    if overnight:
        for s in ("ES=F", "NQ=F", "RTY=F"):
            try:
                legs[s] = {"chg": _fut_move(s)}
            except Exception:
                legs[s] = {"chg": None}
    else:
        for s in ("SPY", "QQQ", "SMH"):
            pm = None
            try:
                pm = _pm_last(s)
            except Exception:
                pass
            ref = prior[s]
            if ref is None and session == "post":
                try:
                    ref = _rth_close_from_series(s)
                except Exception:
                    ref = None
            gap = (pm / ref - 1) if (pm and ref) else None
            legs[s] = {"pm": pm, "gap": gap}

    crypto: dict[str, Optional[float]] = {}
    for s in ("BTC-USD", "ETH-USD"):
        try:
            crypto[s] = _crypto_24h(s)
        except Exception:
            crypto[s] = None

    out = {"date": target.isoformat(), "session": session, "slot": slot,
           "ts": now_et.isoformat(), "legs": legs, "crypto": crypto}
    if persist:
        db.execute_update(
            "INSERT INTO session_snapshots"
            " (date, session, slot, ts, qqq_pm, qqq_gap, spy_pm, spy_gap,"
            "  smh_pm, smh_gap, btc_chg, eth_chg,"
            "  es_chg, nq_chg, rty_chg, raw)"
            " VALUES (:d,:se,:sl,now(),:qqp,:qqg,:spp,:spg,:smp,:smg,"
            "         :bc,:ec,:es,:nq,:rty,:raw)"
            " ON CONFLICT (date, session, slot) DO UPDATE SET"
            " ts=now(), qqq_pm=:qqp, qqq_gap=:qqg, spy_pm=:spp,"
            " spy_gap=:spg, smh_pm=:smp, smh_gap=:smg,"
            " btc_chg=:bc, eth_chg=:ec,"
            " es_chg=:es, nq_chg=:nq, rty_chg=:rty, raw=:raw",
            {"d": out["date"], "se": session, "sl": slot,
             "qqp": (legs.get("QQQ") or {}).get("pm"),
             "qqg": (legs.get("QQQ") or {}).get("gap"),
             "spp": (legs.get("SPY") or {}).get("pm"),
             "spg": (legs.get("SPY") or {}).get("gap"),
             "smp": (legs.get("SMH") or {}).get("pm"),
             "smg": (legs.get("SMH") or {}).get("gap"),
             "bc": crypto["BTC-USD"], "ec": crypto["ETH-USD"],
             "es": (legs.get("ES=F") or {}).get("chg"),
             "nq": (legs.get("NQ=F") or {}).get("chg"),
             "rty": (legs.get("RTY=F") or {}).get("chg"),
             "raw": json.dumps(out, default=str)})
    return out


def latest(date: str | None = None, session: str = "pre") -> list[dict]:
    """Journaled slots for a session on a date (default today) —
    slot-over-slot drift is the firming/fading read the card renders."""
    # 'final' must sort last — 'f' < 'h' breaks plain ORDER BY slot
    _order = (" ORDER BY CASE WHEN slot='final' THEN 'z99'"
              " ELSE slot END")
    from app.database import db
    if date:
        return db.execute_query(
            "SELECT * FROM session_snapshots WHERE date=:d"
            " AND session=:se" + _order,
            {"d": date, "se": session})
    return db.execute_query(
        "SELECT * FROM session_snapshots WHERE date=CURRENT_DATE"
        " AND session=:se" + _order, {"se": session})
