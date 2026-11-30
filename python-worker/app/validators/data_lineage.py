"""data-lineage validator — the traceability invariant.

Score → legs → canonical metrics → resolved facts → filing accession.
Any break in that chain means a number on the page can't be walked
back to its SEC source — the product's core claim."""
from __future__ import annotations

from typing import Any

from app.validators.registry import Finding, register

_LINEAGE_COV_MIN = 0.95   # statement rows should carry lineage edges


@register("data-lineage", "Score→fact→filing traceability")
def validate(db, params: dict) -> dict[str, Any]:
    findings: list[Finding] = []
    entities = {"data_lineage", "company_health_quarterly",
                "income_statements"}
    checked = failed = warned = 0

    syms = (params.get("scope") or {}).get("symbols")
    sym_where = " AND symbol = ANY(:syms)" if syms else ""
    s_where = " AND s.symbol = ANY(:syms)" if syms else ""
    q: dict[str, Any] = {"syms": [x.upper() for x in syms]} if syms else {}

    # -- health rows must link a real filing -------------------------
    rows = db.execute_query(
        "SELECT h.symbol, h.period_end, h.filing_accn, h.cik"
        " FROM company_health_quarterly h"
        " WHERE NOT h.superseded AND h.verdict='scored'" + sym_where, q)
    checked += len(rows)
    for r in rows:
        accn = r.get("filing_accn")
        if accn is None:
            # only a violation if filings exist for this issuer
            has = db.execute_query(
                "SELECT 1 AS x FROM edgar_filings WHERE cik=:c"
                " LIMIT 1", {"c": r["cik"]})
            if has:
                failed += 1
                findings.append(Finding(
                    rule="scored_no_filing_link", severity="fail",
                    entity_type="symbol", entity_id=r["symbol"],
                    detail={"period": str(r["period_end"])},
                    suggested_action="rescore — filing accession"
                                     " never resolved"))
        else:
            exists = db.execute_query(
                "SELECT 1 AS x FROM edgar_filings"
                " WHERE accession_number=:a", {"a": accn})
            if not exists:
                failed += 1
                findings.append(Finding(
                    rule="filing_link_phantom", severity="fail",
                    entity_type="symbol", entity_id=r["symbol"],
                    actual=accn,
                    detail={"period": str(r["period_end"])}))

    # -- statement rows must carry lineage edges ---------------------
    cov = db.execute_query(
        "SELECT count(*) AS total,"
        " count(*) FILTER (WHERE l.oid IS NOT NULL) AS linked"
        " FROM (SELECT ('stmt:'||s.symbol||':'||"
        "       s.fiscal_date_ending) AS expected_id"
        "       FROM income_statements s"
        "       WHERE s.data_source='sec_edgar'" + s_where + ") e"
        " LEFT JOIN (SELECT DISTINCT output_id AS oid"
        "            FROM data_lineage"
        "            WHERE output_type='statement_row') l"
        " ON l.oid = e.expected_id", q)
    checked += 1
    if cov and cov[0]["total"]:
        total, linked = cov[0]["total"], cov[0]["linked"]
        ratio = linked / total
        if ratio < _LINEAGE_COV_MIN:
            warned += 1
            findings.append(Finding(
                rule="statement_lineage_coverage", severity="warn",
                entity_type="table", entity_id="income_statements",
                expected=f">={_LINEAGE_COV_MIN:.0%} lineage edges",
                actual={"linked": linked, "total": total,
                        "coverage": round(ratio, 3)},
                suggested_action="run edgar-resolve for uncovered"
                                 " symbols"))

    # -- health rows must trace to category legs ---------------------
    bare = db.execute_query(
        "SELECT symbol, period_end FROM company_health_quarterly"
        " WHERE NOT superseded AND verdict='scored'"
        " AND (category_scores IS NULL"
        "      OR category_scores::text IN ('{}','null'))"
        + sym_where, q)
    checked += len(bare)
    failed += len(bare)
    findings += [Finding(
        rule="scored_without_legs", severity="fail",
        entity_type="symbol", entity_id=r["symbol"],
        detail={"period": str(r["period_end"])})
        for r in bare]

    actions: list[dict] = []
    if params.get("repair"):
        from app.signals import company_health
        bad = {f.entity_id for f in findings
               if f.severity == "fail" and f.entity_type == "symbol"}
        for sym in sorted(bad):
            try:
                company_health.score_symbol(db, sym)
                actions.append({"action": "rescore", "symbol": sym})
            except Exception as exc:
                findings.append(Finding(
                    rule="rescore_error", severity="error",
                    entity_type="symbol", entity_id=sym,
                    detail={"error": str(exc)[:200]}))

    return {"checks_run": checked, "checks_failed": failed,
            "checks_warned": warned, "checks_skipped": 0,
            "entities": sorted(entities),
            "closed_domain": not syms, "findings": findings,
            "actions": actions,
            "summary": {"rows_checked": checked}}
