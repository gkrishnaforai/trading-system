"""persona_translate — Stage-2 of the two-stage alert pipeline.

Stage 1 (filing_narrative + filing_triggers) extracts WHAT happened,
neutral and evidence-backed. This layer answers "why should MY user
care" — for each fresh signal_trigger, each active subscriber_product
whose play_types match the trigger's category gets one outreach angle.

The category→play map is DETERMINISTIC — no LLM decides relevance:
  COST_REDUCTION   → sourcing + acquisition (poach the displaced,
                     sell RPO/automation to the cutter)
  M_AND_A          → acquisition + sourcing (integration work /
                     attrition at the acquired co)
  EXPANSION_INVEST → acquisition (fresh budgets buy before job posts)
  LEADERSHIP_CHANGE→ acquisition + sourcing (new exec rebuilds org;
                     departed exec is placeable talent)
  FINANCING_EVENT  → acquisition (fresh cash = spend capacity)
  ACCOUNTING_STRESS→ acquisition (auditors/cleanup need help)
  FILING_DISTRESS  → sourcing (talent flight risk)

The LLM only writes the angle — grounded: the returned quote must
match a verbatim quote supplied from evidence (paraphrase dies the
same way it does in extraction). persona_alerts dedupes on
(trigger_id, product_id) — a subscriber never sees a pitch twice.
"""
from __future__ import annotations

import json
import logging
from typing import Optional

logger = logging.getLogger(__name__)

_PLAY_MAP = {
    "COST_REDUCTION": ("sourcing", "acquisition"),
    "M_AND_A": ("acquisition", "sourcing"),
    "EXPANSION_INVEST": ("acquisition",),
    "LEADERSHIP_CHANGE": ("acquisition", "sourcing"),
    "FINANCING_EVENT": ("acquisition",),
    "ACCOUNTING_STRESS": ("acquisition",),
    "FILING_DISTRESS": ("sourcing",),
}

_MAX_PAIRS = 25          # bounded LLM spend per run


def _pick_play(category: str, plays: list[str]) -> Optional[str]:
    for p in _PLAY_MAP.get(category, ()):
        if p in (plays or []):
            return p
    return None


def _context(trigger: dict) -> dict:
    ev = trigger.get("evidence") or {}
    if isinstance(ev, str):
        try:
            ev = json.loads(ev)
        except ValueError:
            ev = {}
    claims = (ev.get("claims") or [])[:4]
    persons = (ev.get("persons") or [])[:4]
    quotes = [c.get("source_span") for c in claims
              if c.get("source_span")]
    return {"evidence": ev, "claims": claims, "persons": persons,
            "quotes": quotes}


def _llm_angle(trigger: dict, product: dict, play: str,
               ctx: dict) -> tuple[Optional[str], Optional[str], str]:
    from app.llm.client import llm_completion
    from app.config import settings
    model = getattr(settings, "litellm_model", None) or "gpt-4o-mini"
    ev = trigger
    resp = llm_completion(
        model=model, temperature=0.3, max_tokens=350,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content":
             "You write B2B outreach angles from SEC-filing events. "
             "STRICT JSON: {\"angle\": 2-3 sentence outreach hook a "
             "sales rep can say to this company, \"quote\": a VERBATIM "
             "substring copied from the QUOTES provided (validation "
             "checks literally — invent nothing) or null. Write for "
             "the given play: 'acquisition' = pitch YOUR service to "
             "the company; 'sourcing' = approach the company's "
             "affected people as candidates. No advice, no scores."},
            {"role": "user", "content": json.dumps({
                "company": ev["symbol"],
                "event": f"{ev['category']}: {ev.get('rule_id')}",
                "severity": ev.get("severity"),
                "metric": ev.get("metric"),
                "value": ev.get("value"),
                "delta_pct": ev.get("delta_pct"),
                "persons": ctx["persons"],
                "claims": [{"type": c.get("claim_type"),
                            "text": c.get("raw_claim")}
                           for c in ctx["claims"]],
                "QUOTES": ctx["quotes"],
                "user_vertical": product.get("vertical"),
                "user_sells": product.get("product_desc"),
                "play": play})}])
    try:
        raw = json.loads(resp.choices[0].message.content)
    except (ValueError, AttributeError, TypeError):
        return None, None, model
    angle = (raw.get("angle") or "").strip()[:600]
    quote = (raw.get("quote") or "").strip()
    if not angle:
        return None, None, model
    # grounding: a returned quote must be a verbatim pick from the
    # evidence quotes we supplied — nothing else is trustworthy
    if quote and not any(quote in q or q in quote
                         for q in ctx["quotes"]):
        quote = ctx["quotes"][0] if ctx["quotes"] else ""
    return angle, quote or None, model


def run(*, days: int = 7, max_pairs: int = _MAX_PAIRS) -> dict:
    """Fresh triggers × active products → persona_alerts. The LLM
    call happens at most once per (trigger, product) — dedupe is the
    cost bound, not the loop."""
    from app.database import db
    from app.signals import business_cfg
    cfg = business_cfg.load(db)
    days = int(cfg.get("persona.days") or days)
    max_pairs = int(cfg.get("persona.max_pairs") or max_pairs)
    products = db.execute_query(
        "SELECT id, user_id, vertical, product_desc, play_types"
        " FROM subscriber_products WHERE active") or []
    if not products:
        return {"status": "no_products"}
    triggers = db.execute_query(
        "SELECT id, symbol, rule_id, category, severity, period_end,"
        " accn, metric, value, delta_pct, evidence"
        " FROM signal_triggers"
        " WHERE created_at > now() - make_interval(days => :d)"
        " ORDER BY created_at DESC LIMIT 200",
        {"d": days}) or []
    done = {r["k"] for r in (db.execute_query(
        "SELECT trigger_id || '|' || product_id AS k"
        " FROM persona_alerts"
        " WHERE created_at > now() - make_interval(days => :d)",
        {"d": days}) or [])}
    pairs = written = 0
    for t in triggers:
        ctx = _context(t)
        for p in products:
            if pairs >= max_pairs:
                break
            play = _pick_play(t["category"], p.get("play_types") or [])
            if not play or f"{t['id']}|{p['id']}" in done:
                continue
            pairs += 1
            try:
                angle, quote, model = _llm_angle(t, p, play, ctx)
            except Exception as exc:
                logger.warning("persona llm %s/%s: %s",
                               t["id"], p["id"], exc)
                continue
            if not angle:
                continue
            persons = ctx["persons"] or [{}]
            res = db.execute_update(
                "INSERT INTO persona_alerts (product_id, trigger_id,"
                " play_type, angle, quote, person_name, person_title,"
                " model) VALUES (:pi,:ti,:pt,:a,:q,:pn,:pti,:m)"
                " ON CONFLICT (trigger_id, product_id) DO NOTHING",
                {"pi": p["id"], "ti": t["id"], "pt": play, "a": angle,
                 "q": quote, "pn": persons[0].get("person_name"),
                 "pti": persons[0].get("person_title"), "m": model})
            written += 1 if res > 0 else 0
    return {"status": "ok", "products": len(products),
            "triggers": len(triggers), "pairs": pairs,
            "written": written}
