"""filing_extractions — the brain's canonical extraction contract.

One row per grounded extraction: every claim the brain knows, with
full provenance (accession + section + verbatim span + source hash).
Extractor modules (filing_narrative today; 8-K, proxy, and insider
extractors next) write through record() — never INSERT into the table
directly — so the contract stays uniform regardless of which pipeline
produced the claim.

Point-in-time rule: first_observed_at is server-write time. Backtests
and "was this knowable then" checks must filter on it, not on
filing_date — a backfilled filing is not retroactive knowledge.

normalized_claim is the cross-filing diff key: a stable snake_case
subject slug (customer_concentration, supply_constraints...). Claims
without one still land — provenance — they just don't participate in
filing_diff's set algebra.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Optional

_TOPIC = re.compile(r"^[a-z][a-z0-9_]{1,59}$")


def source_hash(text: str) -> str:
    """sha256 of the source text a claim was extracted from — proves
    the span came from this exact input and detects source drift on
    re-extraction."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def topic_slug(raw: Any) -> Optional[str]:
    """Normalize an extractor-supplied topic into the diff-key form.
    Non-conforming topics return None — the claim still lands, it just
    doesn't diff."""
    t = re.sub(r"[^a-z0-9_]+", "_", str(raw or "").strip().lower())
    t = t.strip("_")
    return t if _TOPIC.match(t) else None


def record(db, *, cik: str, symbol: Optional[str], accession: str,
           filing_type: Optional[str], filing_date=None,
           report_period=None, section: Optional[str],
           source_span: Optional[str], claim_type: str,
           raw_claim: str, normalized_claim: Optional[str] = None,
           reported_or_derived: str = "reported",
           confidence=None, metric: Optional[str] = None,
           value=None, prior_value=None, period: Optional[str] = None,
           direction: Optional[str] = None,
           extraction_version: str, src_hash: Optional[str] = None,
           effective_period=None, claim_id: Optional[str] = None) -> bool:
    """Write one extraction row. True when a row landed (False = the
    dedupe key already existed — same claim/type/section/accession).
    Idempotent: re-running an extractor confirms, never duplicates."""
    return bool(db.execute_update(
        "INSERT INTO filing_extractions (cik, symbol, accession_number,"
        " filing_type, filing_date, report_period, section, source_span,"
        " claim_type, raw_claim, normalized_claim, reported_or_derived,"
        " confidence, metric, value, prior_value, period, direction,"
        " extraction_version, source_hash, effective_period, claim_id)"
        " VALUES (:cik,:s,:a,:ft,:fd,:rp,:sec,:ss,:ct,:rc,:nc,:rod,"
        " :conf,:m,:v,:pv,:p,:d,:ev,:sh,:ep,:cid)"
        " ON CONFLICT (accession_number, section, claim_type,"
        "              md5(raw_claim)) DO NOTHING",
        {"cik": str(cik), "s": symbol, "a": accession, "ft": filing_type,
         "fd": _d(filing_date), "rp": _d(report_period), "sec": section,
         "ss": (source_span or "")[:2000], "ct": claim_type,
         "rc": str(raw_claim)[:1500], "nc": normalized_claim,
         "rod": reported_or_derived, "conf": _n(confidence),
         "m": metric, "v": _n(value), "pv": _n(prior_value),
         "p": period, "d": direction, "ev": extraction_version,
         "sh": src_hash, "ep": _d(effective_period), "cid": claim_id}))


def _d(v):
    s = str(v or "")[:10]
    return s if s else None


def _n(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None
