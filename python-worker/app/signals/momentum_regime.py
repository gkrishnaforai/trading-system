"""Canonical momentum-regime flag — ONE classifier, ONE stored state
per symbol, read by every surface (Options scan/verdict, Market Movers
boards, 5x Scout, the LEAPS book).

Why this exists: three places were independently reconstructing the
same tape picture (_direction, the backtest _phase, per-page tech
reads). A persisted flag makes the state visible at the symbol level
("what regime is NVDA in right now?") instead of only inside a screen.

Deterministic, stateless per-bar — sequence state (cooldowns, ladders)
lives in leaps_positions, NOT here. Written by:
  - tracked_phase_scan (already pulls bars for ~400 symbols — free)
  - compute_flywheel (per-symbol whenever a symbol is refreshed)
  - refresh_momentum_all() for board-wide/eval-tail batch updates

States (precedence order top→bottom — first match wins):
  climax        rsi≥75 or %B>0.95            euphoria — trim, no entries
  knife         washed & hist<0 & %B<0.35    still collapsing — wait
  capitulation  not uptrend & (rsi≤30 or %B≤0.05)  deep wash, no trend
  breakout      fresh 60d-high close & hist>0      momentum igniting
  breakdown     fresh 60d-low close & hist<0       momentum collapsing
  rolling_over  extended-ish & fresh hist<0 crack  first exhaustion
  pullback      uptrend & washed & stabilizing     THE dip-buy zone
  basing        tight 20d range & |vs50|<4%        coiling — wait
  downtrend     px<s200                            trend broken
  recovery      px>s200 but s50<s200               early turn repair
  uptrend       px>s200 & s50>s200                 healthy trend
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

import pandas as pd

logger = logging.getLogger(__name__)

# state → (emoji, one-line user guidance). The "actions" language
# mirrors the options verdicts so every surface speaks the same words.
STATES = {
    "climax":       ("🔥", "euphoria — trim calls, enter nothing new"),
    "breakout":     ("🚀", "momentum igniting — calls OK if not "
                           "chasing >5% above the break"),
    "uptrend":      ("📈", "healthy trend — hold calls; new entries "
                           "only on pullbacks"),
    "recovery":     ("🌱", "reclaimed 200dma — early turn; small "
                           "starter calls OK"),
    "basing":       ("😴", "coiling in a tight range — wait for the "
                           "break to pick a side"),
    "pullback":     ("🟢", "washed inside uptrend — THE call-buy zone"),
    "rolling_over": ("🟠", "extended + fresh momentum crack — puts "
                           "eligible (cyclicals) / trim calls"),
    "knife":        ("🔪", "still collapsing — no calls; puts are "
                           "late. Let it base"),
    "capitulation": ("💥", "deep wash with trend broken — watch for "
                           "stabilization before calls"),
    "breakdown":    ("⬇️", "fresh 60d low — momentum collapsing; "
                           "puts are late, calls forbidden"),
    "downtrend":    ("📉", "below 200dma — 'on sale' vs 'broken' is "
                           "unknowable on tape; both sides blocked"),
    "unknown":      ("⚪", "insufficient data"),
}

# state → the deterministic rule that fires it (precedence order in
# classify: violence & climax first, extremes before trend). These are
# the hover-tooltips — the 'when does a stock show X' answers.
_STATE_TRIGGERS = {
    "climax": "RSI≥75 or %B>0.95 without a fresh 60d high "
              "(a 60d-high break at those levels shows breakout "
              "+ climax_risk extension instead)",
    "knife": "washed dip + MACD hist<0 + %B<0.35",
    "capitulation": "trend broken + RSI≤30 or %B≤0.05",
    "breakout": "close above prior 60d high + MACD hist>0 "
                "(check extension — RSI≥75 rides along as climax_risk)",
    "breakdown": "close below prior 60d low + MACD hist<0",
    "rolling_over": "extended + fresh MACD-hist crack",
    "pullback": "uptrend + washed dip stabilizing",
    "basing": "20d range <12% + within 4% of 50dma",
    "downtrend": "price below 200dma",
    "recovery": "reclaimed 200dma, 50dma still below it",
    "uptrend": "px>200dma & 50dma>200dma",
    "unknown": "insufficient data",
}

# dip_phase → what the label means inside a decline
_DIP_TIPS = {
    "still_falling": "sellers in control — no repair legs firing yet",
    "stabilizing": "first repair legs — sellers weakening, "
                   "no structure yet",
    "turning_up": "≥3 healing legs — buyers gaining control "
                  "inside the dip",
    "confirmed": "the dip resolved up — repair delivered",
}


def state_tip(state: Optional[str]) -> Optional[str]:
    """Hover text for a momentum_state chip: the deterministic trigger
    rule + the action guidance, e.g. 'climax — RSI≥75 or %B>0.95 →
    euphoria; trim, enter nothing'. The live values already sit on the
    panel; this answers 'when does this state fire'."""
    if not state:
        return None
    trig = _STATE_TRIGGERS.get(state)
    guide = (STATES.get(state) or ("", ""))[1]
    if trig and guide:
        return f"{trig} → {guide}"
    return guide or trig


def dip_tip(phase: Optional[str]) -> Optional[str]:
    """Hover text for a dip_phase chip — direction-of-travel inside
    the decline, scored from the dip_health legs."""
    return _DIP_TIPS.get(phase or "")


def classify(tech: dict, hist_prev: Optional[float],
             bars=None, dip: Optional[dict] = None) -> str:
    """tech = _technicals(bars) output; hist_prev = _macd_hist_prev.
    bars optional — enables fresh-high/low detection (breakout/
    breakdown) when provided. dip = dip_health() output when the
    caller computed it — lets the capitulation gate see the
    down-day volume climax (vol_dip), not just price position."""
    px, s50, s200 = tech.get("price"), tech.get("sma50"), \
        tech.get("sma200")
    rsi, hist = tech.get("rsi14"), tech.get("macd_hist")
    pct_b = (tech.get("bollinger") or {}).get("pct_b")
    dd, vs50 = tech.get("dd52w"), tech.get("vs_sma50")
    if not all([px, s50, s200]) or rsi is None or hist is None:
        return "unknown"

    up = px > s200 and s50 > s200
    extended = (pct_b is not None and pct_b > 0.9) or rsi >= 68 \
        or (vs50 is not None and vs50 > 0.12)
    washed = (dd is not None and dd <= -0.15) or rsi <= 40 \
        or (pct_b is not None and pct_b < 0.25)
    knife = hist < 0 and (pct_b is not None and pct_b < 0.35)
    fresh_stall = hist < 0 and hist_prev is not None \
        and hist_prev >= 0
    stabilizing = hist_prev is None or hist > hist_prev

    # range compression → basing (20d high-low span < 12% of price)
    tight = False
    if bars is not None and len(bars) >= 20:
        rng = (max(b.high for b in bars[-20:])
               - min(b.low for b in bars[-20:])) / px
        tight = rng < 0.12 and abs(vs50 or 0) < 0.04

    # fresh 60d extreme closes → breakout / breakdown
    hi60 = lo60 = None
    if bars is not None and len(bars) >= 61:
        hi60 = max(b.high for b in bars[-61:-1])
        lo60 = min(b.low for b in bars[-61:-1])

    # --- precedence: structural extremes before extension — a fresh
    # 60d-high break at RSI 78 is a breakout carrying climax_risk
    # extension, not a climax. Extension lives in detail.extension as
    # an overlay; climax keeps the non-breakout euphoria case (the
    # snap-back / rolling overshoot with no new high behind it). ---
    if hi60 is not None and px >= hi60 and hist > 0:
        return "breakout"
    if lo60 is not None and px <= lo60 and hist < 0:
        return "breakdown"
    if rsi >= 75 or (pct_b is not None and pct_b > 0.95):
        return "climax"
    if up and washed and knife:
        return "knife"
    if not up and (rsi <= 30 or (pct_b is not None and pct_b <= 0.05)):
        return "capitulation"
    if up and washed and not stabilizing and (
            rsi <= 38 or (pct_b is not None and pct_b <= 0.2)
            or (vs50 is not None and vs50 <= -0.08)):
        return "knife"                      # violence signature —
                                            # below the 50dma/deep
                                            # oversold, still bleeding.
                                            # a -15% dip on a high-vol
                                            # name with RSI mid-band is
                                            # a pullback that hasn't
                                            # stabilized, not a knife
    if up and washed:
        return "pullback"
    if extended and fresh_stall:
        return "rolling_over"
    if not up and px < s200 and s50 < s200:
        return "downtrend"
    if not up:
        # 'capitulation' needs a momentum signature AND wash evidence —
        # a -15% dip with mid-band RSI is a downtrend, not a wash
        # (SNPS fired capitulation on dd=-17% alone: rsi 47, %B 0.37,
        # price on the 200dma). The wash signature is momentum
        # (RSI/%B) corroborated by depth (30%+ drawdown), an extreme
        # oversold print, or a down-day volume climax. Quiet selling
        # in a shallow dip is just a downtrend.
        mom_washed = rsi <= 40 or (pct_b is not None and pct_b < 0.25)
        climax = (
            (dd is not None and dd <= -0.30)
            or rsi <= 30
            or (pct_b is not None and pct_b <= 0.05)
            or ((dip or {}).get("vol_dip") or 0) >= 1.25
        )
        return "capitulation" if (mom_washed and climax) else "downtrend"
    if tight:
        return "basing"
    if s50 < s200:
        return "recovery"
    return "uptrend"


def _rsi_simple(closes: list[float], n: int = 14) -> Optional[float]:
    """Lightweight RSI over a close slice — direction accuracy only."""
    if len(closes) < n + 1:
        return None
    diffs = [b - a for a, b in zip(closes[-n - 1:-1], closes[-n:])]
    ag = sum(d for d in diffs if d > 0) / n
    al = sum(-d for d in diffs if d < 0) / n
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def dip_health(tech: dict, hist_prev: Optional[float],
               bars=None) -> Optional[dict]:
    """Direction-of-travel INSIDE a dip — the 'is this pullback turning
    up or becoming a knife' read. Five deterministic legs:

      hist_dir    MACD histogram rising = momentum healing first
      low_streak  higher-lows minus lower-lows over the last 5 bars —
                  a healing dip stops printing fresh lows
      vs50_drift  distance to the 50dma now vs 3 bars ago — shrinking
                  = the dip is being bought back toward the trend line
      rsi_dir     RSI hooking up vs still falling
      vol_dip     down-day volume vs 20d avg — <1 = sellers exhausting

    → dip_phase: turning_up (≥3 legs) | stabilizing (2) | still_falling
    """
    if bars is None or len(bars) < 60:
        return None
    h: dict[str, Any] = {}
    hist = tech.get("macd_hist")
    h["hist_dir"] = (round(hist - hist_prev, 4)
                     if hist is not None and hist_prev is not None
                     else None)
    closes = [b.close for b in bars]
    lows = [b.low for b in bars[-6:]]
    h["low_streak"] = sum(1 for a, b in zip(lows, lows[1:]) if b > a) \
        - sum(1 for a, b in zip(lows, lows[1:]) if b < a)
    s50_now = sum(closes[-50:]) / 50
    s50_then = sum(closes[-53:-3]) / 50
    h["vs50_drift"] = round(closes[-1] / s50_now
                            - closes[-4] / s50_then, 4)
    r_now, r_prev = _rsi_simple(closes), _rsi_simple(closes[:-1])
    h["rsi_dir"] = (round(r_now - r_prev, 1)
                    if r_now is not None and r_prev is not None
                    else None)
    dn = [b.volume for b in bars[-10:] if b.close < b.open]
    al = [b.volume for b in bars[-20:]]
    h["vol_dip"] = (round((sum(dn) / len(dn))
                          / (sum(al) / len(al)), 2)
                    if dn and al and sum(al) else None)
    # relative volume — last bar vs the same 20d baseline. vol_dip
    # answers 'are sellers exhausting'; rvol answers 'did buyers show
    # up' — the breakout/turn confirmation leg (≥1.5 = real demand)
    h["rvol"] = (round(bars[-1].volume / (sum(al) / len(al)), 2)
                 if al and sum(al) and bars[-1].volume else None)
    # prior-window vol_dip — 'is selling volume declining or still
    # accelerating?' needs a second point, not one ratio. Same
    # down-day-vs-baseline read on the window just before.
    dn_p = [b.volume for b in bars[-20:-10] if b.close < b.open]
    al_p = [b.volume for b in bars[-40:-20]]
    h["vol_dip_prev"] = (round((sum(dn_p) / len(dn_p))
                               / (sum(al_p) / len(al_p)), 2)
                         if dn_p and al_p and sum(al_p) else None)
    if h["vol_dip"] is not None and h["vol_dip_prev"] is not None:
        delta = h["vol_dip"] - h["vol_dip_prev"]
        h["vol_dip_trend"] = ("accelerating" if delta > 0.15 else
                              "declining" if delta < -0.15
                              else "steady")
    # RSI bullish divergence — price prints a new low over ~10d
    # while RSI makes a higher low: the classic stabilization tell
    if len(closes) >= 12:
        lo_idx = min(range(len(closes) - 10, len(closes)),
                     key=lambda i: lows[i - (len(closes) - 10)]
                     if i - (len(closes) - 10) < len(lows)
                     else 1e9)
        p_low = closes[lo_idx]
        prior = closes[max(0, lo_idx - 8):lo_idx]
        p_low_prev = min(prior) if prior else p_low
        r_at_low = _rsi_simple(closes[:lo_idx + 1])
        r_at_prev = _rsi_simple(closes[:max(1, len(closes)
                                           - 10)]) if prior else None
        h["rsi_div"] = (p_low < p_low_prev
                        and r_at_low is not None
                        and r_at_prev is not None
                        and r_at_low > r_at_prev)
    else:
        h["rsi_div"] = None
    # macd healing — histogram rising while still negative:
    # bearish momentum fading before price confirms
    h["macd_healing"] = (hist is not None and h["hist_dir"] is not None
                         and h["hist_dir"] > 0 and hist < 0)

    # RSI level-reclaim — 'rsi rising' from 28 is weak evidence;
    # the spec's version is direction AND back above the 40-45 band
    h["rsi_now"] = round(r_now, 1) if r_now is not None else None
    h["rsi_reclaim"] = bool(r_now is not None and r_now >= 40
                            and (h["rsi_dir"] or 0) > 0)
    # EMA reclaims — 8ema is the fastest tell, 20ema the spec's band
    if len(closes) >= 20:
        ema8 = closes[-1]
        for c in closes[-8:]:
            ema8 = c * (2 / 9) + ema8 * (1 - 2 / 9)
        ema20 = closes[-1]
        for c in closes[-20:]:
            ema20 = c * (2 / 21) + ema20 * (1 - 2 / 21)
        h["ema8_reclaim"] = closes[-1] > ema8
        h["ema20_reclaim"] = closes[-1] > ema20

    pts = sum(1 for k, cond in (
        ("hist_dir", (h["hist_dir"] or 0) > 0),
        ("low_streak", h["low_streak"] > 0),
        ("vs50_drift", (h["vs50_drift"] or 0) > 0),
        ("rsi_dir", (h["rsi_dir"] or 0) > 0),
        ("vol_dip", h["vol_dip"] is not None
         and h["vol_dip"] < 1.0)) if cond)
    h["dip_health"] = pts
    h["dip_phase"] = ("turning_up" if pts >= 3 else
                      "stabilizing" if pts == 2 else "still_falling")

    # stabilization_score 0-100 — the composite the spec asks for:
    # structure + volume + momentum + divergence, graded not binary
    stab = 0.0
    stab += 20 if h["low_streak"] >= 2 else (10 if h["low_streak"] == 1
                                             else 0)
    vol_decl = h.get("vol_dip_trend") == "declining"
    stab += 15 if (h["vol_dip"] is not None and h["vol_dip"] < 0.8
                   and vol_decl) else (8 if h["vol_dip"] is not None
                                       and h["vol_dip"] < 1.0 else 0)
    stab += 10 if h.get("macd_healing") else (5 if (h["hist_dir"] or 0)
                                             > 0 else 0)
    stab += (15 if h.get("rsi_div") else
             10 if h.get("rsi_reclaim") else
             5 if (h["rsi_dir"] or 0) > 0 else 0)
    stab += 10 if h.get("ema8_reclaim") else 0
    stab += 15 if h.get("ema20_reclaim") else 0
    stab += 15 if (h["vs50_drift"] or 0) > 0 else 0
    h["stabilization_score"] = round(stab)
    h["stab_cls"] = ("strong" if stab >= 75 else
                     "confirming" if stab >= 60 else
                     "possible" if stab >= 40 else "deteriorating")

    # multi-timeframe stochastic — daily k/d for timing, weekly for
    # the medium-term turn. 'turn_conf' is the confluence flag: a
    # daily turning_up confirmed by a rising weekly %K is a stronger
    # entry than daily alone; a weekly bull cross while daily is only
    # stabilizing = the weekly is leading the turn.
    try:
        from app.market_data import indicators as _ind
        sd = _ind.stochastic(bars)
        sw = _ind.stochastic(_ind.weekly_bars(bars))
        if sd or sw:
            h["stoch"] = {"d": sd, "w": sw}
            ph, wk = h["dip_phase"], sw or {}
            if ph == "turning_up":
                h["turn_conf"] = ("weekly" if wk.get("up")
                                  else "daily_only")
            elif ph == "stabilizing" and wk.get("up"):
                h["turn_conf"] = "weekly_leading"
            elif ph == "still_falling" and wk.get("up") \
                    and wk.get("zone") == "oversold":
                h["turn_conf"] = "hook_forming"
    except Exception:
        pass
    return h


def spring_score(state: str, tech: dict, dip: Optional[dict],
                 fund_state: Optional[str] = None,
                 revision_grade: Optional[str] = None,
                 squeeze_fuel: Optional[float] = None) -> Optional[dict]:
    """Bounce elasticity inside a washed name — 'when the tape turns,
    does this rip +10% or stay dead?' Distinct from dip_phase
    (direction right now): spring measures stored energy.

    Only meaningful inside washed/broken states — an uptrend name has
    no spring to release. Legs:

      depth      the dislocation itself IS the energy (dd52w ≤ -30%)
      elastic    hv20/atr — names with 70%+ vol move violently both ways
      intact     fund_state growing/ok + revision A/B/C — the dip is
                 positioning, not impairment; impairment doesn't bounce
      coil       pullback volume < rally volume — sellers quieter
      floor      near a swing/prior low — the bounce needs a launch pad
      fuel       squeeze_fuel ≥ 50 — crowded shorts amplify green days

    Score is NOT a bottom call — a spring can sit unreleased for weeks.
    It answers 'who rips first when market turns green', not 'is the
    turn here'."""
    if state not in {"capitulation", "knife", "downtrend", "breakdown"}:
        return None
    det = detail(tech)
    dd = det.get("dd52w")
    hv = det.get("hv20") or 0
    atr = det.get("atr_pct") or 0
    sw = (dip or {}).get("swing") or {}
    vpr = sw.get("vol_pullback_vs_rally")
    near_floor = sw.get("near_support") or (
        sw.get("swing_low") and tech.get("price") and
        (tech["price"] - sw["swing_low"]) / sw["swing_low"] < 0.08)

    legs = {
        "depth": (dd or 0) <= -0.30,
        "elastic": hv >= 0.50 or atr >= 0.05,
        "intact": (fund_state or "") in {"growing", "strong", "stable",
                                          "ok", "improving"}
                  and (revision_grade or "")[:1] in {"A", "B", "C", ""},
        "coil": vpr is not None and vpr < 1.0,
        "floor": bool(near_floor),
        "fuel": (squeeze_fuel or 0) >= 50,
    }
    # fuel is a bonus, not required — short data is sparse
    score = (25 * legs["depth"] + 20 * legs["elastic"] +
             20 * legs["intact"] + 15 * legs["coil"] +
             10 * legs["floor"] + 10 * legs["fuel"])
    return {"score": score, "legs": legs,
            "flag": "spring" if score >= 60 else None}


def extension(rsi: Optional[float], pct_b: Optional[float],
              vs50: Optional[float]) -> str:
    """Extension overlay — orthogonal to the state label. A breakout
    and a climax can share the same numbers; this field is how the
    entry layer tells 'igniting' from 'euphoric' without conflating
    them into one state.

      climax_risk   RSI≥75 or %B>0.95   — the old climax trigger
      overextended  RSI≥68 / %B>0.9 / vs50>12%
      extended      RSI≥62 / %B>0.75 / vs50>8%
      normal        otherwise
    """
    r = rsi or 0
    pb = pct_b or 0
    v = vs50 or 0
    if r >= 75 or pb > 0.95:
        return "climax_risk"
    if r >= 68 or pb > 0.9 or v > 0.12:
        return "overextended"
    if r >= 62 or pb > 0.75 or v > 0.08:
        return "extended"
    return "normal"


def detail(tech: dict) -> dict:
    """The evidence pack stored beside the flag — boards/UI show the
    numbers that produced it, never a bare label."""
    bb = tech.get("bollinger") or {}
    return {"rsi": tech.get("rsi14"), "pct_b": bb.get("pct_b"),
            "hist": tech.get("macd_hist"),
            "vs_sma200": tech.get("vs_sma200"),
            "vs_sma50": tech.get("vs_sma50"),
            "dd52w": tech.get("dd52w"),
            "hv20": tech.get("hv20"), "atr_pct": tech.get("atr_pct"),
            "extension": extension(tech.get("rsi14"), bb.get("pct_b"),
                                   tech.get("vs_sma50"))}


# tape states where a reversal is even a question — the stock must be
# in a decline (or just out of one) for 'reversal' to mean anything;
# uptrend/pullback/breakout have nothing to reverse FROM
_REVERSAL_TAPE = {"knife", "capitulation", "breakdown", "downtrend"}


def reversal_stage(state: Optional[str], det: Optional[dict],
                   prev_dip: Optional[str]) -> Optional[dict]:
    """Trend-reversal stage — an INDEPENDENT signal from
    momentum_state. The tape label says where price sits relative to
    its averages; this says whether a decline is turning (buyers
    taking control) — 'downtrend' + confirmed-reversal is the
    highest-upside setup in the book.

      early      — sellers weakening first: stabilizing dip legs
      developing — buyers gaining control: turning_up legs without
                   structure/confluence confirmation
      confirmed  — structure (ema20 reclaim + higher lows) PLUS a
                   second-timeframe leg (weekly stoch up / RS line
                   new high / harder rebounds than the group) — or
                   the state already reached 'recovery' (200dma
                   reclaimed: the reversal delivered)
      failed     — a prior turn aborted: dip evidence existed
                   recently, now still_falling again

    All inputs are stored momentum_detail fields — classification
    over existing evidence, no new computation, no LLM.
    """
    det = det or {}
    if state == "recovery":
        return {"stage": "confirmed",
                "note": "reclaimed 200dma — the reversal delivered"}
    if state not in _REVERSAL_TAPE:
        return None
    dip = det.get("dip_phase")
    if dip in (None, "still_falling"):
        if prev_dip in {"stabilizing", "turning_up", "confirmed"}:
            return {"stage": "failed",
                    "note": f"was {prev_dip} — the turn aborted, "
                            "sellers back in control"}
        return None
    stab = det.get("stabilization_score") or 0
    # structure — price action corroborating the oscillator legs:
    # 20ema reclaimed AND higher lows printing
    structure = bool(det.get("ema20_reclaim")) \
        and (det.get("low_streak") or 0) > 0
    # second-timeframe corroboration — weekly stoch confirming, the
    # RS line at a new high, or rebounds harder than the group
    confluence = (det.get("turn_conf") == "weekly"
                  or bool(det.get("rs_nh"))
                  or (det.get("rebound_x") or 0) > 0)
    if dip == "turning_up":
        if structure and confluence:
            return {"stage": "confirmed", "stab": stab,
                    "note": "structure + confluence — the turn has "
                            "two-timeframe backing"}
        return {"stage": "developing", "stab": stab,
                "note": "buyers gaining control — awaiting "
                        "structure/confluence confirmation"}
    # stabilizing — first legs only
    return {"stage": "early", "stab": stab,
            "note": "selling pressure weakening — watch for "
                    "higher lows"}


def write_state(sym: str, state: str, tech: dict, dip: dict = None):
    from app.database import db
    import json
    d = detail(tech)
    if dip:
        d.update(dip)
    db.execute_update(
        "UPDATE stocks SET momentum_state=:s, "
        "momentum_detail=CAST(:d AS jsonb), "
        "momentum_updated_at=now() WHERE symbol=:y",
        {"s": state, "d": json.dumps(d), "y": sym.upper()})
    db.execute_update(
        "INSERT INTO momentum_state_log (symbol, as_of, state, detail) "
        "VALUES (:y, CURRENT_DATE, :s, CAST(:d AS jsonb)) "
        "ON CONFLICT (symbol, as_of) DO UPDATE SET "
        "state=EXCLUDED.state, detail=EXCLUDED.detail",
        {"s": state, "d": json.dumps(d), "y": sym.upper()})


def refresh_symbol(sym: str, tech: dict, hist_prev,
                   bars=None) -> str:
    """Classify + persist. Called from any path that already computed
    bars/tech — free writes, zero extra fetches."""
    try:
        dip = dip_health(tech, hist_prev, bars)
        state = classify(tech, hist_prev, bars, dip)
        # swing-point structure — higher-low detection only matters on
        # pullback-ish states; run it whenever bars are present so the
        # 'broken' phase can flag knives too
        if bars:
            try:
                from app.signals.swing_lows import higher_low_setup
                s50p = None
                closes = [b.close for b in bars]
                if len(closes) >= 55:
                    s50p = sum(closes[-55:-5]) / 50
                sw = higher_low_setup(bars, sma50=tech.get("sma50"),
                                      sma50_prev=s50p)
                if sw:
                    dip = {**(dip or {}), "swing": sw}
            except Exception:
                pass
            # stoch + turn_conf now live inside dip_health (it has the
            # bars) so stored detail and the live technicals endpoint
            # get the same pack through `d.update(dip)`.
        # spring — bounce elasticity inside washed states; needs the
        # fundamentals + squeeze legs, one indexed lookup each
        if state in {"capitulation", "knife", "downtrend", "breakdown"}:
            try:
                from app.database import db as _db
                fr = _db.execute_query(
                    "SELECT fundamental_state, revision_grade"
                    " FROM stocks WHERE symbol=:y", {"y": sym.upper()})
                sq = _db.execute_query(
                    "SELECT fuel FROM short_squeeze_evals"
                    " WHERE symbol=:y ORDER BY as_of DESC LIMIT 1",
                    {"y": sym.upper()})
                sp = spring_score(
                    state, tech, dip,
                    fund_state=(fr[0] if fr else {}).get("fundamental_state"),
                    revision_grade=(fr[0] if fr else {}).get("revision_grade"),
                    squeeze_fuel=(sq[0] if sq else {}).get("fuel"))
                if sp:
                    dip = {**(dip or {}), "spring": sp}
            except Exception:
                pass
        write_state(sym, state, tech, dip)
        return state
    except Exception as exc:
        logger.debug("momentum write %s failed: %s", sym, exc)
        return "unknown"


def refresh_momentum_all() -> dict:
    """Board-wide batch: ONE yf.download over every tracked symbol
    (RB + 5x + portfolio + watchlist), classify each, write stocks.
    ~75-90s — the daily scheduled path."""
    from types import SimpleNamespace
    from app.database import db
    from app.options.leaps import _technicals, _macd_hist_prev

    from app.signals import symbol_tiers
    syms = [r["symbol"] for r in db.execute_query(
        symbol_tiers._active_sql())]
    if not syms:
        return {"refreshed": 0}
    # ONE batched fetch, canonical store — every other consumer reads
    # daily_bars via market_data.bars.load() instead of re-downloading.
    # Sector/theme ETFs ride along so rotation + dip-character reads
    # stay stored-data (they're not 'stocks', so skip classification).
    from app.market_data import bars as bars_mod
    from app.market_regime.rotation import SECTOR_NAMES, THEME_ETFS
    # SOXX corroborates SMH as the semis-index proxy; SOXL/SOXS bars
    # feed the 3x-swing detector's entry/stop levels
    lev_syms = ("SOXX", "SOXL", "SOXS")
    etf_syms = [s for s in (*SECTOR_NAMES, *THEME_ETFS, "^VIX",
                            *lev_syms)
                if s not in syms]
    books = bars_mod.refresh(syms + etf_syms, period="2y")
    counts: dict[str, int] = {}
    for s in syms:
        try:
            bars = books.get(s) or []
            if len(bars) < 60:
                continue
            tech = _technicals(bars)
            st = refresh_symbol(s, tech, _macd_hist_prev(bars), bars)
            counts[st] = counts.get(st, 0) + 1
        except Exception as exc:
            logger.debug("momentum %s: %s", s, exc)
    # --- context layers over the same bars — zero extra fetches -------
    extra = {}
    try:                                        # RS percentile ranking
        from app.signals import relative_strength as _rs
        rs = _rs.compute_universe_rs(books)
        extra["rs_written"] = _rs.merge_into_momentum_detail(rs)
    except Exception as exc:
        logger.warning("rs pass failed: %s", exc)
    try:                                        # universe internals
        from app.signals import breadth as _br
        extra["breadth"] = _br.universe_internals()
    except Exception as exc:
        logger.debug("breadth pass failed: %s", exc)
    try:                                        # book beta/concentration
        from app.signals import book_risk as _bk
        extra["book"] = _bk.compute_book_risk()
    except Exception as exc:
        logger.debug("book risk pass failed: %s", exc)
    try:                                        # defensive flows + headlines
        from app.signals import geo_context as _geo
        extra["geo"] = _geo.refresh()
    except Exception as exc:
        logger.debug("geo context pass failed: %s", exc)
    try:                                        # AI capex-cycle engine
        from app.signals import capex_cycle as _cx
        extra["capex"] = _cx.refresh()
    except Exception as exc:
        logger.debug("capex cycle pass failed: %s", exc)
    try:                                        # lean regime snapshot —
        extra["regime_snap"] = _regime_snapshot(books, extra)  # version
    except Exception as exc:                    # the read even when the
        logger.debug("regime snapshot: %s", exc) # page isn't opened
    try:                                        # crash alpha — version
        from app.options import crash_alpha as _ca
        extra["alpha_snap"] = _ca.snapshot()    # PUT/CAP scores daily
    except Exception as exc:
        logger.debug("crash-alpha snapshot: %s", exc)
    try:                                        # rotation events — did
        from app.market_regime import rotation_backtest as _rb
        extra["rotation_events"] = _rb.journal_today()  # a theme flip
    except Exception as exc:                    # fire today?
        logger.debug("rotation journal: %s", exc)
    return {"refreshed": sum(counts.values()), "states": counts,
            **extra,
            "at": datetime.now().isoformat(timespec="seconds")}


def label(state: Optional[str]) -> str:
    ic, _ = STATES.get(state or "unknown", STATES["unknown"])
    return f"{ic} {state or 'unknown'}"


def _regime_snapshot(books: dict, extra: dict) -> Optional[dict]:
    """Version the day's regime read even when the board page isn't
    opened — forward probs + dip character + allocation, journaled to
    regime_snapshots. Reuses the stored context the job just computed."""
    from app.database import db
    from app.market_regime.forward import forward_probs
    from app.market_regime.dip_character import classify as _dip
    from app.market_regime.allocation import plan as _alloc
    from app.signals.board_tracking import snapshot_regime
    from app.signals import geo_context as _geo, breadth as _br
    from app.market_data import bars as bars_mod

    spy = books.get("SPY") or []
    if len(spy) < 200:
        return None
    px = spy[-1].close
    vs200 = px / (sum(b.close for b in spy[-200:]) / 200) - 1
    vs200 = round(vs200, 4)
    s5 = round(px / spy[-6].close - 1, 4) if len(spy) > 6 else None

    # VIX — the daily fetch doesn't carry it; pull one bar cheaply
    vix, vix_rising = None, False
    try:
        vb = bars_mod.load(["^VIX"], days=10).get("^VIX") or []
        if vb:
            vix = vb[-1].close
            vix_rising = len(vb) > 1 and vix > vb[-2].close * 1.05
    except Exception:
        pass

    # transition score — the stored bullish-transition snapshot
    rd = {}
    try:
        ts = db.execute_query(
            "SELECT score, delta_5d FROM market_transition_snapshots"
            " ORDER BY as_of DESC LIMIT 1")
        if ts:
            rd = {"bullish_transition_score": float(ts[0]["score"]),
                  "transition_delta_5d": float(ts[0]["delta_5d"] or 0)}
    except Exception:
        pass

    geo = extra.get("geo") or _geo.read()
    breadth = extra.get("breadth") or _br.read()
    forward = forward_probs({**rd, "spy_vs_200": vs200}, breadth, geo,
                            vix=vix, vix_rising=vix_rising)
    dip_char = _dip()
    alloc = _alloc(dip_char, forward, vix)
    posture = {"stance": "AUTO-SNAPSHOT", "vix": vix,
               "spy_vs_200": vs200, "spy_5d": s5,
               "forward": forward, "dip_character": dip_char,
               "allocation": alloc, "breadth": breadth, "geo": geo}
    snapshot_regime(posture)
    return {"lead": forward.get("lead_scenario"),
            "p_deep": forward.get("p_deeper_dip_20d"),
            "dip": dip_char.get("character") if dip_char else None,
            "cash": (alloc or {}).get("cash_buffer_pct")}
