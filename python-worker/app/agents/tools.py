"""The engine's tool registry — what agents can pull.

Each entry: {desc, run}. `desc` is injected into the agent's system
prompt so the model knows the tool exists and its arg shape; `run`
executes it and returns a compact JSON-serializable dict (kept
small — these land inside prompts). Read-only platform data only:
agents gather, they never mutate.

Adding a tool = one entry in TOOLS + an agent row gains its name.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Callable

logger = logging.getLogger(__name__)

_MAX_OUT = 3200   # chars — tool results live inside prompts


def _pct_frac(v: Any) -> Optional[str]:
    """Fraction-stored growth (1.147 = +114.7%) -> display string the
    model quotes verbatim instead of re-deriving (LLM arithmetic is
    where '1.0154 -> 15.4%' bugs live)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f"{f * 100:+.1f}%"


def _money(v: Any) -> Optional[str]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if abs(f) >= 1e9:
        return f"${f / 1e9:.2f}B"
    if abs(f) >= 1e6:
        return f"${f / 1e6:.1f}M"
    return f"${f:,.0f}"


def _clamp(obj: Any) -> str:
    s = json.dumps(obj, default=str)
    return s if len(s) <= _MAX_OUT else s[:_MAX_OUT] + "…[truncated]"


def _q(sql: str, params: dict) -> list[dict]:
    from app.database import db
    return [dict(r) for r in db.execute_query(sql, params)]


def _stock_card(symbol: str) -> dict:
    """Trimmed /stock card — momentum+fundamental states, ratings,
    next earnings, industry. The full card carries payload blobs an
    agent doesn't need."""
    from app.signals import stock_health
    c = stock_health.card(symbol)
    keep = ("symbol", "company_name", "sector", "industry",
            "market_cap", "momentum_state", "fundamental_state",
            "fundamental_risk", "revision_score", "revision_grade",
            "emerging_growth", "priced_status", "next_earnings_date",
            "rating", "price_target", "health_score", "health_verdict")
    out = {k: c.get(k) for k in keep if c.get(k) is not None}
    # growth/fundamental numbers land as DISPLAY strings — the model
    # quotes them; it never recomputes a fraction into a percent
    fly = _q(
        "SELECT rev_growth, rev_accel, eps_growth, fcf_margin,"
        " fcf_ttm, beat_streak, fwd_pe, last_report_date, updated_at"
        " FROM symbol_flywheel WHERE symbol=:s",
        {"s": symbol.upper()})
    if fly:
        f = dict(fly[0])
        disp = {"revenue_growth_yoy": _pct_frac(f.get("rev_growth")),
                "revenue_accel_qoq_pp": f.get("rev_accel"),
                "eps_growth_yoy": _pct_frac(f.get("eps_growth")),
                "fcf_margin": _pct_frac(f.get("fcf_margin")),
                "fcf_ttm": _money(f.get("fcf_ttm")),
                "beat_streak": f.get("beat_streak"),
                "fwd_pe": f.get("fwd_pe"),
                "as_of": str(f.get("updated_at") or
                             f.get("last_report_date") or "")}
        out["metrics"] = {k: v for k, v in disp.items()
                          if v is not None}
    if out.get("market_cap"):
        out["market_cap_display"] = _money(out["market_cap"])
    return out


def _company_health(symbol: str) -> dict:
    rows = _q(
        "SELECT period_end, score, verdict, confidence, trend,"
        " score_delta, ewf_state, quality_score, coverage_pct,"
        " category_scores, drivers, red_flags, filing_accn"
        " FROM company_health_quarterly WHERE symbol=:s"
        " AND NOT superseded ORDER BY period_end DESC LIMIT 2",
        {"s": symbol.upper()})
    for r in rows:
        for k in ("category_scores", "red_flags", "drivers"):
            v = r.get(k)
            if isinstance(v, str):
                r[k] = json.loads(v)
        # keep the llm-context small — names only
        if isinstance(r.get("red_flags"), list):
            r["red_flags"] = [f.get("class") or f.get("pattern")
                              for f in r["red_flags"]
                              if isinstance(f, dict)][:6]
    return {"symbol": symbol.upper(), "quarters": rows}


def _earnings_quality(symbol: str) -> dict:
    """Deterministic earnings-quality evidence — the ONLY basis for an
    earnings-quality claim. If rows are empty there is no basis."""
    rows = _q(
        "SELECT period_end, quality_score, ewf_state, coverage_pct,"
        " confidence, drivers, red_flags, filing_accn, score_version"
        " FROM company_health_quarterly WHERE symbol=:s"
        " AND NOT superseded ORDER BY period_end DESC LIMIT 1",
        {"s": symbol.upper()})
    if not rows:
        return {"symbol": symbol.upper(),
                "basis": "insufficient_data",
                "note": "no deterministic quality row — you may NOT "
                        "claim earnings-quality problems or strength"}
    r = dict(rows[0])
    for k in ("drivers", "red_flags"):
        v = r.get(k)
        if isinstance(v, str):
            r[k] = json.loads(v)
    r["basis"] = ("engine_flagged"
                  if (r.get("red_flags") or
                      r.get("ewf_state") in ("YELLOW", "RED"))
                  else "no_flags")
    r["note"] = ("deterministic engine output — quote flag classes and"
                 " values exactly; 'no_flags' means no earnings-quality"
                 " concern may be stated")
    return {"symbol": symbol.upper(), "latest": r}


_SEC_TX_KIND = {
    "P": "open-market buy", "S": "open-market sale",
    "A": "grant/award", "M": "option exercise",
    "F": "tax withholding", "G": "gift",
    "X": "derivative exercise", "D": "disposition to issuer",
    "J": "other",
}


def _insider_activity(symbol: str) -> dict:
    """Executed Form 4 insider transactions, classified by SEC code —
    the ONLY basis for insider claims. Form 144 proposed sales are not
    executions and do not appear here."""
    rows = _q(
        "SELECT insider_name, transaction_code, shares, change,"
        " price, transaction_date, filing_date, source"
        " FROM insider_transactions WHERE symbol=:s"
        " ORDER BY transaction_date DESC NULLS LAST LIMIT 12",
        {"s": symbol.upper()})
    txs = []
    buys = sells = 0
    for r in rows:
        code = str(r.get("transaction_code") or "").upper()
        kind = _SEC_TX_KIND.get(code, f"code {code or '?'}")
        if code == "P":
            buys += 1
        elif code == "S":
            sells += 1
        sh, pr = r.get("shares"), r.get("price")
        txs.append({
            "insider": r.get("insider_name"), "kind": kind,
            "shares": sh,
            "value": _money(sh * pr) if sh and pr else None,
            "date": str(r.get("transaction_date") or ""),
            "filed": str(r.get("filing_date") or "")})
    return {"symbol": symbol.upper(),
            "executed_transactions": txs,
            "open_market_summary": {
                "buys_in_result": buys, "sells_in_result": sells},
            "note": "executed Form 4 transactions only — never call"
                    " these 'insider trading'; a proposed Form 144 sale"
                    " is not an executed sale"}


def _recent_filings(symbol: str) -> dict:
    rows = _q(
        "SELECT f.form, f.filing_date, f.report_period, f.items,"
        " f.is_amendment"
        " FROM edgar_filings f"
        " JOIN edgar_ingest_state i ON i.cik = f.cik"
        " WHERE i.symbol = :s"
        " ORDER BY f.filing_date DESC LIMIT 6",
        {"s": symbol.upper()})
    return {"symbol": symbol.upper(), "filings": rows}


def _liquidity() -> dict:
    from app.signals import liquidity_engine
    r = liquidity_engine.read() or {}
    if isinstance(r.get("payload"), dict):
        r = r["payload"]
    keep = ("score", "impulse", "verdict", "direction", "accel",
            "movers", "movers_span_days", "legs")
    out = {k: r.get(k) for k in keep if r.get(k) is not None}
    if isinstance(out.get("legs"), list):
        out["legs"] = [
            {"name": l.get("name"), "score": l.get("score")}
            for l in out["legs"] if isinstance(l, dict)]
    return out


def _regime() -> dict:
    rows = _q(
        "SELECT as_of, stance, vix, spy_vs_200 FROM regime_snapshots"
        " ORDER BY as_of DESC LIMIT 1", {})
    return rows[0] if rows else {"note": "no regime snapshot yet"}


def _recent_posts(n: int = 5) -> dict:
    rows = _q(
        "SELECT slug, kind, title, dek, as_of FROM blog_posts"
        " WHERE tier='public' ORDER BY published_at DESC LIMIT :n",
        {"n": max(1, min(int(n or 5), 10))})
    return {"posts": rows}


TOOLS: dict[str, dict] = {
    "stock_card": {
        "desc": 'stock_card {"symbol":"AAPL"} — composite health card:'
                " momentum/fundamental states, rating, price target,"
                " next earnings, sector.",
        "run": lambda a: _stock_card(str(a.get("symbol") or "")),
        "needs_symbol": True,
    },
    "company_health": {
        "desc": 'company_health {"symbol":"AAPL"} — latest quarterly'
                " fundamental health: score /100, trend, category"
                " scores, red-flag classes.",
        "run": lambda a: _company_health(str(a.get("symbol") or "")),
        "needs_symbol": True,
    },
    "recent_filings": {
        "desc": 'recent_filings {"symbol":"AAPL"} — latest SEC filings'
                " (form, date, period, 8-K items) from our EDGAR index.",
        "run": lambda a: _recent_filings(str(a.get("symbol") or "")),
        "needs_symbol": True,
    },
    "earnings_quality": {
        "desc": 'earnings_quality {"symbol":"AAPL"} — deterministic'
                " engine's earnings-quality evidence: quality_score,"
                " ewf_state, drivers + red_flags WITH evidence and"
                " filing accession. The only basis for an"
                " earnings-quality claim — 'no_flags' means none exist.",
        "run": lambda a: _earnings_quality(str(a.get("symbol") or "")),
        "needs_symbol": True,
    },
    "insider_activity": {
        "desc": 'insider_activity {"symbol":"AAPL"} — executed Form 4'
                " insider transactions classified by type"
                " (open-market buy/sell vs grant/exercise/withholding)."
                " The only basis for insider claims.",
        "run": lambda a: _insider_activity(str(a.get("symbol") or "")),
        "needs_symbol": True,
    },
    "liquidity": {
        "desc": 'liquidity {} — equity liquidity conditions: impulse'
                " /100, verdict, direction, movers vs prior snapshot.",
        "run": lambda a: _liquidity(),
    },
    "regime": {
        "desc": 'regime {} — latest market regime snapshot (stance,'
                " VIX, SPY vs 200d).",
        "run": lambda a: _regime(),
    },
    "recent_posts": {
        "desc": 'recent_posts {"n":5} — recent published insights'
                " (titles/deks) — for style reference, not copying.",
        "run": lambda a: _recent_posts(a.get("n", 5)),
    },
}


def describe(names: list[str]) -> str:
    """Prompt block listing the agent's tools + arg shapes."""
    lines = [TOOLS[n]["desc"] for n in names if n in TOOLS]
    if not lines:
        return ""
    return ("TOOLS — reply with a single line `TOOL: <name> <json>`"
            " to call one (result returns as TOOL_RESULT); anything"
            " else is your final answer:\n- " + "\n- ".join(lines))


def execute(name: str, args: dict) -> tuple[bool, str]:
    """Run one tool call → (ok, compact_json_result)."""
    t = TOOLS.get(name)
    if not t:
        return False, f"unknown tool {name!r}"
    if t.get("needs_symbol") and not str(
            (args or {}).get("symbol") or "").strip():
        return False, f'{name} needs {{"symbol":"TICKER"}} — got none'
    try:
        return True, _clamp(t["run"](args or {}))
    except Exception as exc:
        logger.warning("tool %s failed: %s", name, exc)
        return False, f"{name} failed: {str(exc)[:200]}"
