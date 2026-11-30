"""financial-statements validator — canonical statement integrity.

Accounting-identity and ordering checks over resolved rows. Real
distress signals (negative equity, negative FCF, extreme ratios) are
warnings, not errors — the check's job is flagging anomalies for
review, never classifying legitimate filings as broken."""
from __future__ import annotations

from typing import Any

from app.validators.registry import Finding, register

_IDENTITY_TOL = 0.05      # |A - (L+E)| / A must stay under 5%
_FCF_TOL = 0.05           # fcf vs ocf-|capex| reconcile


def _symbols(db, params) -> list[str]:
    scope = (params.get("scope") or {}).get("symbols")
    if scope:
        return [s.upper() for s in scope]
    return [r["symbol"] for r in db.execute_query(
        "SELECT DISTINCT symbol FROM balance_sheets"
        " WHERE data_source='sec_edgar'")]


@register("financial-statements",
          "Canonical statement integrity")
def validate(db, params: dict) -> dict[str, Any]:
    findings: list[Finding] = []
    entities: set[str] = set()
    checked = failed = warned = skipped = 0

    for sym in _symbols(db, params):
        entities.add(sym)
        bal = db.execute_query(
            "SELECT fiscal_date_ending, total_assets,"
            " total_liabilities, total_shareholder_equity"
            " FROM balance_sheets WHERE symbol=:s"
            " AND data_source='sec_edgar'", {"s": sym})
        checked += len(bal)
        for r in bal:
            a, l, e = (r.get("total_assets"),
                       r.get("total_liabilities"),
                       r.get("total_shareholder_equity"))
            if a is None or l is None or e is None:
                continue
            a, l, e = float(a), float(l), float(e)
            if abs(a) > 0 and abs(a - (l + e)) > _IDENTITY_TOL * abs(a):
                warned += 1
                findings.append(Finding(
                    rule="accounting_identity", severity="warn",
                    entity_type="symbol", entity_id=sym,
                    expected="assets = liabilities + equity"
                             f" (±{_IDENTITY_TOL:.0%})",
                    actual={"assets": a, "liab_plus_eq": l + e,
                            "diff_pct":
                                round((a - l - e) / abs(a), 4),
                            "period": str(r["fiscal_date_ending"])},
                    suggested_action="check tag fallbacks for the"
                                     " equity components"))
            if e < 0:
                warned += 1
                findings.append(Finding(
                    rule="negative_equity", severity="warn",
                    entity_type="symbol", entity_id=sym,
                    detail={"equity": e,
                            "period": str(r["fiscal_date_ending"])},
                    suggested_action="verify — legitimate distress"
                                     " or tag mispick"))

        inc = db.execute_query(
            "SELECT fiscal_date_ending, total_revenue, gross_profit,"
            " operating_income, net_income FROM income_statements"
            " WHERE symbol=:s AND data_source='sec_edgar'",
            {"s": sym})
        checked += len(inc)
        for r in inc:
            rev, gp, oi = (r.get("total_revenue"),
                           r.get("gross_profit"),
                           r.get("operating_income"))
            if rev is not None and gp is not None \
                    and float(gp) > float(rev):
                failed += 1
                findings.append(Finding(
                    rule="gross_gt_revenue", severity="fail",
                    entity_type="symbol", entity_id=sym,
                    expected="gross_profit <= total_revenue",
                    actual={"revenue": float(rev),
                            "gross": float(gp),
                            "period": str(r["fiscal_date_ending"])}))
            if gp is not None and oi is not None \
                    and float(oi) > float(gp) * 1.05:
                warned += 1
                findings.append(Finding(
                    rule="operating_gt_gross", severity="warn",
                    entity_type="symbol", entity_id=sym,
                    detail={"gross": float(gp), "op": float(oi),
                            "period": str(r["fiscal_date_ending"])}))
            # a zero revenue quarter beside nonzero quarters is a
            # missing-as-zero smell, not a real zero
            if rev is not None and float(rev) == 0:
                warned += 1
                findings.append(Finding(
                    rule="zero_revenue_period", severity="warn",
                    entity_type="symbol", entity_id=sym,
                    detail={"period": str(r["fiscal_date_ending"])},
                    suggested_action="check whether the value was"
                                     " missing vs truly zero"))

        cf = db.execute_query(
            "SELECT fiscal_date_ending, operating_cash_flow,"
            " free_cash_flow, capital_expenditures"
            " FROM cash_flow_statements WHERE symbol=:s"
            " AND data_source='sec_edgar'", {"s": sym})
        checked += len(cf)
        for r in cf:
            ocf, fcf, capex = (r.get("operating_cash_flow"),
                               r.get("free_cash_flow"),
                               r.get("capital_expenditures"))
            if ocf is None or fcf is None or capex is None:
                continue
            ocf, fcf, capex = float(ocf), float(fcf), float(capex)
            # either sign convention must reconcile within tolerance
            exp_a = ocf - abs(capex)
            exp_b = ocf + capex
            base = max(abs(ocf), 1.0)
            if min(abs(fcf - exp_a), abs(fcf - exp_b)) \
                    > _FCF_TOL * base:
                warned += 1
                findings.append(Finding(
                    rule="fcf_reconciliation", severity="warn",
                    entity_type="symbol", entity_id=sym,
                    expected="fcf ~= ocf - |capex|",
                    actual={"ocf": ocf, "fcf": fcf, "capex": capex,
                            "period": str(r["fiscal_date_ending"])},
                    suggested_action="check capex tag/sign"
                                     " convention"))
            if fcf < 0 and ocf < 0:
                warned += 1
                findings.append(Finding(
                    rule="negative_fcf_and_ocf", severity="warn",
                    entity_type="symbol", entity_id=sym,
                    detail={"fcf": fcf, "ocf": ocf,
                            "period": str(r["fiscal_date_ending"])}))

        rat = db.execute_query(
            "SELECT fiscal_date_ending, current_ratio,"
            " debt_to_equity FROM financial_ratios"
            " WHERE symbol=:s AND data_source='sec_edgar'",
            {"s": sym})
        checked += len(rat)
        for r in rat:
            cr, de = r.get("current_ratio"), r.get("debt_to_equity")
            if cr is not None and (float(cr) < 0 or float(cr) > 100):
                warned += 1
                findings.append(Finding(
                    rule="current_ratio_extreme", severity="warn",
                    entity_type="symbol", entity_id=sym,
                    actual=float(cr),
                    detail={"period": str(r["fiscal_date_ending"])}))
            if de is not None and float(de) < 0:
                warned += 1
                findings.append(Finding(
                    rule="negative_debt_to_equity", severity="warn",
                    entity_type="symbol", entity_id=sym,
                    actual=float(de),
                    detail={"period": str(r["fiscal_date_ending"])}))

    return {"checks_run": checked, "checks_failed": failed,
            "checks_warned": warned, "checks_skipped": skipped,
            "entities": sorted(entities),
            "closed_domain": not scope, "findings": findings,
            "summary": {"symbols": len(entities),
                        "rows_checked": checked}}
