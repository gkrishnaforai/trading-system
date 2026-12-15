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
    # Form D raise — the flagship business signal: a company with
    # fresh cash buys services (acquisition) and hires (sourcing)
    "FUNDING": ("acquisition", "sourcing"),
    # a pooled fund raising = dry powder, not a hiring event —
    # investor products pitch/track, recruiters don't source from it
    "FUND_RAISE": ("acquisition",),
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


def _det_angle(trigger: dict, product: dict, play: str,
               ctx: dict) -> tuple[Optional[str], Optional[str], str]:
    """Deterministic angle — the same evidence the LLM saw, composed
    into a readable pitch. The facts are filed data either way; this
    removes the hallucination surface and the per-call cost. Rows are
    stamped model='deterministic' so the ledger shows provenance."""
    sells = (product.get("product_desc") or "your service"
             ).strip().rstrip(".")
    sym = trigger.get("symbol") or "The issuer"
    cat = trigger.get("category")
    if cat == "FUNDING" and trigger.get("intent"):
        lead = (f"{sym} filed intent to raise — money not yet moved,"
                f" earliest possible window")
    elif cat == "FUNDING":
        lead = f"{sym} closed a fresh raise"
    elif cat == "FUND_RAISE":
        lead = f"{sym} closed a new fund — fresh dry powder"
    else:
        rule = str(trigger.get("rule_id") or "event"
                   ).replace("_", " ")
        lead = f"{sym} — {cat} signal ({rule})"
    facts = "; ".join(c["raw_claim"] for c in ctx.get("claims", [])
                      if c.get("raw_claim"))
    if facts:
        lead += f" — {facts}"
    if play == "acquisition":
        hook = (f"A fresh event opens a buying/review window"
                f" — pitch {sells}.")
    else:
        hook = (f"People touched by this event may be open to new"
                f" roles — offer {sells}.")
    persons = ctx.get("persons") or []
    who = ""
    if persons and persons[0].get("person_name"):
        t = persons[0].get("person_title")
        who = (f" Named on filing: {persons[0]['person_name']}"
               + (f" ({t})." if t else "."))
    angle = f"{lead}. {hook}{who}"
    quote = ctx["quotes"][0] if ctx["quotes"] else None
    return angle[:600], quote, "deterministic"


def _matches_product(o: dict, p: dict) -> bool:
    """Product-scope filter — a product declares its coverage
    (industries/states/raise floor) and the translator only spends
    LLM pairs on offerings inside it. NULL field = unconstrained.
    The same shape re-applies at feed-read so a settings edit
    narrows the seat's list instantly."""
    inds = p.get("industries") or None
    if inds and o.get("industry_group") not in inds:
        return False
    sts = p.get("states") or None
    if sts and (o.get("state_or_country") or "").upper() \
            not in [s.upper() for s in sts]:
        return False
    floor = p.get("min_sold")
    # deal size = sold, else stated target — an intent filing is
    # covered by the product whose floor its TARGET clears
    deal = max(float(o.get("amount_sold") or 0),
               float(o.get("offering_amount") or 0))
    if floor and deal < float(floor):
        return False
    return True


def _formd_pseudo(offering: dict, floor: float = 0.0
                  ) -> tuple[dict, dict]:
    """Shape a Form D offering into the trigger+context pair
    angle writers expect — the structured fields ARE the evidence;
    officers/directors become the named-person surface. `intent`
    flags a filed-but-unsold raise (the pre-money signal)."""
    persons = offering.get("related_persons") or []
    if isinstance(persons, str):
        try:
            persons = json.loads(persons)
        except ValueError:
            persons = []
    sold = offering.get("amount_sold")
    offer = offering.get("offering_amount")
    intent = float(sold or 0) < float(floor)
    geo = " ".join(filter(None, [offering.get("city"),
                                 offering.get("state_or_country")]))
    fields = []
    if sold:
        sold_f = float(sold)
        fields.append(
            f"${sold_f:,.0f} sold" +
            (f" of ${float(offer):,.0f} offered" if offer else ""))
    elif offer:
        fields.append(f"targeting ${float(offer):,.0f} raise")
    if geo:
        fields.append(geo)
    if offering.get("industry_group"):
        fields.append(str(offering["industry_group"]))
    if offering.get("investor_count"):
        fields.append(f"{offering['investor_count']} investors")
    if offering.get("sale_date"):
        fields.append(f"first sale {offering['sale_date']}")
    if offering.get("phone"):
        fields.append(f"tel {offering['phone']}")
    pseudo = {
        "symbol": offering.get("issuer_name") or "private issuer",
        "category": ("FUND_RAISE" if offering.get("is_pooled_fund")
                     else "FUNDING"),
        "intent": intent,
        "rule_id": ("form_d_fund" if offering.get("is_pooled_fund")
                    else "form_d_intent" if intent else "form_d_raise"),
        "severity": "MEDIUM",
        "metric": "amount_sold",
        "value": sold,
        "delta_pct": None,
        "evidence": {},
    }
    ctx = {
        "evidence": {},
        # structured fields ride as synthetic claims — they reach the
        # prompt AND are verbatim-citeable (quotes: the LLM may only
        # copy what we supplied, so field lines are honest quotes)
        "claims": [{"claim_type": "field", "raw_claim": f,
                    "source_span": f} for f in fields[:6]],
        "persons": [{"person_name": p.get("name"),
                     "person_title": ", ".join(
                         p.get("relationships") or [])}
                    for p in persons[:4] if p.get("name")],
        "quotes": fields[:6],
    }
    return pseudo, ctx


def run(*, days: int = 7, max_pairs: int = _MAX_PAIRS) -> dict:
    """Fresh triggers × active products → persona_alerts. The LLM
    call happens at most once per (trigger, product) — dedupe is the
    cost bound, not the loop."""
    from app.database import db
    from app.signals import business_cfg
    cfg = business_cfg.load(db)
    days = int(cfg.get("persona.days") or days)
    max_pairs = int(cfg.get("persona.max_pairs") or max_pairs)
    # persona.llm — deterministic composer by default; the LLM is
    # the admin's opt-in polish pass, not the production path
    angle_fn = _llm_angle if cfg.get("persona.llm") else _det_angle
    products = db.execute_query(
        "SELECT id, user_id, vertical, product_desc, play_types,"
        " industries, states, min_sold"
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
    # formd dedupe is forever (an offering is immutable) — separate
    # keyspace so an accn can't collide with a trigger id
    done |= {r["k"] for r in (db.execute_query(
        "SELECT 'fd:' || form_d_accn || '|' || product_id AS k"
        " FROM persona_alerts WHERE form_d_accn IS NOT NULL") or [])}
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
                angle, quote, model = angle_fn(t, p, play, ctx)
            except Exception as exc:
                logger.warning("persona angle %s/%s: %s",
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

    # -- Form D raises → angles ------------------------------------------------
    # Funding decays slower than an 8-K print (~60d window per the
    # intent-data lit) — separate lookback, amendments excluded.
    fdays = int(cfg.get("persona.formd_days") or 45)
    # deal-size gate = the closed/intent/junk split: sold OR stated
    # target >= floor qualifies (intent filings get angles too —
    # the pre-money window is the earliest lead there is); a filing
    # with no money data at all is noise and never generates
    floor = float(cfg.get("formd.alert_min_sold") or 0)
    offerings = db.execute_query(
        "SELECT accn, cik, issuer_name, industry_group,"
        " is_pooled_fund, amount_sold, offering_amount,"
        " investor_count, city, state_or_country, filing_date,"
        " sale_date, phone, related_persons"
        " FROM form_d_offerings WHERE NOT is_amendment"
        " AND filing_date > CURRENT_DATE - :d"
        " AND GREATEST(COALESCE(amount_sold,0),"
        "            COALESCE(offering_amount,0)) >= :floor"
        " ORDER BY filing_date DESC NULLS LAST LIMIT 100",
        {"d": fdays, "floor": floor}) or []
    for o in offerings:
        pseudo, ctx = _formd_pseudo(o, floor)
        for p in products:
            if pairs >= max_pairs:
                break
            if not _matches_product(o, p):
                continue            # out of this seat's coverage
            play = _pick_play(pseudo["category"],
                              p.get("play_types") or [])
            key = f"fd:{o['accn']}|{p['id']}"
            if not play or key in done:
                continue
            pairs += 1
            try:
                angle, quote, model = angle_fn(
                    pseudo, p, play, ctx)
            except Exception as exc:
                logger.warning("persona angle formd %s/%s: %s",
                               o["accn"], p["id"], exc)
                continue
            if not angle:
                continue
            persons = ctx["persons"] or [{}]
            res = db.execute_update(
                "INSERT INTO persona_alerts (product_id, trigger_id,"
                " source, form_d_accn, play_type, angle, quote,"
                " person_name, person_title, model) VALUES"
                " (:pi,NULL,'formd',:fa,:pt,:a,:q,:pn,:pti,:m)"
                " ON CONFLICT (form_d_accn, product_id)"
                " WHERE form_d_accn IS NOT NULL DO NOTHING",
                {"pi": p["id"], "fa": o["accn"], "pt": play,
                 "a": angle, "q": quote,
                 "pn": persons[0].get("person_name"),
                 "pti": persons[0].get("person_title"), "m": model})
            written += 1 if res > 0 else 0
    return {"status": "ok", "products": len(products),
            "triggers": len(triggers), "offerings": len(offerings),
            "pairs": pairs, "written": written}
