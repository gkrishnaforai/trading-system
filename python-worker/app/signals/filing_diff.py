"""filing_diff — the brain's "what changed" detector.

Deterministic set-algebra over filing_extractions between a freshly
extracted filing and its predecessor — same cik, same filing_type,
earlier filing_date, with topic-bearing extractions:

  topic present now, absent before      → new_claim
  topic before, absent now              → dropped_claim
  topic in both, direction flipped      → direction_flip
  (pos↔neg)

No LLM anywhere in this module — extraction grounds claims, this
detects the deltas. Events land in thesis_events (deduped on
accession+section+topic+type); filing_narratives.diffed_at is the
resume cursor.

Baseline rule: a (cik, form)'s first topic-bearing extraction is the
baseline — marked diffed, emits nothing. Without a prior there is no
change to report; emitting every baseline claim as "new" would flood
the ledger with non-events. v1-backfilled rows (NULL normalized_claim)
never qualify as prior.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)

_FLIP = {"positive", "negative"}
_EVENT = {"new_claim", "dropped_claim", "direction_flip"}


def _meta(db, accn: str) -> Optional[dict]:
    rows = db.execute_query(
        "SELECT cik, symbol, form, filing_date, status"
        " FROM filing_narratives WHERE accession_number=:a",
        {"a": accn})
    return rows[0] if rows else None


def _extractions(db, accn: str) -> list[dict]:
    """Topic-bearing extractions for one filing — the diff set."""
    return db.execute_query(
        "SELECT id, section, normalized_claim, direction, claim_type,"
        " raw_claim FROM filing_extractions"
        " WHERE accession_number=:a AND normalized_claim IS NOT NULL",
        {"a": accn}) or []


def _prior(db, cik: str, form: Optional[str],
           filing_date, accn: str) -> Optional[str]:
    """Latest earlier accession, same issuer + form, that carries
    topic-bearing extractions. Same-form only — a 10-K's risk section
    is not comparable to a 10-Q's."""
    rows = db.execute_query(
        "SELECT accession_number FROM filing_extractions"
        " WHERE cik=:c AND filing_type=:f AND accession_number<>:a"
        "   AND normalized_claim IS NOT NULL AND filing_date < :fd"
        " GROUP BY accession_number"
        " ORDER BY max(filing_date) DESC LIMIT 1",
        {"c": cik, "f": form, "fd": str(filing_date or ""), "a": accn})
    return rows[0]["accession_number"] if rows else None


def _compute_events(cur: list[dict], prev: list[dict]) -> list[dict]:
    """Pure diff — the testable core. Key = (section, topic): the same
    subject in the same slot. Direction flips only count pos↔neg —
    mixed is a hedge, not a reversal."""
    cur_by = {(r["section"], r["normalized_claim"]): r for r in cur}
    prev_by = {(r["section"], r["normalized_claim"]): r for r in prev}
    events: list[dict] = []
    for key in sorted(set(cur_by) | set(prev_by)):
        section, topic = key
        c, p = cur_by.get(key), prev_by.get(key)
        if c is not None and p is None:
            events.append({"event_type": "new_claim", "section": section,
                           "topic": topic, "direction": c["direction"],
                           "prior_direction": None,
                           "new_id": c["id"], "prior_id": None,
                           "summary": f"new {c['claim_type']} disclosed "
                                      f"in {section}: {topic}"})
        elif p is not None and c is None:
            events.append({"event_type": "dropped_claim",
                           "section": section, "topic": topic,
                           "direction": None,
                           "prior_direction": p["direction"],
                           "new_id": None, "prior_id": p["id"],
                           "summary": f"{topic} no longer disclosed in "
                                      f"{section} (was "
                                      f"{p['direction']})"})
        elif (c["direction"] != p["direction"]
              and {c["direction"], p["direction"]} <= _FLIP):
            events.append({"event_type": "direction_flip",
                           "section": section, "topic": topic,
                           "direction": c["direction"],
                           "prior_direction": p["direction"],
                           "new_id": c["id"], "prior_id": p["id"],
                           "summary": f"{topic} in {section} flipped "
                                      f"{p['direction']} → "
                                      f"{c['direction']}"})
    return events


def _mark_diffed(db, accn: str) -> None:
    db.execute_update(
        "UPDATE filing_narratives SET diffed_at=now()"
        " WHERE accession_number=:a", {"a": accn})


def diff_accession(db, accn: str) -> dict[str, Any]:
    """One filing → thesis_events for its deltas vs the predecessor.
    Idempotent: thesis_events' unique key + the diffed_at cursor."""
    meta = _meta(db, accn)
    if not meta:
        return {"accession": accn, "status": "no_journal"}
    cur = _extractions(db, accn)
    if not cur:
        _mark_diffed(db, accn)
        return {"accession": accn, "status": "no_extractions"}
    prior_accn = _prior(db, meta["cik"], meta.get("form"),
                        meta.get("filing_date"), accn)
    if not prior_accn:
        _mark_diffed(db, accn)
        return {"accession": accn, "status": "baseline"}
    prev = _extractions(db, prior_accn)
    events = _compute_events(cur, prev)
    for e in events:
        db.execute_update(
            "INSERT INTO thesis_events (cik, symbol, accession_number,"
            " prior_accession_number, filing_type, section, event_type,"
            " normalized_claim, direction, prior_direction, summary,"
            " new_extraction_id, prior_extraction_id)"
            " VALUES (:c,:s,:a,:pa,:ft,:sec,:et,:nc,:d,:pd,:sum,:ni,:pi)"
            " ON CONFLICT (accession_number, section, normalized_claim,"
            "              event_type) DO NOTHING",
            {"c": meta["cik"], "s": meta.get("symbol"), "a": accn,
             "pa": prior_accn, "ft": meta.get("form"),
             "sec": e["section"], "et": e["event_type"],
             "nc": e["topic"], "d": e["direction"],
             "pd": e["prior_direction"], "sum": e["summary"],
             "ni": e["new_id"], "pi": e["prior_id"]})
    _mark_diffed(db, accn)
    return {"accession": accn, "status": "diffed",
            "prior": prior_accn, "events": len(events)}


def run(symbols: Optional[list[str]] = None,
        limit: int = 200) -> dict[str, Any]:
    """Diff every extracted-but-un-diffed filing (journal rows whose
    diffed_at is unset). Chunked by limit — resumable next tick."""
    from app.database import db
    sql = ("SELECT accession_number FROM filing_narratives"
           " WHERE diffed_at IS NULL")
    params: dict = {"lim": limit}
    if symbols:
        sql += " AND symbol = ANY(:syms)"
        params["syms"] = [s.upper() for s in symbols]
    sql += " ORDER BY filing_date LIMIT :lim"
    accns = [r["accession_number"] for r in
             db.execute_query(sql, params) or []]
    out: dict[str, Any] = {"filings": len(accns), "events": 0,
                           "baseline": 0, "errors": []}
    for accn in accns:
        try:
            r = diff_accession(db, accn)
            out["events"] += r.get("events") or 0
            out["baseline"] += r["status"] == "baseline"
        except Exception as exc:
            logger.warning("filing diff %s failed: %s", accn, exc)
            out["errors"].append(f"{accn}: {exc}")
    return out
