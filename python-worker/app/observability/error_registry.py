"""error_registry — the mistake ledger (harness layer).

Philosophy: every time a job/agent/function makes a mistake, the
mistake becomes a tracked error CLASS — and when it is marked
remediated with a structural fix (commit/test/rule), a recurrence
auto-reopens it as a REGRESSION. Structural debt becomes a queryable
queue instead of tribal knowledge; a "fixed" bug that recurs is
provably not fixed.

Hooked at the job_runs ledger seam (_mark) — every scheduled-job
failure flows through regardless of which worker lane executed it.

Normalization strips volatile tokens (numbers, quoted ids, dates,
hex) so 'KeyError: 42' and 'KeyError: 1337' collapse to one class —
the class is the mistake, not the parameter that tripped it.
"""
from __future__ import annotations

import hashlib
import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)

_VOLATILE = [
    re.compile(r"\b\d{4}-\d{2}-\d{2}[T ][0-9:.]+Z?\b"),   # timestamps
    re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-"
               r"[0-9a-f]{4}-[0-9a-f]{12}\b"),            # uuids
    re.compile(r"\b[0-9a-f]{16,}\b"),                     # hex blobs
    re.compile(r"'[^']*'|\"[^\"]*\""),                    # quoted values
    re.compile(r"\b\d+(\.\d+)?\b"),                       # numbers
]
_CLASS_RE = re.compile(
    r"([A-Za-z_]+(?:Error|Exception|Timeout|Refused|"
    r"Denied|Violation|Mismatch))")
_TRUNC = 160


def _normalize(err: str) -> str:
    """Collapse a raw error string to a stable class template."""
    t = (err or "")[:2000]
    for rx in _VOLATILE:
        t = rx.sub("<v>", t)
    return re.sub(r"\s+", " ", t).strip()[:_TRUNC]


def _klass(err: str) -> str:
    m = _CLASS_RE.search(err or "")
    return m.group(1) if m else "Error"


def signature(job: str, err: str) -> str:
    raw = f"{job}|{_klass(err)}|{_normalize(err)}"
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def record(job: str, err: str) -> Optional[str]:
    """Upsert one occurrence. A remediated signature that recurs
    flips back to open and counts a regression — the structural fix
    failed; never call this on a successful run. Returns the
    signature (None on ledger failure — a failed registry write must
    never mask the real error)."""
    if not err:
        return None
    sig = signature(job, err)
    try:
        from app.database import db
        db.execute_update(
            "INSERT INTO error_signatures"
            " (signature, job, error_class, sample)"
            " VALUES (:s,:j,:c,:e)"
            " ON CONFLICT (signature) DO UPDATE SET"
            "   last_seen = now(),"
            "   occurrences = error_signatures.occurrences + 1,"
            "   regressed = error_signatures.regressed"
            "     + CASE WHEN error_signatures.status='remediated'"
            "            THEN 1 ELSE 0 END,"
            "   status = CASE WHEN error_signatures.status='remediated'"
            "                 THEN 'open'"
            "            ELSE error_signatures.status END",
            {"s": sig, "j": job, "c": _klass(err),
             "e": err[:500]})
    except Exception as exc:                           # noqa: BLE001
        logger.warning("error_registry write failed %s: %s", sig, exc)
    return sig


def classes(status: Optional[str] = None, limit: int = 100,
            hours: int = 0) -> list[dict]:
    """The mistake queue — open classes ranked by regression first,
    then recurrence, then recency. status=None returns everything."""
    from app.database import db
    sql = ("SELECT signature, job, error_class, sample,"
           " first_seen::text AS first_seen,"
           " last_seen::text AS last_seen,"
           " occurrences, status, remediation, regressed"
           " FROM error_signatures")
    p: dict = {}
    conds = []
    if status:
        conds.append("status = :st")
        p["st"] = status
    if hours > 0:
        conds.append("last_seen >= now() - CAST(:h || ' hours'"
                     " AS interval)")
        p["h"] = hours
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    sql += (" ORDER BY (status='open' AND regressed>0) DESC,"
            " (status='open') DESC, occurrences DESC,"
            " last_seen DESC LIMIT :n")
    p["n"] = min(limit, 500)
    return [dict(r) for r in db.execute_query(sql, p) or []]


def set_status(sig: str, status: str,
               remediation: Optional[str] = None) -> bool:
    """Mark a class remediated/ignored/open. 'remediated' without a
    remediation reference is refused — the link IS the structural
    fix contract (commit sha, test name, or rule section)."""
    if status not in ("open", "remediated", "ignored"):
        return False
    if status == "remediated" and not (remediation or "").strip():
        return False
    from app.database import db
    n = db.execute_update(
        "UPDATE error_signatures SET status=:st,"
        " remediation=:r WHERE signature=:s",
        {"st": status, "r": (remediation or "")[:500] or None,
         "s": sig})
    return bool(n)
