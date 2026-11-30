"""sec-facts validator — fact_observations integrity.

Verifies the XBRL observation layer: instant facts never carry a
duration, duration facts have sane bounds, dedupe actually holds,
derived facts always cite their sources, and unit mixing is flagged
before any aggregation could blend them."""
from __future__ import annotations

from typing import Any, Optional

from app.validators.registry import Finding, register


def _scope_ciks(db, params: dict) -> Optional[list]:
    """scope.symbols -> ciks via edgar_entities (fact_observations is
    keyed by cik, not symbol). None = unscoped."""
    syms = (params.get("scope") or {}).get("symbols")
    if not syms:
        return None
    rows = db.execute_query(
        "SELECT cik FROM edgar_entities WHERE symbol = ANY(:syms)",
        {"syms": [s.upper() for s in syms]})
    return [r["cik"] for r in rows]


@register("sec-facts", "XBRL fact-observation integrity")
def validate(db, params: dict) -> dict[str, Any]:
    findings: list[Finding] = []
    entities = {"fact_observations"}
    checked = failed = warned = 0

    ciks = _scope_ciks(db, params)
    cik_where = " AND cik = ANY(:ciks)" if ciks is not None else ""
    q: dict[str, Any] = {"ciks": ciks} if ciks is not None else {}

    def check(n):
        nonlocal checked
        checked += n

    # checks_run counts the population EVALUATED — each rule below
    # selects only violating rows, so counting those would report a
    # perfectly clean table as insufficient_data instead of pass.
    check(db.execute_query(
        "SELECT count(*) AS c FROM fact_observations WHERE true"
        + cik_where, q)[0]["c"])

    # instant facts must not carry a period_start — mixing instant
    # and duration semantics poisons every downstream aggregate
    rows = db.execute_query(
        "SELECT id, cik, tag, period_start, period_end"
        " FROM fact_observations"
        " WHERE instant AND period_start IS NOT NULL" + cik_where
        + " LIMIT 500", q)
    check(len(rows))
    failed += len(rows)
    findings += [Finding(
        rule="instant_with_duration", severity="fail",
        entity_type="fact", entity_id=str(r["id"]),
        detail={"cik": r["cik"], "tag": r["tag"],
                "start": str(r["period_start"]),
                "end": str(r["period_end"])})
        for r in rows]

    rows = db.execute_query(
        "SELECT id, cik, tag, period_start, period_end"
        " FROM fact_observations"
        " WHERE NOT instant AND period_start IS NULL" + cik_where
        + " LIMIT 500", q)
    check(len(rows))
    failed += len(rows)
    findings += [Finding(
        rule="duration_missing_start", severity="fail",
        entity_type="fact", entity_id=str(r["id"]),
        detail={"cik": r["cik"], "tag": r["tag"],
                "end": str(r["period_end"])})
        for r in rows]

    rows = db.execute_query(
        "SELECT id, cik, tag, period_start, period_end"
        " FROM fact_observations"
        " WHERE NOT instant AND period_start >= period_end" + cik_where
        + " LIMIT 500", q)
    check(len(rows))
    failed += len(rows)
    findings += [Finding(
        rule="duration_inverted", severity="fail",
        entity_type="fact", entity_id=str(r["id"]),
        detail={"start": str(r["period_start"]),
                "end": str(r["period_end"])})
        for r in rows]

    # dedupe — one issuer/tag/accession/period combination must not
    # appear twice as reported facts. The key MUST include
    # period_start: a 10-Q legitimately reports both the quarter and
    # the YTD window for the same tag ending the same date — those
    # are different observations, not dupes. unit+taxonomy guard the
    # same fact restated in different units/taxonomies.
    dupes = db.execute_query(
        "SELECT cik, taxonomy, tag, accn, unit, period_start,"
        " period_end, count(*) AS n"
        " FROM fact_observations WHERE NOT is_derived" + cik_where
        + " GROUP BY cik, taxonomy, tag, accn, unit, period_start,"
        + " period_end"
        " HAVING count(*) > 1 LIMIT 300", q)
    check(len(dupes))
    failed += len(dupes)
    findings += [Finding(
        rule="duplicate_observation", severity="fail",
        entity_type="cik", entity_id=r["cik"],
        detail={"tag": r["tag"], "accn": r["accn"], "unit": r["unit"],
                "period_start": str(r["period_start"]),
                "period_end": str(r["period_end"]), "n": r["n"]},
        suggested_action="dedupe fact backfill upsert")
        for r in dupes]

    # derived facts must cite their source observations — a derived
    # fact with no provenance is indistinguishable from a bug
    rows = db.execute_query(
        "SELECT id, cik, tag FROM fact_observations"
        " WHERE is_derived AND derived_from IS NULL" + cik_where
        + " LIMIT 500", q)
    check(len(rows))
    failed += len(rows)
    findings += [Finding(
        rule="derived_without_provenance", severity="fail",
        entity_type="fact", entity_id=str(r["id"]),
        detail={"cik": r["cik"], "tag": r["tag"]})
        for r in rows]

    # the same fact reported in two units silently picks one —
    # flag every issuer/tag/period that mixes units
    mixed = db.execute_query(
        "SELECT cik, tag, period_end, count(DISTINCT unit) AS u"
        " FROM fact_observations WHERE NOT is_derived" + cik_where
        + " GROUP BY cik, tag, period_end"
        " HAVING count(DISTINCT unit) > 1 LIMIT 300", q)
    check(len(mixed))
    warned += len(mixed)
    findings += [Finding(
        rule="unit_mixed_same_period", severity="warn",
        entity_type="cik", entity_id=r["cik"],
        detail={"tag": r["tag"], "period_end": str(r["period_end"]),
                "units": r["u"]})
        for r in mixed]

    # reported observations must carry a value — a NULL reported
    # fact is a shape the resolver can't reason about
    nulls = db.execute_query(
        "SELECT id, cik, tag FROM fact_observations"
        " WHERE quality_state='reported' AND value IS NULL" + cik_where
        + " LIMIT 500", q)
    check(len(nulls))
    warned += len(nulls)
    findings += [Finding(
        rule="reported_null_value", severity="warn",
        entity_type="fact", entity_id=str(r["id"]),
        detail={"cik": r["cik"], "tag": r["tag"]})
        for r in nulls]

    return {"checks_run": checked, "checks_failed": failed,
            "checks_warned": warned, "checks_skipped": 0,
            "entities": sorted(entities), "findings": findings,
            "summary": {"rows_flagged": checked}}
