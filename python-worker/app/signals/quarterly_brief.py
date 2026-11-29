"""quarterly_brief — the AI-summary INPUT PACKET builder.

When the `ai-quarter-brief` flag ships, the LLM receives THIS
packet — assembled deterministically from journaled SEC data,
never free text or provider numbers. The packet is the grounding
contract: every figure carries its accession so the model cites
evidence IDs instead of inventing numbers (the classic "ghost
citation" failure in financial LLM summaries).

Anti-hallucination design (mirrors the citation-grounded
benchmarks — precision is won by structured inputs + programmatic
output checks, not prompt adjectives):

  1. Structured input only — resolved statements, health journal,
     verbatim commitments. No transcripts, no prose to paraphrase.
  2. Every figure carries `evidence` — accession number or the
     packet path it came from. Output must cite these IDs.
  3. Quote-or-null — absent fields stay absent; the model is told
     the packet is the universe, gaps are facts not blanks to fill.
  4. Postcheck (owned by the future job, contract documented here):
     every number in the LLM's output must appear verbatim in the
     packet — drop claims that don't, never "fix" them.
  5. Backward vs forward separation — `reported` (what printed)
     and `guidance` (what management committed) are different
     sections so quarter results can never masquerade as outlook.

Flag: when `AI_QUARTER_BRIEF` env enables, the `ai-quarter-brief`
JOBS entry calls input_packet() per (symbol, quarter) → LLM via
llm_completion → grounded output → brief table. Do not call the
LLM without this packet; do not hand-edit packet fields post-hoc.
"""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from typing import Any, Optional

logger = logging.getLogger(__name__)

_EPS_TAGS = ("EarningsPerShareDiluted",
             "EarningsPerShareBasicAndDiluted",
             "EarningsPerShareBasic")
_DIV_TAGS = ("CommonStockDividendsPerShareDeclared",
             "CommonStockDividendsPerShareCashPaid")

# output contract the future job enforces — kept here so the packet
# builder and the verifier never drift apart
OUTPUT_SCHEMA = {
    "headline": "one sentence — the quarter in numbers",
    "summary": "3-5 sentences, plain language",
    "reported": [{"metric": "str", "value": "as in packet",
                  "evidence": "accession or packet path"}],
    "guidance": [{"claim": "what mgmt committed", "direction":
                  "raised|cut|reaffirmed|new",
                  "evidence": "commitment source"}],
    "sentiment": {"label": "improving|stable|deteriorating|mixed",
                  "signals": ["grounded reasons only"]},
    "dividend": {"per_share": "number|null",
                 "change": "raised|flat|cut|null",
                 "coverage": "payout ratio or null"},
    "gaps": ["what a reader would expect that the packet lacks"],
}

GROUNDING_RULES = (
    "Every numeric claim must carry an `evidence` field naming the "
    "accession or packet path it came from. If a number is not in "
    "the packet it does not exist — return null and name it in "
    "`gaps`. Reported results and forward guidance are separate "
    "sections; never blend them. Verbatim quotes only — no "
    "paraphrased quotes.")


def _jsonable(v):
    """Packets are json.dumps'd into the prompt — every date and
    Decimal in a DB row must survive that walk."""
    from datetime import datetime
    from decimal import Decimal
    if isinstance(v, (date, datetime)):
        return v.isoformat()[:10] if isinstance(v, date) and not \
            isinstance(v, datetime) else v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v


def _pe(r) -> Optional[date]:
    v = r.get("pe") or r.get("period_end") or r.get("fiscal_date_ending")
    if v is None:
        return None
    return v.date() if hasattr(v, "date") else \
        date.fromisoformat(str(v)[:10])


def _quarter_facts(db, cik, pe: date, tags, unit_ok=True) -> Optional[dict]:
    """Standalone-quarter observation for one period — the strict
    75-105d span rule the streaks already enforce."""
    tag_list = ",".join(f"'{t}'" for t in tags)
    rows = db.execute_query(
        f"SELECT period_end, period_start, value, tag, accn, filed_at"
        f" FROM fact_observations WHERE cik=:c AND tag IN ({tag_list})"
        "  AND period_start IS NOT NULL"
        "  AND period_end - period_start BETWEEN 75 AND 105"
        "  AND period_end BETWEEN :a AND :b"
        " ORDER BY filed_at DESC",
        {"c": cik, "a": pe - timedelta(days=21),
         "b": pe + timedelta(days=21)})
    if not rows:
        return None
    rank = {t: i for i, t in enumerate(tags)}
    rows.sort(key=lambda r: rank.get(r["tag"], 9))
    r = rows[0]
    return {"value": r["value"], "tag": r["tag"],
            "evidence": r["accn"], "filed": str(r["filed_at"] or "")}


def input_packet(db, symbol: str,
                 period_end: Optional[date] = None) -> dict:
    """Assemble the full grounded input for one (symbol, quarter).

    period_end=None → the latest health-journal quarter. Returns
    None-ish honest packet (coverage flags) when the symbol has no
    EDGAR dossier — the future job skips on `packet["coverage"]`.
    """
    from app.database import db as _db  # caller may pass fake
    db = db or _db
    s = symbol.upper()

    ent = (db.execute_query(
        "SELECT cik, symbol, entity_name, sic, sic_description,"
        " fy_end FROM edgar_entities WHERE symbol=%s", [s]) or [])
    cik = ent[0]["cik"] if ent else None

    if period_end is None:
        latest = db.execute_query(
            "SELECT period_end FROM company_health_quarterly"
            " WHERE symbol=%s AND NOT superseded"
            " ORDER BY period_end DESC LIMIT 1", [s])
        if not latest:
            return {"symbol": s, "coverage": "no_dossier",
                    "packet": None}
        period_end = _pe(latest[0])

    pe = period_end
    health = db.execute_query(
        "SELECT period_end, score, verdict, coverage_pct,"
        " confidence, trend, score_delta, previous_score,"
        " category_scores, drivers, red_flags, filing_accn,"
        " ewf_state, quality_score, computed_at"
        " FROM company_health_quarterly WHERE symbol=%s"
        " AND period_end=%s AND NOT superseded"
        " ORDER BY computed_at DESC LIMIT 1", [s, pe]) or []
    h = health[0] if health else {}

    stmt = lambda table, cols: db.execute_query(
        f"SELECT {cols} FROM {table} WHERE symbol=%s"
        "  AND data_source='sec_edgar' AND fiscal_date_ending=%s"
        " LIMIT 1", [s, pe]) or []
    income = stmt("income_statements",
                  "total_revenue, gross_profit, operating_income,"
                  " net_income, research_and_development,"
                  " interest_expense, income_tax_expense")
    balance = stmt("balance_sheets",
                   "total_assets, total_liabilities,"
                   " total_shareholder_equity,"
                   " cash_and_cash_equivalents, long_term_debt")
    cashflow = stmt("cash_flow_statements",
                    "operating_cash_flow, free_cash_flow,"
                    " capital_expenditures, net_income")
    ratios = stmt("financial_ratios",
                  "roe, roic, gross_profit_margin, operating_margin,"
                  " net_profit_margin, debt_to_equity, current_ratio")

    # YoY comparator — same quarter last fiscal year, ±21d drift
    prior_yr = db.execute_query(
        "SELECT fiscal_date_ending, total_revenue, net_income"
        " FROM income_statements WHERE symbol=%s"
        " AND data_source='sec_edgar'"
        " AND fiscal_date_ending BETWEEN %s AND %s"
        " ORDER BY fiscal_date_ending DESC LIMIT 1",
        [s, pe - timedelta(days=386), pe - timedelta(days=344)])
    prior = prior_yr[0] if prior_yr else {}

    eps = eps_prior = div = None
    if cik:
        eps = _quarter_facts(db, cik, pe, _EPS_TAGS)
        eps_prior = _quarter_facts(
            db, cik, pe - timedelta(days=365), _EPS_TAGS)
        div = _quarter_facts(db, cik, pe, _DIV_TAGS)

    filings = []
    if cik:
        filings = db.execute_query(
            "SELECT accession_number, form, filing_date,"
            " report_period, is_amendment, document_url"
            " FROM edgar_filings WHERE cik=%s AND ("
            "  (form IN ('10-Q','10-K','10-Q/A','10-K/A')"
            "    AND report_period=%s) OR"
            "  (form='8-K' AND filing_date BETWEEN %s AND %s))"
            " ORDER BY filing_date DESC LIMIT 20",
            [cik, pe, pe - timedelta(days=95),
             pe + timedelta(days=75)]) or []

    commitments = db.execute_query(
        "SELECT metric, period, value, value_text, direction,"
        " delta_dir, delta_pct, quote, source, status, created_at"
        " FROM driver_commitments WHERE symbol=%s"
        " AND (status='open' OR created_at BETWEEN %s AND %s)"
        " ORDER BY created_at DESC LIMIT 15",
        [s, pe - timedelta(days=95), pe + timedelta(days=75)]) or []
    watches = db.execute_query(
        "SELECT metric, threshold, status, check_note, source"
        " FROM thesis_watches WHERE symbol=%s"
        " AND metric LIKE 'driver:%%'"
        " AND status IN ('confirmed','refuted')"
        " ORDER BY checked_at DESC LIMIT 8", [s]) or []

    evidence = sorted({
        str(a) for a in ([h.get("filing_accn")]
                         + [f.get("accession_number")
                            for f in filings]
                         + [d.get("evidence_accn")
                            for d in (h.get("drivers") or [])
                            if isinstance(d, dict)]
                         + [f.get("evidence_accn")
                            for f in (h.get("red_flags") or [])
                            if isinstance(f, dict)]
                         + [x["evidence"] for x in (eps, eps_prior,
                                                    div) if x])
        if a})

    return _jsonable({
        "packet_version": "qb_v1",
        "symbol": s, "period_end": str(pe),
        "coverage": ("full" if h and income else
                     "partial" if (h or income) else "no_dossier"),
        "identity": ent[0] if ent else {"symbol": s, "cik": cik},
        "health": h or None,
        "reported": {
            "income": income[0] if income else None,
            "balance": balance[0] if balance else None,
            "cash_flow": cashflow[0] if cashflow else None,
            "ratios": ratios[0] if ratios else None,
            "eps": eps, "prior_year": prior or None,
            "eps_prior_year": eps_prior,
            "evidence": "sec_edgar resolved statements + "
                        "verbatim XBRL facts",
        },
        "guidance": {"open_commitments": commitments,
                     "scored_watches": watches,
                     "note": "verbatim quotes from filed docs; "
                             "earnings-call remarks are not filed "
                             "and are out of scope"},
        "dividend": div,
        "filings": filings,
        "evidence_ids": evidence,
        "grounding": {"rules": GROUNDING_RULES,
                      "output_schema": OUTPUT_SCHEMA},
        "sources": ["sec_edgar"],
    })


# ------------------------------------------------------------------
# the flag path — packet → llm_completion → postcheck → ledger
# ------------------------------------------------------------------

def _numbers(v, path=""):
    """Walk output JSON → [(path, number)] — the postcheck's claim
    ledger. Strings that carry numbers (e.g. '+5%') yield their
    tokens so a prose claim is checked the same as a field."""
    import re
    out = []
    if isinstance(v, bool):
        return out
    if isinstance(v, (int, float)):
        out.append((path, v))
    elif isinstance(v, str):
        for m in re.finditer(r"[-+]?\$?\d[\d,]*\.?\d*", v):
            try:
                out.append((path,
                            float(m.group(0)
                                      .replace("$", "")
                                      .replace(",", ""))))
            except ValueError:
                pass
    elif isinstance(v, dict):
        for k, x in v.items():
            out += _numbers(x, f"{path}.{k}")
    elif isinstance(v, list):
        for i, x in enumerate(v):
            out += _numbers(x, f"{path}[{i}]")
    return out


def _packet_numbers(packet: dict) -> set:
    return {round(v, 4) for _, v in _numbers(packet)
            if isinstance(v, (int, float)) and not isinstance(v, bool)}


def _checkable(n: float) -> bool:
    """Is this number a financial claim (check it) or an honest
    count/index (skip it)? Whole numbers under 10 are '3 of 5'
    style counts; decimals like 4.20 or magnitudes >= 10 are
    figures that must trace to the packet."""
    return abs(n) >= 10 or n != int(n)


def _unbacked(v, known: set) -> list:
    """Numbers inside v that don't exist in the packet."""
    return [(p, n) for p, n in _numbers(v)
            if _checkable(n) and round(n, 4) not in known]


def _postcheck(brief: dict, packet: dict) -> tuple:
    """Every numeric claim in the output must exist verbatim in the
    packet — the anti-hallucination backcheck the contract requires.

    Two enforcement shapes, both non-fabricating:
      - structured claims (reported[]/guidance[] items) whose
        numbers are unbacked get moved wholesale to dropped_claims
      - unbacked numeric tokens inside prose (headline/summary/
        sentiment strings) are redacted to '—' — excision, never
        a "fix" into something plausible"""
    known = _packet_numbers(packet)
    dropped = []

    for key in ("reported", "guidance"):
        items = brief.get(key)
        if not isinstance(items, list):
            continue
        keep = []
        for item in items:
            bad = _unbacked(item, known)
            if bad:
                dropped.append({"section": key, "claim": item,
                                "unbacked": bad})
            else:
                keep.append(item)
        brief[key] = keep

    def _redact(v):
        """Redact unbacked numeric tokens inside prose strings."""
        if isinstance(v, str):
            import re
            def _sub(m):
                tok = m.group(0)
                try:
                    n = float(tok.replace("$", "")
                                 .replace(",", ""))
                except ValueError:
                    return tok
                if _checkable(n) and round(n, 4) not in known:
                    dropped.append({"section": "prose",
                                    "token": tok,
                                    "context": v[:120]})
                    return "—"
                return tok
            return re.sub(r"[-+]?\$?\d[\d,]*\.?\d*", _sub, v)
        if isinstance(v, dict):
            return {k: _redact(x) for k, x in v.items()}
        if isinstance(v, list):
            return [_redact(x) for x in v]
        return v

    for key in ("headline", "summary", "sentiment", "dividend",
                "gaps"):
        if key in brief:
            brief[key] = _redact(brief[key])
    return brief, dropped


def _flag_on() -> bool:
    import os
    return os.getenv("AI_QUARTER_BRIEF", "").strip().lower() in (
        "1", "true", "yes", "on")


def _prompt(packet: dict) -> list:
    return [
        {"role": "system", "content":
         "You write a quarterly results brief for a stock-health "
         "page, STRICT JSON only. " + GROUNDING_RULES +
         " Output schema: " + json.dumps(OUTPUT_SCHEMA)},
        {"role": "user", "content":
         "Grounded input packet (your entire universe — nothing "
         "outside this exists):\n" + json.dumps(packet)}]


def _call_llm(packet: dict) -> tuple:
    from app.config import settings
    model = getattr(settings, "litellm_model", None) or "gpt-4o-mini"
    resp = llm_completion(
        model=model, temperature=0.1, max_tokens=2200,
        response_format={"type": "json_object"},
        messages=_prompt(packet))
    raw = json.loads(resp.choices[0].message.content)
    return raw, model


def _packet_hash(packet: dict) -> str:
    import hashlib
    return hashlib.sha1(
        json.dumps(packet, sort_keys=True).encode()).hexdigest()[:40]


def _next_version(db, s: str, pe) -> int:
    rows = db.execute_query(
        "SELECT COALESCE(MAX(version), 0) v FROM quarter_briefs"
        " WHERE symbol=%s AND period_end=%s", [s, pe])
    return int(rows[0]["v"]) + 1 if rows else 1


def run(db, symbols: list, period_end: Optional[date] = None,
        force: bool = False) -> dict:
    """The ai-quarter-brief job body. Per symbol: packet → LLM →
    postcheck → versioned row. Flag-gated — AI_QUARTER_BRIEF unset
    is an honest skip, never a silent no-op."""
    if not _flag_on():
        return {"status": "flag_off",
                "detail": "AI_QUARTER_BRIEF env is not set — "
                          "packet builder is live, the LLM leg is "
                          "gated until you enable it"}
    results = {"briefed": [], "skipped": [], "failed": []}
    for raw_sym in symbols:
        s = str(raw_sym).strip().upper()
        if not s:
            continue
        try:
            packet = input_packet(db, s, period_end)
            if packet["coverage"] == "no_dossier":
                results["skipped"].append(
                    {"symbol": s, "reason": packet["coverage"]})
                continue
            ph = _packet_hash(packet)
            if not force:
                dup = db.execute_query(
                    "SELECT id FROM quarter_briefs WHERE symbol=%s"
                    " AND period_end=%s AND packet_hash=%s",
                    [s, packet["period_end"], ph])
                if dup:
                    results["skipped"].append(
                        {"symbol": s, "reason": "unchanged packet"})
                    continue
            brief, model = _call_llm(packet)
            brief, dropped = _postcheck(brief, packet)
            ver = _next_version(db, s, packet["period_end"])
            db.execute_update(
                "INSERT INTO quarter_briefs (symbol, period_end,"
                " version, brief, packet_hash, model, status,"
                " dropped_claims) VALUES"
                " (:s,:pe,:v,:b,:ph,:m,:st,:dc)"
                " ON CONFLICT (symbol, period_end, version)"
                " DO NOTHING",
                {"s": s, "pe": packet["period_end"], "v": ver,
                 "b": json.dumps(brief), "ph": ph,
                 "m": model,
                 "st": "flagged" if dropped else "ok",
                 "dc": json.dumps(dropped) if dropped else None})
            results["briefed"].append(
                {"symbol": s, "period_end": packet["period_end"],
                 "version": ver, "dropped": len(dropped),
                 "model": model})
        except Exception as exc:
            logger.warning("ai-quarter-brief %s failed: %s", s, exc)
            results["failed"].append(
                {"symbol": s, "error": str(exc)[:200]})
    return results


from app.llm.client import llm_completion  # noqa: E402
