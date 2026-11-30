"""golden-company-health validator — expected-value regression.

Type-1 checks prove a row is internally consistent; they can't catch
a pipeline that's consistently wrong. This validator compares live
engine output to hand-verified expectations per issuer — the fixture
set spans issuer types (megacap tech, mid-cap, bank statement mix,
industrials, a foreign annual-filer) so every data path is exercised.

Fixtures live in tests/golden/company_health.json — expectations are
BANDS not exact scores, because a restatement legitimately moves a
score; a band break means the pipeline diverged from verified
reality, not that the market moved."""
from __future__ import annotations

import json
import os
from typing import Any

from app.validators.registry import Finding, register

_FIXTURE = os.path.join(
    os.path.dirname(__file__), "..", "..",
    "tests", "golden", "company_health.json")


@register("golden-company-health",
          "Expected-value regression (golden issuers)")
def validate(db, params: dict) -> dict[str, Any]:
    try:
        with open(os.path.normpath(_FIXTURE)) as f:
            fixture = json.load(f)
    except OSError as exc:
        return {"checks_run": 0, "checks_failed": 0,
                "checks_warned": 0, "checks_skipped": 0,
                "entities": [], "findings": [Finding(
                    rule="fixture_missing", severity="error",
                    entity_type="table",
                    entity_id="golden",
                    detail={"error": str(exc)})],
                "summary": {"error": "fixture unreadable"}}

    findings: list[Finding] = []
    entities: set[str] = set()
    checked = failed = warned = skipped = 0

    syms = (params.get("scope") or {}).get("symbols")
    if syms:
        syms = {s.upper() for s in syms}

    for issuer in fixture.get("issuers", []):
        sym = issuer["symbol"]
        if syms is not None and sym.upper() not in syms:
            continue
        exp = issuer.get("expect", {})
        entities.add(sym)
        rows = db.execute_query(
            "SELECT verdict, score, coverage_pct, confidence,"
            " category_scores, trend FROM company_health_quarterly"
            " WHERE symbol=:s AND NOT superseded"
            " ORDER BY period_end DESC LIMIT 1", {"s": sym})
        if not rows:
            skipped += 1
            findings.append(Finding(
                rule="golden_no_row", severity="warn",
                entity_type="symbol", entity_id=sym,
                expected="a scored health row exists",
                suggested_action="run company-health for this"
                                 " symbol"))
            continue
        checked += 1
        r = rows[0]
        cs = r.get("category_scores")
        if isinstance(cs, str):
            cs = json.loads(cs)

        want_v = exp.get("verdict")
        if want_v and r["verdict"] != want_v:
            failed += 1
            findings.append(Finding(
                rule="golden_verdict", severity="fail",
                entity_type="symbol", entity_id=sym,
                expected=want_v, actual=r["verdict"]))
            continue   # downstream checks only make sense when scored

        cov = r.get("coverage_pct")
        if exp.get("coverage_min") is not None and cov is not None \
                and float(cov) < exp["coverage_min"]:
            warned += 1
            findings.append(Finding(
                rule="golden_coverage_below_band", severity="warn",
                entity_type="symbol", entity_id=sym,
                expected=f">= {exp['coverage_min']}",
                actual=float(cov)))

        score = r.get("score")
        lo, hi = (exp.get("score_range") or [None, None])
        if score is not None and lo is not None \
                and not lo <= float(score) <= hi:
            failed += 1
            findings.append(Finding(
                rule="golden_score_out_of_band", severity="fail",
                entity_type="symbol", entity_id=sym,
                expected=[lo, hi], actual=float(score),
                suggested_action="compare leg values vs fixture"
                                 " notes — likely a resolver or"
                                 " source-data change"))

        for cat in exp.get("cats", []):
            if (cs.get(cat) or {}).get("score") is None:
                warned += 1
                findings.append(Finding(
                    rule="golden_category_missing", severity="warn",
                    entity_type="symbol", entity_id=sym,
                    expected=f"{cat} scored",
                    detail={"available_cats":
                            [c for c, v in cs.items()
                             if v.get("score") is not None]}))

    return {"checks_run": checked, "checks_failed": failed,
            "checks_warned": warned, "checks_skipped": skipped,
            "entities": sorted(entities),
            "closed_domain": syms is None,  # full fixture evaluated
            "findings": findings,
            "summary": {"issuers": checked,
                        "fixture": os.path.basename(_FIXTURE)}}
