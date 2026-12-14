"""filing_triggers — deterministic event rules over fact_observations
+ edgar_filings item lists. No LLM anywhere in this module.

The numbers-first layer: iXBRL facts and 8-K items fire signal_triggers
rows before (and independently of) narrative extraction — a triggered
filing already carries the metric, the period and the evidence, so the
alert that fans out cites hard data; narrative_claims join on accession
to add the management story.

Rule shapes (the _RULES registry, versioned like the health curves):

  presence — an episodic tag reported > 0 where none was:
             RestructuringCharges, impairment losses, acquisition
             spend. Cooldown suppresses re-fires on serial reporters.
  delta    — a flow tag breaches a QoQ/YoY threshold on STANDALONE
             quarters: SG&A cuts, R&D/capex spikes.

Duration discipline (the YTD trap): companyfacts reports income/cash-
flow tags both as ~90-day standalone values AND cumulative YTD (6mo
in Q2, 9mo in Q3). Comparing a 9-month YTD to a 3-month quarter would
hallucinate +200% spikes — so the series keeps only 80-100-day
durations, deriving missing standalone quarters from consecutive YTD
differences (YTD9 - YTD6 = Q3) when the filer only reported cumulative.

Form-event rules read edgar_filings.items ('2.02,5.02') — no document
fetch needed: a 5.02 8-K IS the event.

Dedupe: UNIQUE(symbol, rule_id, period_end) — amendments re-filing the
same period can't double-fire; each new period is a legitimately new
signal. Alerts fingerprint identically into alert_items.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, timedelta
from typing import Any, Optional

logger = logging.getLogger(__name__)

_VERSION = "trigger_rules_v1"

# forward-looking window — a backfill pass must not fire hundreds of
# historical "events"; only facts whose period ended recently qualify
_FACT_WINDOW_DAYS = 210
_EVENT_LOOKBACK_DAYS = 45

_CATEGORIES = (
    "COST_REDUCTION", "M_AND_A", "EXPANSION_INVEST", "LEADERSHIP_CHANGE",
    "FINANCING_EVENT", "ACCOUNTING_STRESS", "FILING_DISTRESS",
)

_DIRECTION = {"COST_REDUCTION": "FLAT", "M_AND_A": "UP",
              "EXPANSION_INVEST": "UP", "LEADERSHIP_CHANGE": "FLAT",
              "FINANCING_EVENT": "FLAT", "ACCOUNTING_STRESS": "DOWN",
              "FILING_DISTRESS": "DOWN"}
_MATERIALITY = {"high": "HIGH", "medium": "MEDIUM", "low": "LOW"}

_FACT_RULES = [
    # -- presence: episodic tags — reporting one IS the event -----------
    {"id": "restructuring_charge", "kind": "presence",
     "tags": ["RestructuringCharges",
              "RestructuringChargesAndOtherCosts",
              "RestructuringReserve",
              "SeveranceCosts",
              "ExitOrDisposalCostObligations"],
     "category": "COST_REDUCTION", "severity": "high",
     "cooldown_days": 90,
     "title": "restructuring/separation charges disclosed"},
    {"id": "impairment", "kind": "presence",
     "tags": ["GoodwillImpairmentLosses", "GoodwillImpairmentLoss",
              "AssetImpairmentCharges",
              "ImpairmentOfLongLivedAssetsHeldForUse",
              "IntangibleAssetImpairmentCharges"],
     "category": "ACCOUNTING_STRESS", "severity": "high",
     "cooldown_days": 90,
     "title": "asset/goodwill impairment disclosed"},
    {"id": "acquisition_spend", "kind": "presence",
     "tags": ["PaymentsToAcquireBusinessNetOfCashAcquired",
              "PaymentsToAcquireBusinessesAndOtherIntangibleAssets",
              "PaymentsToAcquireProductiveAssets"],
     "category": "M_AND_A", "severity": "high",
     "cooldown_days": 30,
     "title": "acquisition cash out the door"},
    # -- delta: flow-tag breaches on standalone quarters ----------------
    {"id": "sga_cut_qoq", "kind": "delta", "cmp": "qoq", "dir": "down",
     "tags": ["SellingGeneralAndAdministrativeExpense"],
     "pct": 0.10, "category": "COST_REDUCTION", "severity": "medium",
     "title": "SG&A down >10% QoQ — cost program"},
    {"id": "rd_spike_yoy", "kind": "delta", "cmp": "yoy", "dir": "up",
     "tags": ["ResearchAndDevelopmentExpense"],
     "pct": 0.15, "category": "EXPANSION_INVEST", "severity": "medium",
     "title": "R&D up >15% YoY — investment cycle"},
    {"id": "capex_spike_yoy", "kind": "delta", "cmp": "yoy", "dir": "up",
     "tags": ["PaymentsToAcquirePropertyPlantAndEquipment"],
     "pct": 0.15, "category": "EXPANSION_INVEST", "severity": "medium",
     "title": "capex up >15% YoY — build-out"},
]

# 8-K item → trigger. items is SEC's comma-joined list per filing.
_ITEM_RULES = [
    {"item": "5.02", "rule": "leadership_change",
     "category": "LEADERSHIP_CHANGE", "severity": "high",
     "title": "officer/director change (8-K 5.02)"},
    {"item": "2.01", "rule": "acquisition_close",
     "category": "M_AND_A", "severity": "high",
     "title": "acquisition completed (8-K 2.01)"},
    {"item": "1.01", "rule": "material_agreement",
     "category": "M_AND_A", "severity": "medium",
     "title": "material definitive agreement (8-K 1.01)"},
    {"item": "3.02", "rule": "unregistered_equity",
     "category": "FINANCING_EVENT", "severity": "medium",
     "title": "unregistered equity sale (8-K 3.02)"},
    {"item": "1.02", "rule": "agreement_termination",
     "category": "ACCOUNTING_STRESS", "severity": "medium",
     "title": "material agreement terminated (8-K 1.02)"},
    {"item": "1.03", "rule": "bankruptcy",
     "category": "FILING_DISTRESS", "severity": "high",
     "title": "bankruptcy/receivership (8-K 1.03)"},
    {"item": "2.05", "rule": "layoff_disposal",
     "category": "COST_REDUCTION", "severity": "high",
     "title": "exit/disposal costs — layoffs/closures (8-K 2.05)"},
    {"item": "2.03", "rule": "direct_obligation",
     "category": "FINANCING_EVENT", "severity": "medium",
     "title": "direct financial obligation (8-K 2.03)"},
    {"item": "4.01", "rule": "auditor_change",
     "category": "ACCOUNTING_STRESS", "severity": "high",
     "title": "auditor change (8-K 4.01)"},
    {"item": "4.02", "rule": "non_reliance",
     "category": "ACCOUNTING_STRESS", "severity": "high",
     "title": "non-reliance on prior financials (8-K 4.02)"},
]
_FORM_RULES = [
    {"form": "NT 10-Q", "rule": "late_filing_q",
     "category": "FILING_DISTRESS", "severity": "high",
     "title": "NT 10-Q — late quarterly filing"},
    {"form": "NT 10-K", "rule": "late_filing_k",
     "category": "FILING_DISTRESS", "severity": "high",
     "title": "NT 10-K — late annual filing"},
]


# -- standalone-quarter series ------------------------------------------

def _standalone_series(rows: list[dict]) -> list[dict]:
    """Duration facts (one tag) → standalone-quarter points,
    period_end-asc. Direct 80-100d durations win; cumulative YTD rows
    fill gaps by subtraction (YTD9 - YTD6 = Q3 standalone). Newest
    filed_at wins on duplicate durations (amendments)."""
    direct: dict[date, dict] = {}
    cumulative: dict[date, dict] = {}          # period_end -> longest YTD row
    for r in rows:
        ps, pe = r.get("period_start"), r.get("period_end")
        if ps is None or pe is None or r.get("value") is None:
            continue
        dur = (pe - ps).days
        prev = direct.get(pe) if 80 <= dur <= 100 else cumulative.get(pe)
        if prev is None or (r.get("filed_at") or "") > (prev.get("filed_at") or ""):
            slot = direct if 80 <= dur <= 100 else cumulative
            slot[pe] = {**r, "_dur": dur}
    series = list(direct.values())
    # YTD-derive: a cumulative row minus the last REPORTED point at an
    # earlier period_end in the same fiscal year (same period_start) —
    # YTD6 - Q1 = Q2, YTD9 - YTD6 = Q3. Never subtract derived points.
    reported = {**cumulative, **direct}
    for cur in sorted(cumulative.values(), key=lambda r: r["period_end"]):
        if cur["period_end"] in direct:
            continue                       # already have the quarter
        prev = [r for pe, r in reported.items()
                if pe < cur["period_end"]
                and r["period_start"] == cur["period_start"]]
        if not prev:
            continue
        base = max(prev, key=lambda r: r["period_end"])
        derived = dict(cur)
        derived["value"] = float(cur["value"]) - float(base["value"])
        derived["_derived"] = True
        series.append(derived)
    series.sort(key=lambda r: r["period_end"])
    return series


def _year_ago(series: list[dict], period_end: date) -> Optional[dict]:
    lo, hi = period_end - timedelta(days=380), period_end - timedelta(days=340)
    for r in series:
        if lo <= r["period_end"] <= hi:
            return r
    return None


# -- rule evaluation ------------------------------------------------------

def _recent_fired(db, symbol: str, rule_id: str, days: int) -> bool:
    return bool(db.execute_query(
        "SELECT 1 FROM signal_triggers WHERE symbol=:s AND rule_id=:r"
        " AND period_end > CURRENT_DATE - :d",
        {"s": symbol, "r": rule_id, "d": days}))


def _fire(db, *, symbol: str, cik: Optional[str], rule: dict,
          period_end: date, metric=None, value=None, prior=None,
          delta=None, unit=None, accn=None, form_type=None,
          filed_at=None, evidence=None) -> bool:
    """Insert one trigger; True when it actually fired (dedupe-safe)."""
    res = db.execute_update(
        "INSERT INTO signal_triggers (symbol, cik, rule_id, category,"
        " severity, period_end, accn, form_type, filed_at, metric,"
        " value, prior_value, delta_pct, unit, evidence) VALUES"
        " (:s,:c,:r,:cat,:sev,:pe,:a,:ft,:fa,:m,:v,:pv,:d,:u,"
        " CAST(:e AS jsonb)) ON CONFLICT (symbol, rule_id, period_end)"
        " DO NOTHING",
        {"s": symbol, "c": cik, "r": rule["id"], "cat": rule["category"],
         "sev": rule["severity"], "pe": str(period_end), "a": accn,
         "ft": form_type, "fa": filed_at, "m": metric,
         "v": value, "pv": prior, "d": delta, "u": unit,
         "e": json.dumps(evidence) if evidence else None})
    fired = res > 0   # ON CONFLICT DO NOTHING → 0 on re-run
    if fired:
        _alert(db, symbol, rule, period_end, metric=metric, value=value,
               delta=delta, accn=accn, form_type=form_type)
    return fired


def _alert(db, symbol: str, rule: dict, period_end: date, *,
           metric=None, value=None, delta=None, accn=None,
           form_type=None) -> None:
    fp = hashlib.sha1(
        f"trigger:{symbol}|{rule['id']}|{period_end}".encode()
    ).hexdigest()[:32]
    cat = rule["category"]
    db.execute_update(
        "INSERT INTO alert_items (symbol, event_type, direction,"
        " materiality, title, detail, fingerprint, source,"
        " source_timestamp, status, priority_score) VALUES"
        " (:s,'signal_trigger',:di,:m,:t,CAST(:de AS jsonb),:fp,"
        " 'filing_triggers',now(),'new',120)"
        " ON CONFLICT (fingerprint) DO NOTHING",
        {"s": symbol, "di": _DIRECTION.get(cat, "FLAT"),
         "m": _MATERIALITY.get(rule["severity"], "MEDIUM"),
         "t": f"{symbol}: {rule['title']}",
         "de": json.dumps({"rule": rule["id"], "category": cat,
                          "period_end": str(period_end),
                          "metric": metric, "value": value,
                          "delta_pct": delta, "accession": accn,
                          "form_type": form_type}),
         "fp": fp})


def _eval_facts(db, symbol: str, cik: str, horizon: date,
                cfg: Optional[dict] = None) -> int:
    fired = 0
    disabled = set((cfg or {}).get("triggers.disabled") or [])
    cooldowns = (cfg or {}).get("triggers.cooldown_days") or {}
    for rule in _FACT_RULES:
        if rule["id"] in disabled:
            continue
        rows = db.execute_query(
            "SELECT period_start, period_end, value, unit, accn, form,"
            " filed_at FROM fact_observations"
            " WHERE cik=:c AND tag = ANY(:tags) AND NOT is_derived"
            " ORDER BY period_end, filed_at",
            {"c": cik, "tags": rule["tags"]})
        if not rows:
            continue
        if rule["kind"] == "presence":
            latest = max(rows, key=lambda r: (r["period_end"],
                                              r.get("filed_at") or ""))
            if latest["period_end"] < horizon \
                    or not float(latest["value"] or 0) > 0:
                continue
            if _recent_fired(db, symbol, rule["id"],
                             cooldowns.get(rule["id"],
                                          rule.get("cooldown_days",
                                                   90))):
                continue
            fired += _fire(
                db, symbol=symbol, cik=cik, rule=rule,
                period_end=latest["period_end"],
                metric=rule["tags"][0], value=float(latest["value"]),
                unit=latest.get("unit"), accn=latest.get("accn"),
                form_type=latest.get("form"), filed_at=latest.get("filed_at"),
                evidence={"tag": rule["tags"], "observed": {
                    "value": float(latest["value"]),
                    "period_end": str(latest["period_end"]),
                    "accn": latest.get("accn")}})
            continue
        # delta rules need a standalone-quarter series
        series = _standalone_series(rows)
        if not series:
            continue
        cur = series[-1]
        if cur["period_end"] < horizon:
            continue
        base = (series[-2] if rule["cmp"] == "qoq" and len(series) > 1
                else _year_ago(series, cur["period_end"]))
        if not base or not float(base["value"] or 0):
            continue
        d = float(cur["value"]) / abs(float(base["value"])) - 1
        hit = (d <= -rule["pct"]) if rule["dir"] == "down" \
            else (d >= rule["pct"])
        if not hit:
            continue
        fired += _fire(
            db, symbol=symbol, cik=cik, rule=rule,
            period_end=cur["period_end"], metric=rule["tags"][0],
            value=float(cur["value"]), prior=float(base["value"]),
            delta=round(d, 4), unit=cur.get("unit"),
            accn=cur.get("accn"), form_type=cur.get("form"),
            filed_at=cur.get("filed_at"),
            evidence={"tag": rule["tags"], "cmp": rule["cmp"],
                      "derived": bool(cur.get("_derived")),
                      "base_period": str(base["period_end"])})
    return fired


def _eval_form_events(db, symbol: str, cik: str,
                      lookback: date,
                      cfg: Optional[dict] = None) -> int:
    fired = 0
    disabled = set((cfg or {}).get("triggers.disabled") or [])
    filings = db.execute_query(
        "SELECT accession_number, form, items, filing_date, filed_at"
        " FROM edgar_filings WHERE cik=:c"
        " AND (form IN ('NT 10-Q','NT 10-K') OR form='8-K')"
        " AND filing_date >= :lb",
        {"c": cik, "lb": str(lookback)})
    for f in filings or []:
        fdate = f.get("filing_date")
        if fdate is None:
            continue
        rules = [r for r in _FORM_RULES if r["form"] == f.get("form")]
        if f.get("form") == "8-K" and f.get("items"):
            items = {i.strip() for i in str(f["items"]).split(",")}
            rules += [r for r in _ITEM_RULES if r["item"] in items]
        for rule in rules:
            if rule["rule"] in disabled:
                continue
            fired += _fire(
                db, symbol=symbol, cik=cik,
                rule={**rule, "id": rule["rule"]},
                period_end=fdate, accn=f.get("accession_number"),
                form_type=f.get("form"), filed_at=f.get("filed_at"),
                evidence={"items": f.get("items"), "form": f.get("form")})
    return fired


def story_join(db, *, days: int = 14, limit: int = 100) -> int:
    """Attach the narrative to fired triggers — the metric + story
    payload. Triggers fire on facts/items before (or without) LLM
    extraction; this pass back-fills evidence.claims/persons from
    filing_extractions + leadership_changes on the same accession,
    then mirrors the story into the alert_items detail so what fans
    out carries the quotable line, not just the number."""
    todo = db.execute_query(
        "SELECT id, symbol, rule_id, period_end, accn"
        " FROM signal_triggers"
        " WHERE accn IS NOT NULL"
        "   AND (evidence IS NULL OR NOT (evidence ? 'claims'))"
        "   AND created_at > now() - make_interval(days => :d)"
        " ORDER BY created_at DESC LIMIT :n",
        {"d": days, "n": limit}) or []
    joined = 0
    for t in todo:
        claims = db.execute_query(
            "SELECT section, claim_type, raw_claim, source_span"
            " FROM filing_extractions WHERE accession_number=:a"
            " ORDER BY created_at LIMIT 6",
            {"a": t["accn"]}) or []
        persons = db.execute_query(
            "SELECT person_name, person_title, change_type, effective"
            " FROM leadership_changes WHERE accn=:a LIMIT 8",
            {"a": t["accn"]}) or []
        if not claims and not persons:
            continue            # extraction hasn't landed — next run
        story = {"claims": [dict(c) for c in claims],
                 "persons": [dict(p) for p in persons]}
        db.execute_update(
            "UPDATE signal_triggers"
            " SET evidence = coalesce(evidence,'{}'::jsonb)"
            "            || CAST(:j AS jsonb) WHERE id=:i",
            {"j": json.dumps(story), "i": t["id"]})
        fp = hashlib.sha1(
            f"trigger:{t['symbol']}|{t['rule_id']}|{t['period_end']}"
            .encode()).hexdigest()[:32]
        db.execute_update(
            "UPDATE alert_items"
            " SET detail = coalesce(detail,'{}'::jsonb)"
            "          || CAST(:j AS jsonb) WHERE fingerprint=:f",
            {"j": json.dumps({"story": story}), "f": fp})
        joined += 1
    return joined


def run(symbols: list[str], *,
        event_lookback_days: int = _EVENT_LOOKBACK_DAYS,
        fact_window_days: int = _FACT_WINDOW_DAYS) -> dict[str, Any]:
    """Evaluate every rule for the tracked symbols. Idempotent — the
    UNIQUE key makes re-runs confirmations, never duplicates."""
    from app.database import db
    from app.signals import business_cfg
    cfg = business_cfg.load(db)
    today = date.today()
    horizon = today - timedelta(days=fact_window_days)
    lookback = today - timedelta(days=event_lookback_days)
    ents = db.execute_query(
        "SELECT symbol, cik FROM edgar_entities WHERE symbol = ANY(:s)",
        {"s": [s.upper() for s in symbols]})
    ciks = {r["symbol"].upper(): r["cik"] for r in ents or []}
    fired = skipped = 0
    for sym in symbols:
        cik = ciks.get(sym.upper())
        if not cik:
            skipped += 1
            continue
        fired += _eval_facts(db, sym.upper(), cik, horizon, cfg)
        fired += _eval_form_events(db, sym.upper(), cik, lookback, cfg)
    joined = story_join(db)
    return {"symbols": len(symbols), "resolved": len(ciks),
            "skipped": skipped, "fired": fired,
            "stories_joined": joined}
