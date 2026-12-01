"""Validation registry — the control-plane seam for data validation.

Every validation in the system flows through run(): it opens an
immutable validation_runs row, executes the registered validator,
persists validation_findings, then resolves stale fingerprints —
but ONLY for entities this run actually evaluated (a COHR-scoped
run resolves nothing about NVDA). Resolution is append-only via
finding_resolutions; findings rows themselves are never mutated —
the audit trail is the history.

Validator contract — fn(db, params) -> {
    "checks_run":     int,
    "checks_passed":  int,   # optional, defaults run - failed - warned
    "checks_failed":  int,
    "checks_warned":  int,
    "checks_skipped": int,
    "entities":       [str], # entity_ids evaluated — resolution scope
    "findings":       [Finding | dict],
    "actions":        [dict],# repairs performed (repair opt-in only)
    "summary":        dict,  # small — shown on the run card
}

Status stays separate from outcome: a run completes or errors as
execution; pass/fail/pass_with_warnings/insufficient_data describes
what it FOUND.

New validator = one function + one VALIDATORS line. Never write to
validation_* tables outside this module.
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

SEVERITIES = ("fail", "warn", "error")


@dataclass
class Finding:
    """One named violation — severity distinguishes a data break
    (fail) from a soft concern (warn) from the check itself erroring
    (error). entity_type/entity_id give the resolution its coverage
    scope."""
    rule: str
    severity: str
    entity_type: str = "symbol"
    entity_id: str = ""
    expected: Any = None
    actual: Any = None
    detail: Any = None
    evidence_refs: list = field(default_factory=list)
    suggested_action: Optional[str] = None

    def fingerprint(self, validator: str) -> str:
        key = f"{validator}|{self.rule}|{self.entity_type}|" \
              f"{self.entity_id}"
        return hashlib.sha1(key.encode()).hexdigest()[:40]


ValidatorFn = Callable[[Any, dict], dict]

# name -> (label, fn). Registration order = validate-all order.
VALIDATORS: dict[str, tuple[str, ValidatorFn]] = {}

_VALIDATOR_VERSION = "v1"


def register(name: str, label: str):
    def _deco(fn: ValidatorFn) -> ValidatorFn:
        VALIDATORS[name] = (label, fn)
        return fn
    return _deco


def _j(payload: Any) -> str:
    def _d(o):
        if isinstance(o, Decimal):
            return float(o)
        if isinstance(o, (datetime,)):
            return o.isoformat()
        raise TypeError(type(o))
    return json.dumps(payload, default=_d)


def _finding_dict(f: Any) -> dict:
    if isinstance(f, Finding):
        return {"rule": f.rule, "severity": f.severity,
                "entity_type": f.entity_type, "entity_id": f.entity_id,
                "expected": f.expected, "actual": f.actual,
                "detail": f.detail, "evidence_refs": f.evidence_refs,
                "suggested_action": f.suggested_action}
    return dict(f)


def _scope_of(params: dict) -> tuple[str, Any, Optional[str]]:
    """scope_type + scope payload + hash — the hash identifies the
    exact scope so partial runs can't masquerade as full sweeps."""
    scope = (params or {}).get("scope")
    if not scope or scope == "all":
        return "all", None, None
    payload = scope if isinstance(scope, dict) else {"value": scope}
    if "symbols" in payload:
        st = "symbols"
        raw = payload["symbols"]
        # the console sends a comma-joined string ("AAPL,MSFT");
        # without this split, iteration yields characters
        if isinstance(raw, str):
            raw = [s for s in raw.replace(" ", "").split(",") if s]
        syms = sorted(str(s).upper() for s in raw)
        return st, {"symbols": syms}, hashlib.sha1(
            ",".join(syms).encode()).hexdigest()[:12]
    st = "custom"
    return st, payload, hashlib.sha1(
        _j(payload).encode()).hexdigest()[:12]


def _resolve_stale(db, validator: str, run_id: str,
                   entities: set, fresh_fps: set,
                   closed_domain: bool = False) -> int:
    """Close open fingerprints this run evaluated-but-didn't-report.
    Append-only via finding_resolutions — the finding row itself is
    the immutable record of what was once wrong.

    closed_domain (all-scope runs only): the validator evaluated its
    ENTIRE domain, so any open finding not re-reported is resolved —
    this is what cleans up retired entities (deleted tests, fixture
    issuers removed, filings dropped) that can never be re-evaluated."""
    if closed_domain:
        open_rows = db.execute_query(
            "SELECT DISTINCT fingerprint FROM validation_findings f"
            " WHERE validator=:v"
            "   AND NOT EXISTS (SELECT 1 FROM finding_resolutions r"
            "                  WHERE r.fingerprint = f.fingerprint)",
            {"v": validator})
    elif entities:
        open_rows = db.execute_query(
            "SELECT DISTINCT fingerprint FROM validation_findings f"
            " WHERE validator=:v AND entity_id = ANY(:ents)"
            "   AND NOT EXISTS (SELECT 1 FROM finding_resolutions r"
            "                  WHERE r.fingerprint = f.fingerprint)",
            {"v": validator, "ents": list(entities)})
    else:
        return 0
    stale = [r["fingerprint"] for r in open_rows
             if r["fingerprint"] not in fresh_fps]
    for fp in stale:
        db.execute_update(
            "INSERT INTO finding_resolutions (fingerprint,"
            " resolved_by_run_id) VALUES (:fp,:rid)"
            " ON CONFLICT DO NOTHING",
            {"fp": fp, "rid": run_id})
    return len(stale)


def run(validator: str, params: Optional[dict] = None) -> dict:
    """Execute one validator end-to-end and ledger the result.

    params.scope     — 'all' | {'symbols': [...]} | custom dict
    params.repair    — opt-in mutations; off by default so a console
                       kick is a read-only operation
    params._triggered_by / params._job_run_id — injected by the
                       dispatch seam, not the caller"""
    from app.database import db
    if validator not in VALIDATORS:
        raise KeyError(f"unknown validator '{validator}' —"
                       f" one of {sorted(VALIDATORS)}")
    params = dict(params or {})
    label, fn = VALIDATORS[validator]
    run_id = uuid.uuid4().hex[:16]
    scope_type, scope, scope_hash = _scope_of(params)
    if scope is not None:
        params["scope"] = scope  # validators see the normalized form
    triggered_by = params.pop("_triggered_by", "manual")
    job_run_id = params.pop("_job_run_id", None)
    snapshot = datetime.now(timezone.utc)

    db.execute_update(
        "INSERT INTO validation_runs (run_id, job_run_id, validator,"
        " validator_version, scope_type, scope, scope_hash,"
        " triggered_by, status, data_snapshot_at)"
        " VALUES (:rid,:jrid,:v,:vv,:st,:sc,:sh,:tb,'running',:snap)",
        {"rid": run_id, "jrid": job_run_id, "v": validator,
         "vv": _VALIDATOR_VERSION, "st": scope_type,
         "sc": _j(scope) if scope else None, "sh": scope_hash,
         "tb": triggered_by, "snap": snapshot})
    try:
        report = fn(db, params) or {}
        findings = [_finding_dict(f) for f in report.get("findings") or []]
        entities = set(report.get("entities") or [])
        fresh_fps: set = set()
        for f in findings:
            f.setdefault("entity_type", "symbol")
            f.setdefault("entity_id", "")
            fp = hashlib.sha1(
                f"{validator}|{f['rule']}|{f['entity_type']}|"
                f"{f['entity_id']}".encode()).hexdigest()[:40]
            fresh_fps.add(fp)
            db.execute_update(
                "INSERT INTO validation_findings (run_id, validator,"
                " rule, severity, entity_type, entity_id, fingerprint,"
                " expected, actual, detail, evidence_refs,"
                " suggested_action) VALUES (:rid,:v,:r,:se,:et,:ei,"
                " :fp,:ex,:ac,:de,:ev,:sa)",
                {"rid": run_id, "v": validator, "r": f["rule"],
                 "se": f["severity"], "et": f["entity_type"],
                 "ei": f["entity_id"], "fp": fp,
                 "ex": _j(f.get("expected")) if f.get("expected")
                      is not None else None,
                 "ac": _j(f.get("actual")) if f.get("actual")
                      is not None else None,
                 "de": _j(f.get("detail")) if f.get("detail")
                      is not None else None,
                 "ev": _j(f.get("evidence_refs")
                          or f.get("evidence") or []),
                 "sa": f.get("suggested_action")})
        closed = bool(report.get("closed_domain")) \
            and scope_type == "all"
        resolved = _resolve_stale(db, validator, run_id, entities,
                                  fresh_fps, closed_domain=closed)
        run_n = int(report.get("checks_run") or 0)
        failed = int(report.get("checks_failed") or 0)
        warned = int(report.get("checks_warned") or 0)
        skipped = int(report.get("checks_skipped") or 0)
        passed = int(report.get("checks_passed")
                     if report.get("checks_passed") is not None
                     else max(run_n - failed - warned - skipped, 0))
        sevs = {f["severity"] for f in findings}
        outcome = ("insufficient_data" if run_n == 0
                   else "fail" if sevs & {"fail", "error"}
                   else "pass_with_warnings" if sevs
                   else "pass")
        db.execute_update(
            "UPDATE validation_runs SET status='completed',"
            " outcome=:o, checks_run=:cr, checks_passed=:cp,"
            " checks_failed=:cf, checks_warned=:cw, checks_skipped=:cs,"
            " findings_n=:fn, summary=CAST(:su AS jsonb),"
            " actions=CAST(:act AS jsonb), completed_at=now()"
            " WHERE run_id=:rid",
            {"o": outcome, "cr": run_n, "cp": passed, "cf": failed,
             "cw": warned, "cs": skipped, "fn": len(findings),
             "su": _j({**(report.get("summary") or {}),
                       "resolved": resolved}),
             "act": _j(report.get("actions") or []),
             "rid": run_id})
        return {"run_id": run_id, "validator": validator,
                "outcome": outcome, "checks_run": run_n,
                "findings": len(findings), "resolved": resolved}
    except Exception as exc:
        logger.error("validator %s crashed: %s", validator, exc,
                     exc_info=True)
        db.execute_update(
            "UPDATE validation_runs SET status='failed', error=:e,"
            " completed_at=now() WHERE run_id=:rid",
            {"e": str(exc)[:500], "rid": run_id})
        raise


def run_all(params: Optional[dict] = None) -> dict:
    """The nightly sweep + admin 'Run all' — every validator in
    registration order. One failure doesn't abort the sweep; the
    failed run row records it."""
    params = dict(params or {})
    params["_triggered_by"] = params.get("_triggered_by",
                                         "validate-all")
    out: dict[str, Any] = {"validators": {}, "errors": []}
    for name in VALIDATORS:
        try:
            out["validators"][name] = run(name, dict(params))
        except Exception as exc:
            out["errors"].append(f"{name}: {exc}")
    out["findings"] = sum(v.get("findings", 0)
                          for v in out["validators"].values())
    return out


def open_findings(db, validator: Optional[str] = None,
                  limit: int = 500) -> list[dict]:
    """Derived open-issues view — findings with no resolution. Kept
    as a query, not a table, so nothing can drift out of sync.
    DISTINCT ON fingerprint: one row per issue (the newest) — the
    same violation re-reported across runs is one open issue, not N."""
    params: dict[str, Any] = {"n": limit}
    # DISTINCT ON needs fingerprint-first ORDER BY, so wrap to re-sort
    # by recency — one row per issue (the newest), not one per run.
    sql = ("SELECT * FROM (SELECT DISTINCT ON (f.fingerprint) f.*"
           " FROM validation_findings f"
           " WHERE NOT EXISTS (SELECT 1 FROM finding_resolutions r"
           "                  WHERE r.fingerprint = f.fingerprint)")
    if validator:
        sql += " AND f.validator = :v"
    sql += (" ORDER BY f.fingerprint, f.created_at DESC) d"
            " ORDER BY d.created_at DESC LIMIT :n")
    return db.execute_query(sql, params)


# importing the validator modules registers them — keep last
from app.validators import company_health  # noqa: E402,F401
from app.validators import sec_ingestion   # noqa: E402,F401
from app.validators import sec_facts       # noqa: E402,F401
from app.validators import financial_statements  # noqa: E402,F401
from app.validators import quarterly_resolver    # noqa: E402,F401
from app.validators import data_lineage          # noqa: E402,F401
from app.validators import golden                # noqa: E402,F401
from app.validators import test_suite            # noqa: E402,F401
from app.validators import service_catalog       # noqa: E402,F401
