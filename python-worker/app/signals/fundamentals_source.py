"""Fundamentals source seam — SEC-primary read path for flywheel legs.

Consumers ask for statement bundles in the FMP JSON shape they were
written against; the seam decides where those rows come from:

    MP_FUNDAMENTALS_SOURCE=sec   canonical data_source='sec_edgar'
                                 rows only — the cutover end-state
    MP_FUNDAMENTALS_SOURCE=fmp   provider calls only — escape hatch
    MP_FUNDAMENTALS_SOURCE=dual  (default) SEC when the symbol has ≥6
                                 resolved income quarters; NULL SEC
                                 fields fill from the same-period FMP
                                 row. Thin SEC coverage → FMP bundle.
    MP_DATA_MODE=public_only forces sec — the licensed door is closed
    upstream anyway; reading SEC yields data instead of nothing.

SEC rows normalize to FMP field names so _fundamental_accel and
_balance_health keep identical math — only the fetch moves behind
the seam. That is deliberate: the parity validator already proves
the values agree; the flywheel's guarded arithmetic (base-effect
clamps, sign rules) must not be re-derived.
"""
from __future__ import annotations

import logging
import os
from typing import Any, Optional

from app.utils.data_mode import public_only

logger = logging.getLogger(__name__)

MODE_ENV = "MP_FUNDAMENTALS_SOURCE"
_MODES = ("sec", "fmp", "dual")
# the accel math needs ≥6 quarters to form YoY legs; thinner SEC
# coverage produces {} anyway — hand the whole bundle to FMP
_MIN_SEC_QUARTERS = 6

# canonical column → FMP json key. The consumer contract is the FMP
# shape; these maps are the only place that translation lives.
_INC_MAP = {
    "fiscal_date_ending": "date",
    "total_revenue": "revenue",
    "gross_profit": "grossProfit",
    "operating_income": "operatingIncome",
    "net_income": "netIncome",
    "research_and_development": "researchAndDevelopmentExpenses",
    "interest_expense": "interestExpense",
    "income_tax_expense": "incomeTaxExpense",
    "cost_of_revenue": "costOfRevenue",
    "sga_expense": "sellingGeneralAndAdministrativeExpenses",
    "eps_diluted": "epsDiluted",
    "diluted_shares": "weightedAverageShsOutDil",
}
_CF_MAP = {
    "fiscal_date_ending": "date",
    "operating_cash_flow": "operatingCashFlow",
    "capital_expenditures": "capitalExpenditure",
    "free_cash_flow": "freeCashFlow",
    "depreciation_and_amortization": "depreciationAndAmortization",
    "stock_based_compensation": "stockBasedCompensation",
    "acquisitions_net": "acquisitionsNet",
    "share_buybacks": "shareBuybacks",
    "dividends_paid": "dividendsPaid",
}
_BS_MAP = {
    "fiscal_date_ending": "date",
    "total_assets": "totalAssets",
    "total_liabilities": "totalLiabilities",
    "total_shareholder_equity": "totalStockholdersEquity",
    "cash_and_cash_equivalents": "cashAndCashEquivalents",
    "short_term_investments": "shortTermInvestments",
    "long_term_debt": "longTermDebt",
    "short_term_debt": "shortTermDebt",
    "net_receivables": "netReceivables",
    "inventory": "inventory",
    "total_debt": "totalDebt",
    "capital_lease_obligations": "capitalLeaseObligations",
    "operating_lease_liability": "operatingLeaseLiability",
    "minority_interest": "minorityInterest",
}


def mode() -> str:
    """sec | fmp | dual — env-read per call so a worker restart flips
    it without a settings reload. public_only forces sec."""
    if public_only():
        return "sec"
    raw = os.environ.get(MODE_ENV, "dual").strip().lower()
    return raw if raw in _MODES else "dual"


def _norm(row: dict, mapping: dict) -> dict:
    out = {dst: row.get(src) for src, dst in mapping.items()
           if src in row}
    # consumers probe eps then epsDiluted — feed both from diluted
    if "epsDiluted" in mapping.values() and out.get("epsDiluted") \
            is not None:
        out["eps"] = out["epsDiluted"]
    return out


def _db(db=None):
    if db is not None:
        return db
    from app.database import db as _real
    return _real


def _sec_bundle(db, sym: str, n: int) -> dict:
    income = [_norm(r, _INC_MAP) for r in db.execute_query(
        "SELECT * FROM income_statements WHERE symbol=:s"
        " AND data_source='sec_edgar'"
        " ORDER BY fiscal_date_ending DESC LIMIT :n",
        {"s": sym, "n": n})]
    cashflow = [_norm(r, _CF_MAP) for r in db.execute_query(
        "SELECT * FROM cash_flow_statements WHERE symbol=:s"
        " AND data_source='sec_edgar'"
        " ORDER BY fiscal_date_ending DESC LIMIT :n",
        {"s": sym, "n": n})]
    balance = [_norm(r, _BS_MAP) for r in db.execute_query(
        "SELECT * FROM balance_sheets WHERE symbol=:s"
        " AND data_source='sec_edgar'"
        " ORDER BY fiscal_date_ending DESC LIMIT :n",
        {"s": sym, "n": n})]
    return {"income": income, "cashflow": cashflow,
            "balance": balance, "src": "sec_edgar"}


def _fmp_bundle(fmp, sym: str, n: int) -> dict:
    income = fmp._make_request(
        "/income-statement",
        {"symbol": sym, "period": "quarter", "limit": n}) or []
    try:
        cashflow = fmp.get_cash_flow_statement(sym, "quarter") or []
    except Exception:
        cashflow = []
    return {"income": income[:n], "cashflow": cashflow[:n],
            "balance": [], "src": "fmp"}


def _fill_nulls(sec_rows: list[dict], fmp_rows: list[dict]) -> None:
    """In dual mode an SEC row's NULL field fills from the FMP row at
    the same period_end — SEC-verified values are never overwritten,
    provider-synthesized fields (GOOGL gross profit) still flow."""
    by_date = {str(r.get("date") or r.get("fiscalDateEnding"))[:10]: r
               for r in fmp_rows if r}
    for row in sec_rows:
        fr = by_date.get(str(row.get("date"))[:10])
        if not fr:
            continue
        for k, v in fr.items():
            if row.get(k) is None and v is not None:
                row[k] = v


def statements(sym: str, fmp=None, n: int = 8, db=None,
               mode: Optional[str] = None) -> dict:
    """{'income','cashflow','balance','src'} newest-first, FMP-shaped."""
    m = mode or globals()["mode"]()
    db = _db(db)
    if m == "fmp":
        return _fmp_bundle(fmp, sym, n)
    sec = _sec_bundle(db, sym, n)
    if m == "sec":
        return sec
    if len(sec["income"]) >= _MIN_SEC_QUARTERS:
        try:
            fmp_inc = fmp._make_request(
                "/income-statement",
                {"symbol": sym, "period": "quarter", "limit": n}) or []
            _fill_nulls(sec["income"], fmp_inc)
        except Exception as exc:
            logger.debug("dual fill income %s: %s", sym, exc)
        return sec
    return _fmp_bundle(fmp, sym, n)


def _sec_metrics(db, sym: str) -> dict:
    """The leverage/quality metrics _balance_health reads, derived
    from canonical rows. EBITDA is a proxy (OI + D&A) — the ratio's
    job is capital-structure danger, not precision to the cent."""
    bal = db.execute_query(
        "SELECT * FROM balance_sheets WHERE symbol=:s"
        " AND data_source='sec_edgar'"
        " ORDER BY fiscal_date_ending DESC LIMIT 1", {"s": sym})
    ratios = db.execute_query(
        "SELECT roe, roic FROM financial_ratios WHERE symbol=:s"
        " AND data_source='sec_edgar'"
        " ORDER BY fiscal_date_ending DESC LIMIT 1", {"s": sym})
    legs = db.execute_query(
        "SELECT i.operating_income, c.depreciation_and_amortization"
        " FROM income_statements i"
        " LEFT JOIN cash_flow_statements c"
        "   ON c.symbol=i.symbol"
        "  AND c.fiscal_date_ending=i.fiscal_date_ending"
        "  AND c.data_source=i.data_source"
        " WHERE i.symbol=:s AND i.data_source='sec_edgar'"
        " ORDER BY i.fiscal_date_ending DESC LIMIT :n",
        {"s": sym, "n": 4})
    out: dict[str, Any] = {"netDebtToEBITDATTM": None,
                           "debtToEquityTTM": None,
                           "returnOnEquity": None,
                           "returnOnInvestedCapital": None}
    b = bal[0] if bal else {}
    # provider convention (FMP): totalDebt includes capital/operating
    # lease obligations when filed; netDebt = totalDebt − cash − STI
    total_debt = b.get("total_debt")
    if total_debt is None:
        ltd = float(b.get("long_term_debt") or 0)
        std = float(b.get("short_term_debt") or 0)
        total_debt = ltd + std if (ltd or std) else None
    cash = float(b.get("cash_and_cash_equivalents") or 0)
    sti = float(b.get("short_term_investments") or 0)
    eq = float(b.get("total_shareholder_equity") or 0)
    ebitda_parts = [float(r["operating_income"])
                    + float(r.get("depreciation_and_amortization") or 0)
                    for r in legs if r.get("operating_income") is not None]
    ebitda = sum(ebitda_parts) if len(ebitda_parts) >= 3 else None
    # a negative/zero TTM EBITDA can't carry a leverage ratio —
    # the metric means 'how many EBITDA-years to cover net debt' and
    # dividing by a loss produces a meaningless sign
    if ebitda is not None and ebitda > 0 and total_debt is not None:
        out["netDebtToEBITDATTM"] = round(
            (float(total_debt) - cash - sti) / ebitda, 4)
    if eq and eq > 0 and total_debt is not None:
        out["debtToEquityTTM"] = round(float(total_debt) / eq, 4)
    if ratios:
        out["returnOnEquity"] = ratios[0].get("roe")
        out["returnOnInvestedCapital"] = ratios[0].get("roic")
    return out


def metrics(sym: str, fmp=None, db=None,
            mode: Optional[str] = None) -> dict:
    """FMP-key-metrics shape: netDebtToEBITDATTM, debtToEquityTTM,
    returnOnInvestedCapital, returnOnEquity."""
    m = mode or globals()["mode"]()
    db = _db(db)
    if m == "fmp":
        return _fmp_metrics(fmp, sym)
    out = _sec_metrics(db, sym)
    if m == "dual":
        missing = [k for k, v in out.items() if v is None]
        if missing:
            try:
                fill = _fmp_metrics(fmp, sym)
                for k in missing:
                    if fill.get(k) is not None:
                        out[k] = fill[k]
            except Exception as exc:
                logger.debug("dual fill metrics %s: %s", sym, exc)
    return out


def _fmp_metrics(fmp, sym: str) -> dict:
    out: dict[str, Any] = {}
    km = fmp.get_key_metrics_ttm(sym) or []
    if km:
        out["netDebtToEBITDATTM"] = km[0].get("netDebtToEBITDATTM")
        out["debtToEquityTTM"] = km[0].get("debtToEquityTTM")
    try:
        ka = fmp.get_key_metrics(sym) or []
    except Exception:
        ka = []
    if ka:
        out["returnOnInvestedCapital"] = ka[0].get(
            "returnOnInvestedCapital")
        out["returnOnEquity"] = ka[0].get("returnOnEquity")
    return out
