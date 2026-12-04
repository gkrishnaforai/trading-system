"""Deterministic chart-pattern engine — the price series decides the
pattern, not the screenshot.

Stage 1 (detect): swing highs/lows on the real OHLCV series →
upper/lower boundary regressions → channel / wedge / triangle / range
classification with parallelism + touch counts.

Stage 2 (validate): duration, breakout status + volume confirmation,
primary vs short-term trend, relative strength vs SPY, market regime
(derived from SPY — cheap, deterministic).

Output is the verdict dict the writer stage (chart_read) must ground
its prose in — the LLM explains; it does not detect.
"""
import logging
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)

_FLAT = 0.0006            # per-bar normalized slope below → "flat"


def _fetch_df(sym: str, period: str = "1y"):
    """Daily OHLCV — same yf pattern as board_tracking._bars."""
    import yfinance as yf
    d = yf.download(sym, period=period, interval="1d",
                    group_by="ticker", progress=False,
                    auto_adjust=True, timeout=30)
    try:
        sub = d[sym]
    except (KeyError, TypeError):
        sub = d
    return sub.dropna(subset=["Close"])


def _swings(vals: np.ndarray, k: int = 3) -> list[tuple[int, float, str]]:
    """Local extrema: index i is a swing high/low if it dominates the
    ±k neighborhood."""
    out = []
    for i in range(k, len(vals) - k):
        w = vals[i - k:i + k + 1]
        if vals[i] >= w.max():
            out.append((i, float(vals[i]), "H"))
        if vals[i] <= w.min():
            out.append((i, float(vals[i]), "L"))
    return out


def _line(pts: list[tuple[int, float]]) -> tuple[float, float]:
    """polyfit slope/intercept of swing (index, price) points."""
    xs = np.array([p[0] for p in pts], dtype=float)
    ys = np.array([p[1] for p in pts], dtype=float)
    a, b = np.polyfit(xs, ys, 1)
    return float(a), float(b)


def _dir(slope_pct: float) -> str:
    if slope_pct > _FLAT:
        return "ASCENDING"
    if slope_pct < -_FLAT:
        return "DESCENDING"
    return "FLAT"


def _touches(vals: np.ndarray, line, idx: np.ndarray,
             tol: float = 0.012) -> int:
    """Bars that came within tol of the line value at that bar."""
    a, b = line
    return int(np.sum(np.abs(vals - (a * idx + b)) / vals < tol))


def _sr_levels(pts: list[tuple[int, float]], band: float = 0.015,
               top: int = 3) -> list[dict]:
    """Greedy price clustering of swing points → support/resistance
    levels with touch counts."""
    clusters: list[list[float]] = []
    for _, p in sorted(pts, key=lambda t: t[1]):
        for c in clusters:
            if abs(p - np.mean(c)) / np.mean(c) < band:
                c.append(p)
                break
        else:
            clusters.append([p])
    clusters.sort(key=len, reverse=True)
    return [{"price": round(float(np.mean(c)), 2), "touches": len(c)}
            for c in clusters[:top]]


def _slope_pct(closes: np.ndarray) -> float:
    a, _ = np.polyfit(np.arange(len(closes)), closes, 1)
    return float(a) / float(np.mean(closes))


def detect(df) -> Optional[dict]:
    """Stage 1+2 on a daily OHLCV frame. None when the series is too
    thin to read (new listing, bad symbol)."""
    if df is None or len(df) < 60:
        return None
    h = df["High"].to_numpy(dtype=float)
    l = df["Low"].to_numpy(dtype=float)
    c = df["Close"].to_numpy(dtype=float)
    v = df["Volume"].to_numpy(dtype=float) if "Volume" in df else None
    idx = np.arange(len(c))
    px = float(np.mean(c))

    sw = _swings(np.where(h > l, h, c))
    hi = [(i, p) for i, p, t in sw[-26:] if t == "H"][-12:]
    lo = [(i, p) for i, p, t in sw[-26:] if t == "L"][-12:]
    if len(hi) < 3 or len(lo) < 3:
        return None

    au, bu = _line(hi)
    al, bl = _line(lo)
    su, sl = au / px, al / px
    du, dl = _dir(su), _dir(sl)
    parallel = abs(su - sl) <= max(0.0004, 0.25 * max(abs(su), abs(sl)))

    if du == dl == "FLAT":
        name = "RANGE"
    elif du == "FLAT":
        name = ("ASCENDING_TRIANGLE" if dl == "ASCENDING"
                else "DESCENDING_TRIANGLE")
    elif dl == "FLAT":
        name = ("ASCENDING_TRIANGLE" if du == "ASCENDING"
                else "DESCENDING_TRIANGLE")
    elif du == dl and parallel:
        name = ("DESCENDING_CHANNEL" if du == "DESCENDING"
                else "ASCENDING_CHANNEL")
    elif du == dl:
        name = ("FALLING_WEDGE" if du == "DESCENDING"
                else "RISING_WEDGE")
    else:
        name = "SYMMETRICAL_TRIANGLE"  # converging, opposite signs

    tu = _touches(h, (au, bu), idx)
    tl = _touches(l, (al, bl), idx)
    conf = ("CONFIRMED" if (tu >= 3 and tl >= 3 and parallel
                            and name != "UNCLASSIFIED")
            else "PROVISIONAL")

    # --- stage 2: validation ----------------------------------------
    up_now, lo_now = au * idx[-1] + bu, al * idx[-1] + bl
    recent = c[-3:]
    up_hit = bool(np.all(recent > up_now * 1.003))
    dn_hit = bool(np.all(recent < lo_now * 0.997))
    bstat = ("UP_BREAK" if up_hit else "DOWN_BREAK" if dn_hit
             else "NOT_CONFIRMED")
    vol_conf = "UNKNOWN"
    if v is not None and len(v) >= 25 and bstat != "NOT_CONFIRMED":
        vol_conf = ("CONFIRMED" if np.mean(v[-5:]) >
                    1.3 * np.mean(v[-25:-5]) else "WEAK")

    primary_s = _slope_pct(c[-120:]) if len(c) >= 120 else _slope_pct(c)
    short_s = _slope_pct(c[-15:])
    primary = ("BULLISH" if primary_s > _FLAT else
               "BEARISH" if primary_s < -_FLAT else "SIDEWAYS")
    short = ("RECOVERY_ATTEMPT" if primary == "BEARISH" and
             short_s > _FLAT else
             "PULLBACK" if primary == "BULLISH" and
             short_s < -_FLAT else "ALIGNED")
    mid = (up_now + lo_now) / 2
    reversal = bool(short == "RECOVERY_ATTEMPT" and c[-1] > mid and tu >= 3)

    return {
        "pattern": {
            "detected": name,
            "classification_confidence": conf,
            "upper_boundary": du,
            "lower_boundary": dl,
            "boundaries_parallel": parallel or "NEEDS_VALIDATION",
            "touches": {"upper": tu, "lower": tl},
            "levels": _sr_levels(hi + lo),
        },
        "trend": {"primary": primary, "short_term": short,
                  "reversal_confirmed": reversal},
        "breakout": {
            "status": bstat,
            "upside_trigger": round(float(up_now), 2),
            "downside_trigger": round(float(lo_now), 2),
            "volume_confirmation": vol_conf,
        },
        "bars": len(c), "last_close": round(float(c[-1]), 2),
    }


def market_context(sym: str, df) -> dict:
    """Stage-2 context: regime + relative strength from SPY — cheap
    and deterministic (no heavyweight snapshot build)."""
    out = {"market_regime": "UNKNOWN", "relative_strength": "UNKNOWN"}
    try:
        spy = _fetch_df("SPY")
        if spy is not None and len(spy) >= 210:
            sc = spy["Close"].to_numpy(dtype=float)
            sma200, sma50 = np.mean(sc[-200:]), np.mean(sc[-50:])
            slope50 = _slope_pct(sc[-50:])
            out["market_regime"] = (
                "BULLISH" if sc[-1] > sma200 and slope50 > 0 else
                "BEARISH" if sc[-1] < sma200 and slope50 < 0 else
                "MIXED")
            n = min(60, len(sc), len(df))
            rs = (float(df["Close"].iloc[-1] / df["Close"].iloc[-n])
                  - float(sc[-1] / sc[-n])) * 100
            out["relative_strength"] = f"{rs:+.1f}% vs SPY (60d)"
    except Exception as e:
        logger.debug("chart context for %s: %s", sym, e)
    return out


def analyze(sym: str, timeframe_hint: Optional[str] = None
            ) -> Optional[dict]:
    """Full deterministic verdict for one symbol — the shape the
    writer stage must ground in."""
    tf = (timeframe_hint or "").strip() or "1Y daily"
    df = _fetch_df(sym)
    v = detect(df)
    if v is None:
        return None
    ctx = market_context(sym, df)
    v["context"] = ctx
    v["symbol"] = sym.upper()
    v["timeframe"] = tf
    v["publication"] = {"status": (
        "VERIFIED" if v["pattern"]["classification_confidence"]
        == "CONFIRMED" and ctx["market_regime"] != "UNKNOWN"
        else "REQUIRES_VALIDATION")}
    return v
