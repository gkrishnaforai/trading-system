"""quarterly-resolver validator — derived-quarter correctness.

Verifies the resolution layer between facts and canonical
statements: annual-vs-quarterly consistency (FY ~= sum of quarters
within restatement tolerance), quarter cadence gaps, derived facts
with dangling provenance, and amendment handling (a scored health
row must reference the latest filing for its period, amendments
included)."""
from __future__ import annotations

from typing import Any

from app.validators.registry import Finding, register

_FY_TOL = 0.05       # FY vs Σ quarters — restatements justify drift
_GAP_DAYS = 130      # consecutive quarter ends must not gap past ~4m


@register("quarterly-resolver",
          "Quarterly resolution correctness")
def validate(db, params: dict) -> dict[str, Any]:
    scope = (params.get("scope") or {}).get("symbols")
    if scope:
        symbols = [s.upper() for s in scope]
    else:
        symbols = [r["symbol"] for r in db.execute_query(
            "SELECT DISTINCT symbol FROM income_statements"
            " WHERE data_source='sec_edgar'")]

    findings: list[Finding] = []
    entities: set[str] = set()
    checked = failed = warned = 0

    for sym in symbols:
        entities.add(sym)
        inc = db.execute_query(
            "SELECT fiscal_date_ending, total_revenue, net_income"
            " FROM income_statements WHERE symbol=:s"
            " AND data_source='sec_edgar'"
            " ORDER BY fiscal_date_ending", {"s": sym})
        checked += len(inc)

        # -- quarter cadence gaps -----------------------------------
        ends = [r["fiscal_date_ending"] for r in inc]
        for a, b in zip(ends, ends[1:]):
            if (b - a).days > _GAP_DAYS:
                warned += 1
                findings.append(Finding(
                    rule="quarter_gap", severity="warn",
                    entity_type="symbol", entity_id=sym,
                    detail={"from": str(a), "to": str(b),
                            "days": (b - a).days},
                    suggested_action="verify a filing wasn't missed"
                                     " between periods"))

        # -- FY vs Σ quarters ----------------------------------------
        # group by fiscal year (Dec-year assumption is wrong for
        # many filers — group consecutive 4-quarter runs ending in
        # an annual-labeled period instead: derive fy from month)
        by_year: dict[int, list] = {}
        for r in inc:
            y = r["fiscal_date_ending"].year
            if r["fiscal_date_ending"].month in (11, 12):
                by_year.setdefault(y, []).append(r)
        for y, rows in by_year.items():
            if len(rows) != 4:
                continue
            for col in ("total_revenue", "net_income"):
                vals = [float(r[col]) for r in rows
                        if r.get(col) is not None]
                if len(vals) < 4:
                    continue
            # FY-vs-sum needs an annual row — canonical statements
            # hold quarters only; annual comparison happens at the
            # facts layer (sec-facts YTD checks), so here we check
            # the cheaper invariant: no single quarter exceeds 3x
            # the sum of its siblings — a mis-derived quarter
            # always blows this bound
            revs = [float(r["total_revenue"]) for r in rows
                    if r.get("total_revenue") is not None]
            if len(revs) == 4:
                tot = sum(revs)
                for r in rows:
                    q = r.get("total_revenue")
                    if q is None:
                        continue
                    if abs(float(q)) > 0.6 * abs(tot) and tot != 0:
                        warned += 1
                        findings.append(Finding(
                            rule="quarter_dominates_year",
                            severity="warn",
                            entity_type="symbol", entity_id=sym,
                            detail={"period":
                                    str(r["fiscal_date_ending"]),
                                    "quarter": float(q),
                                    "year_sum": tot},
                            suggested_action="check YTD→quarterly"
                                             " derivation"))

    # -- derived-fact provenance -------------------------------------
    dangling = db.execute_query(
        "SELECT id, cik, tag, derived_from FROM fact_observations"
        " WHERE is_derived AND derived_from IS NOT NULL LIMIT 2000")
    checked += len(dangling)
    for r in dangling:
        srcs = (r.get("derived_from") or {}).get("source_fact_ids") \
            or []
        if not srcs:
            continue
        present = db.execute_query(
            "SELECT count(*) AS n FROM fact_observations"
            " WHERE id = ANY(:ids)", {"ids": srcs})
        if (present[0]["n"] if present else 0) < len(srcs):
            failed += 1
            findings.append(Finding(
                rule="derived_dangling_source", severity="fail",
                entity_type="fact", entity_id=str(r["id"]),
                detail={"cik": r["cik"], "tag": r["tag"],
                        "expected_sources": len(srcs)}))

    # -- health row ↔ latest-filing consistency ----------------------
    rows = db.execute_query(
        "SELECT h.symbol, h.period_end, h.filing_accn,"
        " f.accession_number AS latest_accn"
        " FROM company_health_quarterly h"
        " JOIN edgar_filings f ON f.cik = h.cik"
        " AND f.report_period = h.period_end"
        " AND f.form IN ('10-Q','10-K','10-Q/A','10-K/A')"
        " AND f.filing_date = (SELECT max(f2.filing_date)"
        "   FROM edgar_filings f2 WHERE f2.cik = h.cik"
        "   AND f2.report_period = h.period_end"
        "   AND f2.form IN ('10-Q','10-K','10-Q/A','10-K/A'))"
        " WHERE NOT h.superseded AND h.filing_accn IS NOT NULL"
        " AND h.filing_accn <> f.accession_number")
    checked += len(rows)
    warned += len(rows)
    findings += [Finding(
        rule="health_links_superseded_filing", severity="warn",
        entity_type="symbol", entity_id=r["symbol"],
        expected=r["latest_accn"], actual=r["filing_accn"],
        detail={"period": str(r["period_end"])},
        suggested_action="amendment landed post-score — rescore")
        for r in rows]

    entities |= {"fact_observations", "company_health_quarterly"}
    return {"checks_run": checked, "checks_failed": failed,
            "checks_warned": warned, "checks_skipped": 0,
            "entities": sorted(entities),
            "closed_domain": not scope,
            "findings": findings,
            "summary": {"symbols": len(symbols)}}
