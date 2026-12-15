"""Catalyst alert inbox + briefing endpoints."""
from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from app.api.params import SYM_RE
from app.utils.auth import get_current_user
from pydantic import BaseModel

from app.alerts import models, scanner, service

router = APIRouter()


class ScanRequest(BaseModel):
    lookback_days: float = 0.5
    auto_review: bool = True
    max_reviews: int = service.MAX_AUTO_REVIEWS_PER_SCAN
    portfolio_only: bool = False


@router.get("/regime")
async def alerts_regime():
    """Latest market regime snapshot for the briefing header card."""
    card = service.regime_card()
    return {"regime": card, "available": card is not None}


def _contact_level() -> str:
    """leads.contact_level knob — bad values degrade to 'names'."""
    from app.signals.business_cfg import get
    lvl = get(None, "leads.contact_level")
    return lvl if lvl in ("names", "none", "full") else "names"


def _redact_leads(rows, level: str) -> None:
    """PII boundary on the seat feed — the LEAD is the company
    (name, verified domain, geo, raise, industry); person-level data
    is the removable layer.

      full  → untouched (ops/debug only)
      names → filed phone numbers stripped — a Form D phone can be
              a personal cell; officer names+roles stay (public-
              record substance, the who-not-how)
      none  → company-only: names, titles, phones all out; persons
              collapse to an officer count (board depth without PII)
    """
    if level == "full":
        return
    for r in rows or []:
        r.pop("phone", None)
        if level != "none":
            continue
        persons = r.pop("related_persons", None) or []
        named = r.pop("person_name", None)
        r.pop("person_title", None)
        r["officer_count"] = len(persons) or (1 if named else 0)


@router.get("/feed")
async def alert_feed(
    limit: int = Query(default=50, ge=1, le=200),
    industry: str = Query(default="", max_length=80),
    intent: str = Query(default="all", max_length=10),
    user: dict = Depends(get_current_user),
):
    """The seat-scoped alert feed — what THIS user's alert classes
    entitle them to (role ceiling ∩ admin-assigned list):

      equity    → alert_items, minus Form D rows (private issuers
                  aren't an equities signal)
      business  → alert_items event_type='form_d' — a fresh raise is
                  the shared signal every business persona acts on —
                  plus persona_alerts joined to THEIR products whose
                  vertical sits inside their classes

    admin → all classes (they operate the pipeline)."""
    from app.database import db
    from app.access import BUSINESS_CLASSES, alert_classes_for
    uid = str(user.get("id"))
    classes = alert_classes_for(db, uid, user.get("role"))
    ind = (industry or "").strip()
    out: dict = {"classes": classes}
    if "equity" in classes:
        out["items"] = await asyncio.to_thread(
            db.execute_query,
            "SELECT id, symbol, event_type, direction, materiality,"
            " title, detail, source_timestamp, created_at"
            " FROM alert_items WHERE event_type <> 'form_d'"
            " ORDER BY created_at DESC LIMIT :n", {"n": limit})
    biz = [c for c in classes if c in BUSINESS_CLASSES]
    if biz:
        from app.signals.business_cfg import load
        cfg = load()
        lvl = cfg.get("leads.contact_level")
        lvl = lvl if lvl in ("names", "none", "full") else "names"
        floor = float(cfg.get("formd.alert_min_sold") or 0)
        p_floor = {"floor": floor}
        # raise-kind radio: closed (sold>=floor) | intent (filed to
        # raise, money not moved — the pre-Crunchbase window) | all.
        # Qualification itself uses deal size = max(sold, target).
        mode = intent if intent in ("closed", "intent") else "all"
        out["intent_mode"] = mode
        mode_sql = {"closed": " AND COALESCE(fo.amount_sold,0)"
                              " >= :floor",
                    "intent": " AND COALESCE(fo.amount_sold,0)"
                              " < :floor",
                    "all": ""}[mode]
        # the company-type vocabulary comes from the data itself —
        # Form D's industryGroupType taxonomy (Technology,
        # Biotechnology, Manufacturing, Pooled Investment Fund…)
        out["industries"] = [r["industry_group"] for r in
            await asyncio.to_thread(db.execute_query,
                "SELECT industry_group, count(*) AS n"
                " FROM form_d_offerings"
                " WHERE industry_group IS NOT NULL"
                " GROUP BY industry_group ORDER BY n DESC LIMIT 15")]
        ind_sql = " AND ai.detail->>'industry' = :ind" if ind else ""
        p = {"n": limit, "u": uid, **p_floor}
        if ind:
            p["ind"] = ind
        # the raise stream is seat-scoped too: an item surfaces only
        # if it matches SOME active product's coverage (NULL filter
        # field = unconstrained) — settings narrow leads, never widen
        out["formd"] = await asyncio.to_thread(
            db.execute_query,
            "SELECT ai.id, ai.symbol, ai.event_type, ai.title,"
            " ai.detail, ai.source_timestamp, ai.created_at,"
            " fo.industry_group, fo.city, fo.state_or_country,"
            " fo.amount_sold, fo.offering_amount, fo.phone,"
            " fo.related_persons, i.website, i.verified,"
            " (COALESCE(fo.amount_sold,0) < :floor) AS intent"
            " FROM alert_items ai"
            " LEFT JOIN form_d_offerings fo"
            "   ON fo.accn = ai.detail->>'accn'"
            " LEFT JOIN form_d_issuers i ON i.cik = fo.cik"
            f" WHERE ai.event_type = 'form_d'{ind_sql}"
            # qualify on deal size — closed raise OR filed target;
            # no-money filings are noise and never surface
            " AND GREATEST(COALESCE(fo.amount_sold,0),"
            "            COALESCE(fo.offering_amount,0)) >= :floor"
            f"{mode_sql}"
            " AND EXISTS ("
            "   SELECT 1 FROM subscriber_products sp"
            "   WHERE sp.user_id = :u AND sp.active"
            "   AND (sp.industries IS NULL"
            "        OR fo.industry_group = ANY(sp.industries))"
            "   AND (sp.states IS NULL"
            "        OR fo.state_or_country = ANY(sp.states))"
            "   AND (sp.min_sold IS NULL OR fo.amount_sold IS NULL"
            "        OR fo.amount_sold >= sp.min_sold))"
            " ORDER BY ai.created_at DESC LIMIT :n", p)
        _redact_leads(out["formd"], lvl)
        # industry filter types only Form D personas (trigger-source
        # angles are public companies — outside the Form D taxonomy —
        # and stay visible: they're the named-person product)
        pind = (" AND (pa.source <> 'formd'"
                " OR fo.industry_group = :ind)") if ind else ""
        # raise-kind radio — trigger-source angles pass 'closed'
        # and 'all'; 'intent' is a formd-only lens
        pmode = (" AND (pa.source <> 'formd'"
                 "      OR COALESCE(fo.amount_sold,0) >= :floor)"
                 if mode == "closed" else
                 " AND pa.source='formd'"
                 " AND COALESCE(fo.amount_sold,0) < :floor"
                 if mode == "intent" else "")
        out["persona"] = await asyncio.to_thread(
            db.execute_query,
            "SELECT pa.id, pa.play_type, pa.angle, pa.quote,"
            " pa.person_name, pa.person_title, pa.created_at,"
            " pa.source, sp.vertical,"
            " coalesce(st.symbol, fo.issuer_name) AS symbol,"
            " coalesce(st.category, 'funding') AS category,"
            " st.rule_id, st.severity,"
            " coalesce(st.accn, pa.form_d_accn) AS accn,"
            " fo.phone, fo.city, fo.state_or_country,"
            " fo.amount_sold, fo.offering_amount,"
            " fo.related_persons, i.website, i.verified,"
            " (pa.source='formd' AND COALESCE(fo.amount_sold,0)"
            "  < :floor) AS intent"
            " FROM persona_alerts pa"
            " JOIN subscriber_products sp ON sp.id = pa.product_id"
            " LEFT JOIN signal_triggers st ON st.id = pa.trigger_id"
            " LEFT JOIN form_d_offerings fo"
            "   ON fo.accn = pa.form_d_accn"
            " LEFT JOIN form_d_issuers i ON i.cik = fo.cik"
            " WHERE sp.user_id = :u AND sp.active"
            " AND sp.vertical = ANY(:classes)" + pmode +
            # read-time re-filter: a settings change narrows the
            # feed instantly even for angles generated earlier
            " AND (pa.source <> 'formd' OR ("
            "   GREATEST(COALESCE(fo.amount_sold,0),"
            "          COALESCE(fo.offering_amount,0)) >= :floor"
            "   AND (sp.industries IS NULL"
            "    OR fo.industry_group = ANY(sp.industries))"
            "   AND (sp.states IS NULL"
            "    OR fo.state_or_country = ANY(sp.states))"
            "   AND (sp.min_sold IS NULL"
            "        OR GREATEST(COALESCE(fo.amount_sold,0),"
            "           COALESCE(fo.offering_amount,0))"
            "           >= sp.min_sold)))" + pind +
            " ORDER BY pa.created_at DESC LIMIT :n",
            {"u": uid, "classes": biz, "n": limit,
             **p_floor,
             **({"ind": ind} if ind else {})})
        _redact_leads(out["persona"], lvl)
    return out


@router.get("")
async def list_alerts(
    status: Optional[str] = Query(default=None),
    symbol: Optional[str] = Query(default=None, pattern=SYM_RE),
    hours: int = Query(default=72, ge=1, le=24 * 30),
    limit: int = Query(default=100, ge=1, le=500),
):
    """Ranked alert inbox — newest/highest priority first.
    Lazy-kicks a background scan when the inbox is empty and no scan
    has run recently — nothing else schedules the catalyst scan, so
    without this the inbox stays empty forever."""
    items = await asyncio.to_thread(
        service.inbox, status=status, symbol=symbol, hours=hours,
        limit=limit)
    if not items:
        st = service.scan_status()
        last = st.get("last_run_at")
        stale = True
        if last:
            try:
                from datetime import datetime, timezone
                stale = (datetime.now(timezone.utc)
                         - datetime.fromisoformat(last)
                         ).total_seconds() > 1800
            except (ValueError, TypeError):
                pass
        if stale and not st.get("running"):
            _kick_scan()
    return {
        "count": len(items),
        "items": items,
        "regime": service.regime_card(),
        "scan": service.scan_status(),
    }


def _kick_scan(**kwargs) -> None:
    """Run the scan job on a daemon thread — the job does blocking
    provider calls inside coroutines, so running it on the API's event
    loop would freeze every other endpoint (stock pages 500'd)."""
    import threading
    threading.Thread(
        target=lambda: asyncio.run(service.run_scan_job(**kwargs)),
        daemon=True,
    ).start()


@router.post("/scan")
async def run_scan(request: ScanRequest | None = None):
    """Start a background scan over the portfolio ∪ watchlist universe.

    Returns immediately — poll GET /scan/status for progress/result.
    The scan is idempotent (fingerprint dedup) so frequent scans are safe.
    """
    req = request or ScanRequest()
    if service.scan_status()["running"]:
        return {"status": "already_running", **service.scan_status()}
    _kick_scan(
        lookback_days=req.lookback_days,
        auto_review_enabled=req.auto_review,
        max_reviews=req.max_reviews,
        portfolio_only=req.portfolio_only,
    )
    return {"status": "started"}


@router.get("/scan/status")
async def scan_status():
    """Current/last scan job state: running flag + last result."""
    return service.scan_status()


@router.post("/{alert_id}/review")
async def review(alert_id: str):
    """Kick a background swing review for one alert — returns
    immediately; poll /{alert_id}/review/status (was synchronous and
    timed out at 120s on heavy symbols)."""
    try:
        return await service.review_alert(alert_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="alert not found")


@router.get("/{alert_id}/review/status")
async def review_status(alert_id: str):
    return service.review_status(alert_id)


@router.post("/{alert_id}/dismiss")
async def dismiss(alert_id: str):
    if not service.dismiss_alert(alert_id):
        raise HTTPException(status_code=404, detail="alert not found or already handled")
    return {"status": "dismissed", "alert_id": alert_id}


@router.get("/patterns/stats")
async def pattern_stats():
    """Empirical per-pattern performance from evaluated setup signals."""
    from app.pattern_learning import pattern_stats as stats
    return {"stats": stats()}


@router.post("/patterns/evaluate")
async def evaluate_patterns():
    """Evaluate forward outcomes for pending setup signals (cron-able daily)."""
    from app.pattern_learning import evaluate_outcomes
    return await evaluate_outcomes()


@router.get("/stats")
async def alert_outcome_stats():
    """Empirical alert performance — which event types precede moves."""
    return {"stats": service.alert_stats()}


@router.post("/evaluate")
async def evaluate_alert_outcomes():
    """Evaluate forward outcomes for pending alerts (also runs at scan tail)."""
    return await service.evaluate_alert_outcomes()
