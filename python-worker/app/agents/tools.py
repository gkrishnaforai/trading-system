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
    return {k: c.get(k) for k in keep if c.get(k) is not None}


def _company_health(symbol: str) -> dict:
    rows = _q(
        "SELECT period_end, score, verdict, confidence, trend,"
        " score_delta, ewf_state, quality_score,"
        " category_scores, red_flags"
        " FROM company_health_quarterly WHERE symbol=:s"
        " AND NOT superseded ORDER BY period_end DESC LIMIT 2",
        {"s": symbol.upper()})
    for r in rows:
        for k in ("category_scores", "red_flags"):
            v = r.get(k)
            if isinstance(v, str):
                r[k] = json.loads(v)
        # keep the llm-context small — names only
        if isinstance(r.get("red_flags"), list):
            r["red_flags"] = [f.get("class") or f.get("pattern")
                              for f in r["red_flags"]
                              if isinstance(f, dict)][:6]
    return {"symbol": symbol.upper(), "quarters": rows}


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
