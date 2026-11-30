"""sec-ingestion validator — filing event log integrity.

Verifies the EDGAR ingestion layer: amendment discipline (a /A form
must flag as an amendment, amendments should resolve their base
filing), date sanity, obligation-ledger reconciliation (a 'filed'
obligation must reference a real accession), and ingest-state
freshness for tracked symbols."""
from __future__ import annotations

from typing import Any

from app.validators.registry import Finding, register

_STALE_SCAN_DAYS = 7


@register("sec-ingestion", "SEC filing ingestion integrity")
def validate(db, params: dict) -> dict[str, Any]:
    findings: list[Finding] = []
    entities = {"edgar_filings", "edgar_ingest_state",
                "expected_filing_obligations"}
    checked = failed = warned = 0

    # scope.symbols -> filings filter by cik (edgar_filings has no
    # symbol col), ledger filters by symbol directly
    syms = (params.get("scope") or {}).get("symbols")
    cik_where = sym_where = ""
    q: dict[str, Any] = {}
    if syms:
        syms = [s.upper() for s in syms]
        cik_rows = db.execute_query(
            "SELECT cik FROM edgar_entities"
            " WHERE symbol = ANY(:syms)", {"syms": syms})
        q = {"syms": syms,
             "ciks": [r["cik"] for r in cik_rows]}
        cik_where = " AND cik = ANY(:ciks)"
        sym_where = " AND symbol = ANY(:syms)"

    def check(n: int):
        nonlocal checked
        checked += n

    # -- amendment discipline --------------------------------------
    bad_flag = db.execute_query(
        "SELECT accession_number, form FROM edgar_filings"
        " WHERE form LIKE '%/A' AND NOT is_amendment" + cik_where, q)
    check(len(bad_flag))
    failed += len(bad_flag)
    findings += [Finding(
        rule="amendment_not_flagged", severity="fail",
        entity_type="filing", entity_id=r["accession_number"],
        expected="is_amendment=true for /A form",
        actual={"form": r["form"], "is_amendment": False},
        suggested_action="backfill is_amendment + amends_accession")
        for r in bad_flag]

    orphans = db.execute_query(
        "SELECT accession_number, form, report_period"
        " FROM edgar_filings WHERE is_amendment"
        " AND amends_accession_number IS NULL" + cik_where, q)
    check(len(orphans))
    warned += len(orphans)
    findings += [Finding(
        rule="amendment_orphan", severity="warn",
        entity_type="filing", entity_id=r["accession_number"],
        detail={"form": r["form"],
                "report_period": str(r["report_period"])},
        suggested_action="resolve base accession by form+period")
        for r in orphans]

    # -- date / content sanity --------------------------------------
    no_accept = db.execute_query(
        "SELECT accession_number, form, filing_date"
        " FROM edgar_filings WHERE acceptance_datetime IS NULL"
        + cik_where, q)
    check(len(no_accept))
    warned += len(no_accept)
    findings += [Finding(
        rule="missing_acceptance_ts", severity="warn",
        entity_type="filing", entity_id=r["accession_number"],
        detail={"form": r["form"],
                "filing_date": str(r["filing_date"])})
        for r in no_accept]

    future = db.execute_query(
        "SELECT accession_number, filing_date FROM edgar_filings"
        " WHERE filing_date > CURRENT_DATE + 1" + cik_where, q)
    check(len(future))
    failed += len(future)
    findings += [Finding(
        rule="filing_date_future", severity="fail",
        entity_type="filing", entity_id=r["accession_number"],
        actual=str(r["filing_date"])) for r in future]

    # -- obligation ledger vs filings -------------------------------
    phantom = db.execute_query(
        "SELECT o.id, o.symbol, o.accession_number FROM"
        " expected_filing_obligations o WHERE o.status='filed'"
        " AND o.accession_number IS NOT NULL"
        " AND NOT EXISTS (SELECT 1 FROM edgar_filings f"
        "               WHERE f.accession_number"
        "                   = o.accession_number)" + sym_where, q)
    check(len(phantom))
    failed += len(phantom)
    findings += [Finding(
        rule="filed_obligation_phantom", severity="fail",
        entity_type="symbol", entity_id=r["symbol"],
        detail={"obligation_id": r["id"],
                "accession": r["accession_number"]},
        suggested_action="reconcile obligation→filing link")
        for r in phantom]

    filed_no_accn = db.execute_query(
        "SELECT id, symbol FROM expected_filing_obligations"
        " WHERE status='filed' AND accession_number IS NULL"
        + sym_where, q)
    check(len(filed_no_accn))
    failed += len(filed_no_accn)
    findings += [Finding(
        rule="filed_without_accession", severity="fail",
        entity_type="symbol", entity_id=r["symbol"],
        detail={"obligation_id": r["id"]})
        for r in filed_no_accn]

    stuck = db.execute_query(
        "SELECT id, symbol, period_end FROM expected_filing_obligations"
        " WHERE status='expected' AND expected_due_date"
        " < CURRENT_DATE - 30" + sym_where, q)
    check(len(stuck))
    warned += len(stuck)
    findings += [Finding(
        rule="obligation_stuck_expected", severity="warn",
        entity_type="symbol", entity_id=r["symbol"],
        detail={"period_end": str(r["period_end"]),
                "obligation_id": r["id"]},
        suggested_action="sec-incremental reconcile pass")
        for r in stuck]

    # -- ingest freshness -------------------------------------------
    stale = db.execute_query(
        "SELECT symbol FROM edgar_ingest_state"
        " WHERE (filings_scanned_at IS NULL"
        " OR filings_scanned_at < now() - interval '"
        + str(_STALE_SCAN_DAYS) + " days')" + sym_where, q)
    check(len(stale))
    warned += len(stale)
    findings += [Finding(
        rule="filings_scan_stale", severity="warn",
        entity_type="symbol", entity_id=r["symbol"],
        expected=f"scanned within {_STALE_SCAN_DAYS}d")
        for r in stale]

    run_n = checked
    return {"checks_run": run_n, "checks_failed": failed,
            "checks_warned": warned, "checks_skipped": 0,
            "entities": sorted(entities), "findings": findings,
            "summary": {"rows_checked": run_n}}
