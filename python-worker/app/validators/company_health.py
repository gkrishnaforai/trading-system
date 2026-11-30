"""company-health validator — persisted-row invariants + journal
chain + staleness, via health_verify._verify_symbol.

params.scope.symbols — subset to check (default: every symbol with a
health row). params.repair — opt-in bounded rescore for violating
symbols (default off: a validation run is read-only)."""
from __future__ import annotations

from typing import Any

from app.signals import health_verify
from app.validators.registry import Finding, register

# violations that are contract breaks vs soft staleness signals
_WARN_RULES = {"version_stale", "stale_period", "no_source"}


def _sev(rule: str) -> str:
    return "warn" if rule in _WARN_RULES else "fail"


@register("company-health", "Company Health score integrity")
def validate(db, params: dict) -> dict[str, Any]:
    scope_syms = (params.get("scope") or {}).get("symbols")
    if scope_syms:
        symbols = [s.upper() for s in scope_syms]
    else:
        symbols = [r["symbol"] for r in db.execute_query(
            "SELECT DISTINCT symbol FROM company_health_quarterly"
            " WHERE NOT superseded")]
    repair = bool(params.get("repair"))

    findings: list[Finding] = []
    actions: list[dict] = []
    entities: set[str] = set()
    failed = warned = skipped = 0

    for sym in symbols:
        res = health_verify._verify_symbol(db, sym)
        entities.add(sym)
        if res.get("no_source"):
            skipped += 1
        for pe, rules in (res.get("violations") or {}).items():
            for rule in rules:
                sev = _sev(rule)
                if sev == "fail":
                    failed += 1
                else:
                    warned += 1
                findings.append(Finding(
                    rule=rule, severity=sev, entity_type="symbol",
                    entity_id=sym,
                    detail={"period_end": pe},
                    suggested_action="rescore via company-health"
                                     " with repair=true"))
        if res.get("stale_period"):
            warned += 1
            findings.append(Finding(
                rule="stale_period", severity="warn",
                entity_type="symbol", entity_id=sym,
                expected="latest statement period scored",
                actual=res["stale_period"],
                suggested_action="rescore — a newer filing landed"))

    if repair:
        from app.signals import company_health
        bad = {f.entity_id for f in findings if f.severity == "fail"}
        for sym in sorted(bad):
            try:
                company_health.score_symbol(db, sym)
                actions.append({"action": "rescore", "symbol": sym})
            except Exception as exc:
                findings.append(Finding(
                    rule="rescore_error", severity="error",
                    entity_type="symbol", entity_id=sym,
                    detail={"error": str(exc)[:200]}))

    run_n = len(entities)
    return {"checks_run": run_n, "checks_failed": failed,
            "checks_warned": warned, "checks_skipped": skipped,
            "entities": sorted(entities),
            "closed_domain": not scope_syms,
            "findings": findings,
            "actions": actions,
            "summary": {"symbols": run_n}}
