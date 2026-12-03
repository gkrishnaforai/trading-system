"""sec-fmp-parity validator — SEC-resolved values vs the FMP journal.

During the dual-source phase, SEC-derived canonical rows
(income_statements / balance_sheets / cash_flow_statements with
data_source='sec_edgar') are the candidate primary source and FMP's
journal (fundamental_quarterly) is the verification oracle. Every
shared (symbol, period_end, field) is compared under a per-field
tolerance:

    |sec − fmp| <= max(abs_tol, rel_tol * max(|sec|, |fmp|))

Divergences are findings, not verdicts: a restatement or a different
tag vintage legitimately moves a value — the ledger is what tells us
which fields and issuers are safe to cut over, and which still need
tag-registry work.

    match          inside tolerance
    divergent      both present, outside tolerance      → Finding warn
    sec_missing    journal has it, resolver didn't      → Finding warn
    fmp_missing    resolver has it, journal doesn't     → Finding warn
    both_missing   not a check
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from app.validators.registry import Finding, register


@dataclass(frozen=True)
class FieldSpec:
    """One verified value — SEC canonical column ↔ FMP journal column."""
    table: str          # 'income' | 'balance' | 'cashflow'
    sec_col: str
    fmp_col: str
    rel: float = 0.01
    abs_tol: float = 0.0
    abs_cmp: bool = False   # compare magnitudes (sign conventions)


FIELD_SPECS: tuple[FieldSpec, ...] = (
    # --- income statement ---
    FieldSpec("income", "total_revenue", "revenue", rel=0.01),
    FieldSpec("income", "gross_profit", "gross_profit", rel=0.01),
    FieldSpec("income", "operating_income", "operating_income",
              rel=0.02),
    FieldSpec("income", "net_income", "net_income", rel=0.02),
    FieldSpec("income", "eps_diluted", "eps_diluted",
              rel=0.02, abs_tol=0.02),
    FieldSpec("income", "diluted_shares", "shares_diluted", rel=0.02),
    # --- balance sheet ---
    FieldSpec("balance", "total_assets", "total_assets", rel=0.01),
    FieldSpec("balance", "total_liabilities", "total_liabilities",
              rel=0.01),
    FieldSpec("balance", "total_shareholder_equity", "equity",
              rel=0.02),          # NCI inclusion differs by provider
    FieldSpec("balance", "cash_and_cash_equivalents", "cash",
              rel=0.02),          # restricted-cash grouping differs
    FieldSpec("balance", "total_debt", "total_debt", rel=0.02),
    # --- cash flow ---
    FieldSpec("cashflow", "operating_cash_flow", "operating_cf",
              rel=0.01),
    FieldSpec("cashflow", "capital_expenditures", "capex",
              rel=0.01, abs_cmp=True),   # FMP sign convention varies
    FieldSpec("cashflow", "free_cash_flow", "free_cf", rel=0.02),
)

_TABLE_OF = {"income": "income_statements",
             "balance": "balance_sheets",
             "cashflow": "cash_flow_statements"}


def field_diff(spec: FieldSpec, sec_val, fmp_val) -> dict:
    """One value comparison → {status, sec, fmp, diff, diff_pct}."""
    out = {"field": spec.sec_col, "table": spec.table,
           "sec": sec_val, "fmp": fmp_val}
    if sec_val is None and fmp_val is None:
        out["status"] = "both_missing"
        return out
    if sec_val is None:
        out["status"] = "sec_missing"
        return out
    if fmp_val is None:
        out["status"] = "fmp_missing"
        return out
    a, b = float(sec_val), float(fmp_val)
    if spec.abs_cmp:
        a, b = abs(a), abs(b)
    diff = a - b
    out["diff"] = diff
    out["diff_pct"] = (diff / max(abs(a), abs(b))
                       if max(abs(a), abs(b)) > 0 else 0.0)
    band = max(spec.abs_tol, spec.rel * max(abs(a), abs(b)))
    # epsilon absorbs float noise at the boundary — 0.51−0.49 is
    # 0.020000000000000004, not exactly 0.02
    out["status"] = ("match" if abs(diff) <= band + 1e-9
                     else "divergent")
    return out


def compare_period(symbol: str, period_end: str, sec: dict,
                   fmp: dict,
                   specs: tuple = FIELD_SPECS) -> list[dict]:
    """All field diffs for one (symbol, period_end).
    sec = {'income': {...}, 'balance': {...}, 'cashflow': {...}};
    fmp = one fundamental_quarterly row."""
    out = []
    for spec in specs:
        d = field_diff(spec, (sec.get(spec.table) or {}).get(spec.sec_col),
                       fmp.get(spec.fmp_col))
        d.update({"symbol": symbol, "period_end": str(period_end)})
        out.append(d)
    return out


def load_parity_rows(db, sym: str):
    """SEC canonical + FMP journal rows for one symbol →
    (sec{table→period→row}, fmp_by_pe). Shared by the nightly
    validator and the /admin side-by-side surface — one loading
    path so what the page shows is exactly what the validator
    scored."""
    sec: dict[str, dict[str, dict]] = {"income": {}, "balance": {},
                                       "cashflow": {}}
    for table_key, table in _TABLE_OF.items():
        cols = sorted({s.sec_col for s in FIELD_SPECS
                       if s.table == table_key})
        for r in db.execute_query(
                f"SELECT fiscal_date_ending, {', '.join(cols)}"
                f" FROM {table} WHERE symbol=:s"
                " AND data_source='sec_edgar'", {"s": sym}):
            sec[table_key][str(r["fiscal_date_ending"])] = r
    fmp_by_pe = {str(r["period_end"]): r for r in db.execute_query(
        "SELECT * FROM fundamental_quarterly WHERE symbol=:s",
        {"s": sym})}
    return sec, fmp_by_pe


def _symbols(db, params) -> list[str]:
    scope = (params.get("scope") or {}).get("symbols")
    if scope:
        return [s.upper() for s in scope]
    return [r["symbol"] for r in db.execute_query(
        "SELECT DISTINCT symbol FROM income_statements"
        " WHERE data_source='sec_edgar'")]


@register("sec-fmp-parity",
          "SEC-resolved vs FMP journal parity")
def validate(db, params: dict) -> dict[str, Any]:
    findings: list[Finding] = []
    entities: set[str] = set()
    checked = warned = skipped = 0
    per_symbol: dict[str, dict] = {}

    for sym in _symbols(db, params):
        entities.add(sym)
        stats = {"match": 0, "divergent": 0, "sec_missing": 0,
                 "fmp_missing": 0, "both_missing": 0}
        sec, fmp_by_pe = load_parity_rows(db, sym)
        fmp_rows = list(fmp_by_pe.values())

        periods = set().union(*[set(t) for t in sec.values()])
        periods |= set(fmp_by_pe)

        for pe in sorted(periods):
            bundle = {k: t.get(pe) or {} for k, t in sec.items()}
            fmp = fmp_by_pe.get(pe) or {}
            if not any(bundle.values()) and not fmp:
                continue
            if not fmp:
                skipped += 1
                findings.append(Finding(
                    rule="period_without_journal", severity="warn",
                    entity_type="symbol", entity_id=sym,
                    detail={"period_end": pe,
                            "sec_fields": sum(
                                v is not None
                                for t in bundle.values()
                                for v in t.values()
                                if isinstance(v, (int, float)))},
                    suggested_action="run fundamental-journal for "
                                     "this symbol"))
                continue
            for d in compare_period(sym, pe, bundle, fmp):
                stats[d["status"]] += 1
                if d["status"] == "both_missing":
                    continue
                checked += 1
                if d["status"] == "divergent":
                    warned += 1
                    findings.append(Finding(
                        rule="sec_fmp_divergent", severity="warn",
                        entity_type="symbol", entity_id=sym,
                        expected=d["fmp"], actual=d["sec"],
                        detail={"field": d["field"],
                                "table": d["table"],
                                "period_end": pe,
                                "diff_pct": round(d["diff_pct"], 4)},
                        suggested_action="check tag vintage / "
                                         "restatement vs provider"))
                elif d["status"] == "sec_missing":
                    warned += 1
                    findings.append(Finding(
                        rule="sec_unresolved_field", severity="warn",
                        entity_type="symbol", entity_id=sym,
                        expected=d["fmp"], actual=None,
                        detail={"field": d["field"],
                                "period_end": pe},
                        suggested_action="extend tag fallbacks or "
                                         "check filer taxonomy"))
                elif d["status"] == "fmp_missing":
                    warned += 1
                    findings.append(Finding(
                        rule="fmp_journal_gap", severity="warn",
                        entity_type="symbol", entity_id=sym,
                        expected=d["sec"], actual=None,
                        detail={"field": d["field"],
                                "period_end": pe},
                        suggested_action="journal refresh or plan-"
                                         "limited field"))
        per_symbol[sym] = stats

    return {"checks_run": checked, "checks_failed": 0,
            "checks_warned": warned, "checks_skipped": skipped,
            "entities": sorted(entities), "findings": findings,
            "summary": {"symbols": len(entities),
                        "field_checks": checked,
                        "per_symbol": {s: v for s, v in
                                       per_symbol.items()}}}
