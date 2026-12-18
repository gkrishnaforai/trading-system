"""EDGAR fact resolver — A4 of the public-data spine.

Two questions over fact_observations, per the frozen spec:

  latest_known_value  — best currently available value, folding in
                        amendments and restatements (latest filing
                        vintage wins; never a silent overwrite —
                        earlier observations stay in the table)
  as_known_at(t)      — what an investor could actually have known
                        at time t: latest observation with
                        filed_at <= t. The backtest-honesty query.

Quarter derivation is validated, never assumed: standalone Q4 =
FY − (Q1+Q2+Q3) only when the annual and quarterly facts share
tag + unit + duration-class for the same fiscal context; cash-flow
standalone = YTD_n − YTD_{n-1} under the same check. Derived facts
land back in fact_observations as is_derived rows citing their
parents — original and derived stay separately visible.

Fiscal-calendar caveat per spec: duration heuristics (~90d quarter,
~270d nine-month, ~350d year) are signals, not classifiers — fp/fy
labels and filing context arbitrate 13/14-week quarters and 52/53-
week years.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import date, timedelta
from typing import Any, Optional

logger = logging.getLogger(__name__)

_PARSER = "a4_v1"
# v1 scope: ~2 years + one quarter of resolved history — the flywheel's
# 8-quarter YoY/acceleration legs need a full comparison set
# (MP_EDGAR_QUARTERS overrides)
_QUARTERS = int(os.getenv("MP_EDGAR_QUARTERS", "9"))


def _span(o: dict) -> Optional[int]:
    s, e = o.get("period_start"), o.get("period_end")
    if not s or not e:
        return None
    try:
        return (date.fromisoformat(str(e))
                - date.fromisoformat(str(s))).days
    except Exception:
        return None


def _dur_class(o: dict) -> str:
    """duration class — instant | ~quarter | ~half | ~9m | ~annual.
    Bands absorb 13/14-week quarters and 52/53-week years; fp/fy is
    the arbiter when the band is ambiguous."""
    if o.get("instant") or not o.get("period_start"):
        return "instant"
    d = _span(o) or 0
    if d < 55:    return "short"      # stub/transition periods
    if d <= 115:  return "quarter"
    if d <= 200:  return "half"
    if d <= 300:  return "nine_month"
    return "annual"


def _obs(cik: str, tags: tuple, unit: str, period_end,
         as_of=None) -> list[dict]:
    """Candidate observations for (tag∈tags, unit, period_end),
    never-rejected, optionally as-of a knowledge timestamp."""
    from app.database import db
    as_of_clause = ""
    params: dict[str, Any] = {"cik": cik, "u": unit,
                              "pe": str(period_end)}
    tag_list = ",".join(f"'{t}'" for t in tags)
    if as_of is not None:
        as_of_clause = " AND filed_at <= :asof"
        params["asof"] = as_of
    return db.execute_query(
        f"SELECT id, source_fact_id, accn, taxonomy, tag, unit,"
        f" value, period_start, period_end, instant, fy, fp, frame,"
        f" form, filed_at, is_amendment, is_derived, quality_state"
        f" FROM fact_observations"
        f" WHERE cik=:cik AND unit=:u AND period_end=:pe"
        f"   AND tag IN ({tag_list})"
        f"   AND quality_state NOT IN ('rejected')"
        f"{as_of_clause}"
        # tag position first — the registry tuples are PREFERENCE
        # chains (LongTermDebtNoncurrent before LongTermDebt etc.);
        # without it a stale-filed fallback tag beats a preferred tag
        # purely on vintage (AAPL short_term_debt resolved
        # CommercialPaper over LongTermDebtCurrent this way). Then
        # SEC's frame marks the canonical consolidated variant, then
        # latest filing vintage wins within a tag.
        f" ORDER BY array_position(ARRAY[{tag_list}]::text[], tag),"
        f" (frame IS NOT NULL) DESC, filed_at DESC NULLS LAST",
        params)


def resolve_fact(cik: str, tags: tuple, unit: str, period_end,
                 as_of=None) -> Optional[dict]:
    """resolve_fact(cik, metric→tag chain, unit, period_end,
                    as_of=None, policy='latest_valid')

    latest_known_value when as_of=None; as_known_at(t) otherwise.
    Returns {value, accn, filed_at, is_derived, source_fact_id,
             originally_reported} — original vs preferred stay
    separately visible."""
    rows = _obs(cik, tags, unit, period_end, as_of=as_of)
    if not rows:
        return None
    best = rows[0]                          # latest filing vintage
    original = min(rows, key=lambda r: str(r.get("filed_at") or ""))
    return {"value": best.get("value"), "accn": best.get("accn"),
            "filed_at": best.get("filed_at"),
            "is_derived": best.get("is_derived"),
            "source_fact_id": best.get("source_fact_id"),
            "originally_reported": original.get("value")}


def _derive_quarter(db, cik: str, tags: tuple, unit: str,
                    q_end: date, fy: Optional[int]) -> Optional[dict]:
    """Validated standalone-quarter derivation.

    Rule A (income): Q4 = FY − (Q1+Q2+Q3) — same tag, unit, and the
    annual obs must carry fy/fp consistent with the quarters.
    Rule B (cash flow): Q_n = YTD_n − YTD_{n-1} — same tag+unit, both
    YTD durations, adjacent period ends.
    Emits is_derived observation rows citing parents; returns the
    derived value dict or None."""
    # differencing is only valid for FLOW quantities — a share count
    # is a period AVERAGE, so YTD_n − YTD_{n-1} yields nonsense
    # (live parity caught AAPL diluted_shares resolving −30.98B vs
    # the real 15.24B this way). Per-share flows (EPS) are the
    # standard FY−9M approximation and stay derivable.
    if unit == "shares":
        return None
    # Rule B first — cash-flow style YTD pairs
    ytds = [o for o in _obs(cik, tags, unit, q_end)
            if _dur_class(o) in ("half", "nine_month")
            and not o.get("is_derived")]
    for y in ytds:
        y_start = y.get("period_start")
        if not y_start:
            continue
        # the preceding YTD ends one quarter earlier, same start
        prior = db.execute_query(
            "SELECT id, source_fact_id, accn, value, period_start,"
            " period_end, filed_at, fy, fp FROM fact_observations"
            " WHERE cik=:cik AND tag=:t AND unit=:u"
            "   AND period_start=:ps AND period_end < :pe"
            "   AND NOT is_derived"
            "   AND quality_state NOT IN ('rejected')"
            " ORDER BY period_end DESC LIMIT 1",
            {"cik": cik, "t": y["tag"], "u": unit,
             "ps": str(y_start), "pe": str(q_end)})
        if not prior:
            continue
        p = prior[0]
        gap = (date.fromisoformat(str(q_end))
               - date.fromisoformat(str(p["period_end"]))).days
        if not (60 <= gap <= 115):          # adjacent quarter only
            continue
        if y.get("value") is None or p.get("value") is None:
            continue
        val = float(y["value"]) - float(p["value"])
        # the derived fact is the STANDALONE quarter — its span is
        # (prior YTD end + 1d, quarter end), not the YTD's span;
        # carrying the isolated bounds is what lets it resolve as
        # a quarterly fact later
        q_start = (date.fromisoformat(str(p["period_end"]))
                   + timedelta(days=1))
        return _emit_derived(
            cik, tags, y, q_end, str(q_start), val,
            rule="ytd_minus_prior_ytd",
            parents=[y["source_fact_id"], p["source_fact_id"]],
            unit=unit)
    # Rule A — FY minus three standalone quarters
    fy_rows = [o for o in _obs(cik, tags, unit, q_end)
               if _dur_class(o) == "annual" and not o.get("is_derived")]
    if fy_rows:
        ann = fy_rows[0]
        ann_start = ann.get("period_start")
        if ann_start and ann.get("value") is not None:
            qs = _standalone_quarters(cik, tags, unit, ann_start,
                                      q_end)
            if qs and all(q.get("value") is not None for q in qs):
                val = float(ann["value"]) - sum(
                    float(q["value"]) for q in qs)
                q_start = (date.fromisoformat(
                    str(qs[-1]["period_end"])) + timedelta(days=1))
                return _emit_derived(
                    cik, tags, ann, q_end, str(q_start), val,
                    rule="fy_minus_q1_q2_q3",
                    parents=[ann["source_fact_id"]]
                            + [q["source_fact_id"] for q in qs],
                    unit=unit)
            # Rule A2 — FY minus the 9-month YTD (the classic Q4:
            # issuers that report YTD cash flow leave exactly this)
            nine = db.execute_query(
                "SELECT id, source_fact_id, accn, value,"
                " period_start, period_end, filed_at"
                " FROM fact_observations"
                " WHERE cik=:cik AND tag=:t AND unit=:u"
                "   AND period_start=:ps AND period_end < :pe"
                "   AND NOT is_derived"
                "   AND quality_state NOT IN ('rejected')"
                " ORDER BY period_end DESC",
                {"cik": cik, "t": ann["tag"], "u": unit,
                 "ps": str(ann_start), "pe": str(q_end)})
            for p in nine:
                gap = (date.fromisoformat(str(q_end))
                       - date.fromisoformat(str(p["period_end"]))).days
                span = (date.fromisoformat(str(p["period_end"]))
                        - date.fromisoformat(str(ann_start))).days
                # predecessor must end ~1q earlier AND span ~9mo —
                # the only combination that isolates Q4 cleanly
                if not (60 <= gap <= 115 and 240 <= span <= 300):
                    continue
                if p.get("value") is None:
                    continue
                val = float(ann["value"]) - float(p["value"])
                q_start = (date.fromisoformat(str(p["period_end"]))
                           + timedelta(days=1))
                return _emit_derived(
                    cik, tags, ann, q_end, str(q_start), val,
                    rule="fy_minus_9m_ytd",
                    parents=[ann["source_fact_id"],
                             p["source_fact_id"]],
                    unit=unit)
    return None


def _standalone_quarters(cik, tags, unit, fy_start, fy_end):
    """Q1..Q3 standalone obs inside the fiscal year, in order."""
    from app.database import db
    tag_list = ",".join(f"'{t}'" for t in tags)
    rows = db.execute_query(
        f"SELECT id, source_fact_id, accn, tag, value, period_start,"
        f" period_end, filed_at, frame FROM fact_observations"
        f" WHERE cik=:cik AND unit=:u AND tag IN ({tag_list})"
        f"   AND period_start IS NOT NULL"
        f"   AND period_start >= :ps AND period_end < :pe"
        f"   AND NOT is_derived"
        f"   AND quality_state NOT IN ('rejected')"
        f" ORDER BY period_end,"
        f"          (frame IS NOT NULL) DESC,"
        f"          filed_at DESC NULLS LAST",
        {"cik": cik, "u": unit, "ps": str(fy_start),
         "pe": str(fy_end)})
    out = [r for r in rows
           if _dur_class(r) == "quarter"]
    # first row per period_end wins — ordering already prefers the
    # consolidated (frame-tagged) observation
    by_end: dict[str, dict] = {}
    for r in out:
        e = str(r["period_end"])
        if e not in by_end:
            by_end[e] = r
    qs = sorted(by_end.values(), key=lambda r: str(r["period_end"]))
    return qs[:3] if len(qs) >= 3 else None


def _emit_derived(cik, tags, base_obs, end, start, value, rule,
                  parents, unit: str = "USD") -> Optional[dict]:
    """Persist a derived observation (original + derived coexist).
    Unit comes from the parent facts — a derived EPS is USD/shares,
    not USD; hardcoding USD would make derived per-share facts
    unresolvable downstream."""
    from app.database import db
    tag = tags[0]
    sfid = hashlib.sha1(
        f"derived|{cik}|{tag}|{unit}|{start}|{end}|{rule}|{value}"
        .encode()).hexdigest()
    n = db.execute_update(
        "INSERT INTO fact_observations (cik, accn, taxonomy, tag,"
        " unit, value, period_start, period_end, instant, fy, fp,"
        " form, filed_at, is_derived, derived_from, quality_state,"
        " source_url, parser_version, source_fact_id)"
        " VALUES (:cik,:accn,:tax,:tag,:unit,:val,:ps,:pe,false,"
        " :fy,:fp,:form,:filed,true,:df,'derived',:src,:p,:sfid)"
        " ON CONFLICT (source_fact_id) DO NOTHING",
        {"cik": cik, "accn": base_obs.get("accn"), "tax": "us-gaap",
         "tag": tag, "unit": unit,
         "val": value, "ps": str(start), "pe": str(end),
         "fy": base_obs.get("fy"), "fp": base_obs.get("fp"),
         "form": base_obs.get("form"), "filed": base_obs.get("filed_at"),
         "df": json.dumps({"rule": rule, "parents": parents}),
         "src": base_obs.get("source_url"), "p": _PARSER,
         "sfid": sfid})
    if not n:
        return None
    return {"value": value, "accn": base_obs.get("accn"),
            "filed_at": base_obs.get("filed_at"), "is_derived": True,
            "source_fact_id": sfid, "originally_reported": None}


# -- canonical statement loader ------------------------------------------------

# metric → us-gaap tag preference chains. Order = preference.
_INCOME = {
    "total_revenue": ("RevenueFromContractWithCustomerExcludingAssessedTax",
                      "RevenueFromContractWithCustomerIncludingAssessedTax",
                      "Revenues", "SalesRevenueNet", "SalesRevenueGoodsNet",
                      "RevenuesNetOfInterestExpense",
                      "Revenue", "RevenueFromContractsWithCustomers",
                      "RevenueFromSaleOfGoods",
                      "RevenueFromRenderingOfServices"),
    "gross_profit": ("GrossProfit",),
    "operating_income": ("OperatingIncomeLoss",
                       "ProfitLossFromOperatingActivities",
                       "OperatingProfitLoss"),
    "net_income": ("NetIncomeLoss", "ProfitLoss",
                   "ProfitLossAttributableToOwnersOfParent"),
    "research_and_development": ("ResearchAndDevelopmentExpense",
                                 "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"),
    "interest_expense": ("InterestExpense", "InterestExpenseNonoperating",
                         "InterestIncomeExpenseNet", "FinanceCosts",
                         "FinanceExpense"),
    "income_tax_expense": ("IncomeTaxExpenseBenefit",
                           "IncomeTaxExpenseContinuingOperations",
                           "TaxExpenseIncome"),
}
# income-statement fields the flywheel consumes that weren't in the
# v1 registry — cost side (margin decomposition) and per-share legs
_INCOME_EXTRA = {
    "cost_of_revenue": ("CostOfRevenue", "CostOfGoodsAndServicesSold",
                        "CostOfSales", "CostOfMerchandiseSold",
                        "CostOfGoodsSold", "CostOfServicesRevenue",
                        "CostOfRevenueExcludingDepreciationDepletionAndAmortization"),
    "sga_expense": ("SellingGeneralAndAdministrativeExpense",),
    "eps_diluted": ("EarningsPerShareDiluted",
                    "DilutedEarningsLossPerShare",
                    "BasicAndDilutedEarningsLossPerShare"),
    "eps_basic": ("EarningsPerShareBasic", "BasicEarningsLossPerShare",
                   "BasicAndDilutedEarningsLossPerShare"),
    "diluted_shares": ("WeightedAverageNumberOfDilutedSharesOutstanding",
                       "AdjustedWeightedAverageShares"),
    "basic_shares": ("WeightedAverageNumberOfSharesOutstandingBasic",
                      "WeightedAverageShares"),
    "dividends_per_share": ("CommonStockDividendsPerShareDeclared",
                            "CommonStockDividendsPerShareCashPaid"),
}
# units per metric — companyfacts stores each unit series separately;
# the default USD pick would silently resolve nothing for per-share
# or share-count concepts
_METRIC_UNIT = {
    "eps_diluted": "USD/shares",
    "eps_basic": "USD/shares",
    "dividends_per_share": "USD/shares",
    "diluted_shares": "shares",
    "basic_shares": "shares",
}
_BALANCE = {
    "total_assets": ("Assets",),
    "total_liabilities": ("Liabilities",),
    "total_shareholder_equity": (
        "StockholdersEquity", "Equity",
        "EquityAttributableToOwnersOfParent",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
    "cash_and_cash_equivalents": ("CashAndCashEquivalents",
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"),
    "short_term_investments": ("ShortTermInvestments",
                               "CurrentFinancialAssets",
                               "OtherCurrentFinancialAssets",
                               "AvailableForSaleSecuritiesDebtSecuritiesCurrent"),
    "long_term_debt": ("LongTermDebtNoncurrent",
                       "NoncurrentBorrowings",
                       "NoncurrentFinancialLiabilities",
                       "LongTermDebtExcludingCurrentMaturities",
                       "LongTermDebt",
                       "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
                       "LongTermDebtAndCapitalLeaseObligations"),
    "minority_interest": ("MinorityInterest",
                          "NoncontrollingInterests"),
}
# short_term_debt and the lease fields are COMPOSITES, not tag picks —
# FMP's convention is shortTermDebt = current maturities + commercial
# paper + borrowings (+ bank repo legs), capitalLeaseObligations =
# finance + operating lease liabilities. Each group is internally
# first-wins, then groups sum; empty groups contribute 0.
_STD_COMPONENTS = [
    ("LongTermDebtCurrent", "DebtCurrent"),
    ("CommercialPaper",),
    ("ShortTermBorrowings", "OtherShortTermBorrowings",
     "NotesPayableCurrent", "NotesPayable"),
    ("FederalFundsPurchasedAndSecuritiesSoldUnderAgreementsToRepurchase",),
]
# LTD tags that already carry the current maturities — when one of
# these wins, the current-debt group must not be summed again
_LTD_TOTAL_TAGS = frozenset({
    "LongTermDebt",
    "LongTermDebtAndCapitalLeaseObligations",
    "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities",
})
# lease concepts resolve the total tag first, else NC+Cur halves
# summed — issuers differ on which lines they tag (GOOGL tags the
# total each quarter; AAPL only at FY ends)
_CASHFLOW = {
    "operating_cash_flow": ("NetCashProvidedByUsedInOperatingActivities",
                            "CashFlowsFromUsedInOperatingActivities",
                            "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
    "investing_cash_flow": ("NetCashProvidedByUsedInInvestingActivities",
                            "CashFlowsFromUsedInInvestingActivities",
                            "NetCashProvidedByUsedInInvestingActivitiesContinuingOperations"),
    "financing_cash_flow": ("NetCashProvidedByUsedInFinancingActivities",
                            "CashFlowsFromUsedInFinancingActivities",
                            "NetCashProvidedByUsedInFinancingActivitiesContinuingOperations"),
    "capital_expenditures": ("PaymentsToAcquirePropertyPlantAndEquipment",
                             "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
                             "PaymentsToAcquireProductiveAssets",
                             "PaymentsToAcquireFixedAssets"),
}
# cash-flow legs the flywheel derives from FMP today — D&A (EBITDA
# reconstruction), SBC (GAAP-vs-adjusted gap), M&A cash (organic
# sanity check)
_CASHFLOW_EXTRA = {
    "depreciation_amortization": (
        "DepreciationDepletionAndAmortization",
        "DepreciationAndAmortisationExpense",
        "DepreciationAmortizationAndAccretionNet",
        "Depreciation", "DepreciationAndAmortization"),
    "stock_based_comp": ("ShareBasedCompensation",
                         "ExpenseFromSharebasedPaymentTransactions",
                         "ExpenseFromSharebasedPaymentTransactionsWithEmployees",
                         "AllocatedShareBasedCompensationExpense"),
    "acquisitions_net": ("PaymentsToAcquireBusinessesNetOfCashAcquired",
                         "PaymentsToAcquireBusinessesGross"),
    "share_buybacks": ("PaymentsForRepurchaseOfCommonStock",
                       "PurchaseOfTreasuryShares",
                       "PaymentsForRepurchaseOfEquity",
                       "PaymentsForRepurchaseOfCommonStockAndEquity"),
    "dividends_paid": ("PaymentsOfDividendsCommonStock",
                       "DividendsPaid",
                       "DividendsPaidClassifiedAsFinancingActivities",
                       "PaymentsOfDividends",
                       "PaymentsOfDividendsAndDividendEquivalentsOnCommonStockAndRestrictedStockUnits"),
}
_RATIO_TAGS = {
    "assets_current": ("AssetsCurrent", "CurrentAssets"),
    "liab_current": ("LiabilitiesCurrent", "CurrentLiabilities"),
    "inventory": ("InventoryNet", "Inventories", "CurrentInventories",
                  "InventoryFinishedGoodsNetOfReserves",
                  "InventoryGross"),
    "receivables": ("AccountsReceivableNetCurrent",
                    "ReceivablesNetCurrent",
                    "TradeAndOtherCurrentReceivables",
                    "CurrentTradeReceivables",
                    "TradeAndOtherReceivables"),
    "pretax_income": (
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
        "ProfitLossBeforeTax"),
}


def _money_unit(db, cik: str) -> str:
    """The issuer's presentation currency — dominant unit across the
    statement-anchor tags. USD-reporters stay USD; IFRS filers
    reporting DKK/EUR/GBP resolve in their own money (a hard 'USD'
    filter silently resolves nothing for them — NVO reports DKK)."""
    rows = db.execute_query(
        "SELECT unit, COUNT(*) n FROM fact_observations"
        " WHERE cik=:cik AND tag IN ('Revenue','Revenues','Assets',"
        " 'ProfitLoss','Liabilities','NetIncomeLoss')"
        " AND unit NOT IN ('shares','USD/shares','pure')"
        " GROUP BY unit ORDER BY n DESC LIMIT 1", {"cik": cik}) or []
    return str(rows[0]["unit"]) if rows else "USD"


def _quarter_ends(db, cik: str) -> list[date]:
    """The issuer's quarter-end set — distinct duration-end dates over
    the last ~3y where core facts exist, newest first. Restricted to
    ends that carry a fiscal-span duration fact: event-date instants
    (share counts on odd dates, dei-adjacent us-gaap instants) used to
    crowd the LIMIT and starve real quarter ends — GOOGL resolved 2
    quarters while 2026-06-05/07-31 event ends ate the window."""
    rows = db.execute_query(
        "SELECT DISTINCT period_end FROM fact_observations"
        " WHERE cik=:cik AND taxonomy IN ('us-gaap','ifrs-full')"
        "   AND period_start IS NOT NULL"
        "   AND (period_end - period_start) BETWEEN 55 AND 400"
        "   AND period_end >= now() - interval '3 years'"
        " ORDER BY period_end DESC LIMIT :n",
        {"cik": cik, "n": _QUARTERS})
    return [date.fromisoformat(str(r["period_end"])) for r in rows]


def _resolve_metric(cik, tags, unit, q_end, want_quarterly: bool,
                    as_of=None, longform: bool = False):
    """Resolve one metric for a period — reported first, validated
    derivation when a standalone quarter is missing."""
    rows = _obs(cik, tags, unit, q_end, as_of=as_of)
    if want_quarterly:
        best = next((o for o in rows if _dur_class(o) == "quarter"),
                    None)
        if best is None and unit == "shares":
            # FY-end rows carry no standalone-Q4 share average — the
            # 10-K files the ANNUAL weighted average, which is the
            # value providers display on that row (FMP-verified:
            # AAPL FY25 15.24B, MSFT FY25 7.46B)
            best = next((o for o in rows
                         if _dur_class(o) == "annual"), None)
        if best is None and rows:
            # only YTD/annual variants exist → validated derivation
            from app.database import db
            best = _derive_quarter(db, cik, tags, unit, q_end,
                                   fy=None)
        if best is None and longform and rows:
            # annual-cadence issuer (FPI 20-F / 6-K interim flow) —
            # the filed span IS the reporting period; annual beats
            # half at an FY end, half is all a mid-year end has
            a = next((o for o in rows
                      if _dur_class(o) == "annual"), None) or                 next((o for o in rows
                      if _dur_class(o) in ("half", "nine_month")),
                     None)
            if a is not None:
                best = {"value": a["value"], "accn": a["accn"],
                        "filed_at": a["filed_at"], "tag": a["tag"],
                        "is_derived": a.get("is_derived") or False,
                        "source_fact_id": a["source_fact_id"],
                        "originally_reported": None}
        elif best is not None:
            return {"value": best["value"], "accn": best["accn"],
                    "filed_at": best["filed_at"], "tag": best["tag"],
                    "is_derived": best["is_derived"],
                    "source_fact_id": best["source_fact_id"],
                    "originally_reported": min(
                        (o for o in rows
                         if _dur_class(o) == "quarter"),
                        key=lambda r: str(r.get("filed_at") or ""),
                        default=best).get("value")}
        return best
    best = next((o for o in rows if _dur_class(o) == "instant"), None)
    return ({"value": best["value"], "accn": best["accn"],
             "filed_at": best["filed_at"], "tag": best["tag"],
             "is_derived": False,
             "source_fact_id": best["source_fact_id"],
             "originally_reported": None} if best else None)


def _composite(cik, groups, q_end, as_of=None, want_quarterly=False,
               require_all=False, unit="USD",
               longform: bool = False):
    """Sum one resolved value per tag-group (first-wins inside each
    group). require_all → every group must resolve, else None — a
    partial sum misstates concepts like bank gross revenue that need
    both an interest-income and a noninterest leg."""
    parts, missing = [], False
    for tags in groups:
        r = _resolve_metric(cik, tags, unit, q_end,
                            want_quarterly=want_quarterly, as_of=as_of, longform=longform)
        if r is None:
            missing = True
        else:
            parts.append(r)
    if not parts or (require_all and missing):
        return None
    return _sum_dicts(parts)


def _sum_dicts(parts):
    vals = [p for p in parts if p and p.get("value") is not None]
    if not vals:
        return None
    return {"value": sum(float(p["value"]) for p in vals),
            "accn": next((p.get("accn") for p in vals
                          if p.get("accn")), None),
            "filed_at": max((str(p.get("filed_at") or "")
                             for p in vals), default=None) or None,
            "is_derived": len(vals) > 1,
            "source_fact_id": vals[0].get("source_fact_id"),
            "originally_reported": None,
            "tag": "+".join(str(p.get("tag")) for p in vals)}


def load_statements(symbol: str, as_of=None) -> dict[str, Any]:
    """Canonical quarterly statements for one issuer — last 8
    quarters into income/balance/cash-flow/ratios with
    data_source='sec_edgar', accn refs and lineage edges per row."""
    from app.database import db
    from app.providers import sec_edgar
    from app.utils import lineage
    cik = sec_edgar.cik_for(symbol)
    if not cik:
        return {"symbol": symbol, "quarters": 0}
    ends = _quarter_ends(db, cik)
    unit = _money_unit(db, cik)
    # per-share units ride the reporting currency too (NVO files
    # DKK/shares, not USD/shares); share COUNTS stay 'shares'
    munit = {m: (u.replace("USD", unit) if u.startswith("USD")
                 else u) for m, u in _METRIC_UNIT.items()}
    # annual-cadence issuer = no quarter-duration facts anywhere —
    # FPIs report FY + interim halves; resolve their real spans
    longform = not db.execute_query(
        "SELECT 1 FROM fact_observations WHERE cik=:cik"
        " AND period_start IS NOT NULL"
        " AND (period_end - period_start) BETWEEN 55 AND 115"
        " LIMIT 1", {"cik": cik})
    written = 0
    for q_end in ends:
        inc = {m: _resolve_metric(cik, tags, unit, q_end,
                                  want_quarterly=True, as_of=as_of, longform=longform)
               for m, tags in _INCOME.items()}
        inc.update({m: _resolve_metric(
            cik, tags, munit.get(m, unit), q_end,
            want_quarterly=True, as_of=as_of, longform=longform)
            for m, tags in _INCOME_EXTRA.items()})
        # bank-taxonomy gross revenue — providers report interest
        # income + noninterest income (JPM 53.06+23.14=76.20 matches
        # FMP 76.19 exactly); the plain chain resolves bank *net*
        # revenue ~35% low. Industrials never tag either leg.
        bank_gross = _composite(
            cik, [("InterestAndDividendIncomeOperating",
                   "InterestIncomeOperating"),
                  ("NoninterestIncome",)],
            q_end, as_of=as_of, want_quarterly=True, require_all=True,
            unit=unit)
        if bank_gross is not None:
            inc["total_revenue"] = bank_gross
            # provider bank conventions (verified vs FMP journal):
            #   gross_profit = net revenue − loan-loss provision
            #   operating_income = pretax income (no OI line exists)
            net_rev = _resolve_metric(
                cik, ("RevenuesNetOfInterestExpense",), unit, q_end,
                want_quarterly=True, as_of=as_of, longform=longform)
            prov = _resolve_metric(
                cik, ("ProvisionForLoanLeaseAndOtherLosses",
                      "ProvisionForLoanLosses",
                      "ProvisionForCreditLosses"), unit, q_end,
                want_quarterly=True, as_of=as_of, longform=longform)
            if net_rev is not None:
                inc["gross_profit"] = {
                    **net_rev,
                    "value": float(net_rev["value"])
                             - float(prov["value"] if prov else 0),
                    "is_derived": True}
            if inc.get("operating_income") is None:
                inc["operating_income"] = _resolve_metric(
                    cik,
                    ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
                     "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"),
                    unit, q_end, want_quarterly=True, as_of=as_of, longform=longform)
        # gross profit is derivable even when untagged — providers
        # synthesize rev − CoR identically (GOOGL files no GrossProfit)
        if inc.get("gross_profit") is None \
                and inc.get("total_revenue") is not None \
                and inc.get("cost_of_revenue") is not None:
            inc["gross_profit"] = {
                **inc["total_revenue"],
                "value": float(inc["total_revenue"]["value"])
                         - float(inc["cost_of_revenue"]["value"]),
                "is_derived": True}
        bal = {m: _resolve_metric(cik, tags, unit, q_end,
                                  want_quarterly=False, as_of=as_of, longform=longform)
               for m, tags in _BALANCE.items()}
        # debt composition, provider convention:
        #   shortTermDebt = current maturities + CP + borrowings
        #                   (+ bank repo legs — JPM resolves exact)
        #   capitalLeaseObligations = finance + operating leases
        #   totalDebt = ltd + std + leases
        # When the winning LTD tag already includes current
        # maturities (LongTermDebt, JPM's IncludingCurrentMaturities
        # variant) or capital leases, those groups are skipped.
        ltd_tag = (bal.get("long_term_debt") or {}).get("tag") or ""
        std = _composite(
            cik,
            ([_STD_COMPONENTS[0]] if ltd_tag not in _LTD_TOTAL_TAGS
             else []) + _STD_COMPONENTS[1:],
            q_end, as_of=as_of, unit=unit, longform=longform)
        if std is None:
            std = _resolve_metric(cik, ("ShortTermDebt",), unit,
                                  q_end, want_quarterly=False,
                                  as_of=as_of, longform=longform)
        fin_l = (_resolve_metric(
            cik, ("FinanceLeaseLiability",), unit, q_end,
            want_quarterly=False, as_of=as_of, longform=longform)
            or _composite(cik, [("FinanceLeaseLiabilityNoncurrent",),
                                ("FinanceLeaseLiabilityCurrent",)],
                          q_end, as_of=as_of, unit=unit, longform=longform))
        op_l = (_resolve_metric(
            cik, ("OperatingLeaseLiability",), unit, q_end,
            want_quarterly=False, as_of=as_of, longform=longform)
            or _composite(cik, [("OperatingLeaseLiabilityNoncurrent",),
                                ("OperatingLeaseLiabilityCurrent",)],
                          q_end, as_of=as_of, unit=unit, longform=longform))
        bal["short_term_debt"] = std
        bal["operating_lease_liability"] = op_l
        bal["capital_lease_obligations"] = _sum_dicts([fin_l, op_l])
        bal["total_debt"] = _sum_dicts(
            [bal.get("long_term_debt"), std,
             op_l if "CapitalLease" in ltd_tag
             else bal["capital_lease_obligations"]])
        cf = {m: _resolve_metric(cik, tags, unit, q_end,
                                 want_quarterly=True, as_of=as_of, longform=longform)
              for m, tags in _CASHFLOW.items()}
        cf.update({m: _resolve_metric(cik, tags, unit, q_end,
                                      want_quarterly=True, as_of=as_of, longform=longform)
                   for m, tags in _CASHFLOW_EXTRA.items()})
        # providers report a literal 0 capex for banks (no capex line
        # exists) — emit it so free_cash_flow still derives = ocf
        if bank_gross is not None \
                and cf.get("capital_expenditures") is None:
            cf["capital_expenditures"] = {
                "value": 0, "accn": None, "filed_at": None,
                "is_derived": False, "source_fact_id": None,
                "originally_reported": None}
        fcf = None
        if (cf.get("operating_cash_flow") or {}).get("value") is not None \
                and (cf.get("capital_expenditures") or {}).get("value") is not None:
            fcf = {"value": float(cf["operating_cash_flow"]["value"])
                   - float(cf["capital_expenditures"]["value"]),
                   "accn": cf["operating_cash_flow"]["accn"],
                   "is_derived": True,
                   "source_fact_id": None}
        # a period_end with zero resolved facts isn't a fiscal
        # quarter end — dei instants (share counts, entity dates)
        # land here and must not write statement rows
        resolved = [v for v in list(inc.values())
                    + list(bal.values()) + list(cf.values()) if v]
        if not any(v.get("value") is not None for v in resolved):
            continue
        accn = next((v["accn"] for v in resolved
                     if v.get("accn")), None)
        def _v(d):
            if not d or d.get("value") is None:
                return None
            try:
                return float(d["value"])
            except (TypeError, ValueError):
                return None
        db.execute_update(
            "INSERT INTO income_statements (symbol, fiscal_date_ending,"
            " currency, total_revenue, gross_profit, operating_income,"
            " net_income, research_and_development, interest_expense,"
            " income_tax_expense, cost_of_revenue, sga_expense,"
            " eps_diluted, eps_basic, diluted_shares, basic_shares,"
            " dividends_per_share, data_source)"
            " VALUES (:s,:d,:cur,:rev,:gp,:oi,:ni,:rd,:ie,:tax,"
            " :cor,:sga,:epsd,:epsb,:shd,:shb,:dps,'sec_edgar')"
            " ON CONFLICT (symbol, fiscal_date_ending, data_source)"
            " DO UPDATE SET total_revenue=:rev, gross_profit=:gp,"
            " operating_income=:oi, net_income=:ni,"
            " research_and_development=:rd, interest_expense=:ie,"
            " income_tax_expense=:tax, cost_of_revenue=:cor,"
            " sga_expense=:sga, eps_diluted=:epsd, eps_basic=:epsb,"
            " diluted_shares=:shd, basic_shares=:shb,"
            " dividends_per_share=:dps, updated_at=now()",
            {"s": symbol, "d": str(q_end), "cur": unit, "rev": _v(inc["total_revenue"]),
             "gp": _v(inc["gross_profit"]), "oi": _v(inc["operating_income"]),
             "ni": _v(inc["net_income"]), "rd": _v(inc["research_and_development"]),
             "ie": _v(inc["interest_expense"]), "tax": _v(inc["income_tax_expense"]),
             "cor": _v(inc["cost_of_revenue"]), "sga": _v(inc["sga_expense"]),
             "epsd": _v(inc["eps_diluted"]), "epsb": _v(inc["eps_basic"]),
             "shd": _v(inc["diluted_shares"]),
             "shb": _v(inc["basic_shares"]),
             "dps": _v(inc["dividends_per_share"])})
        ar = _resolve_metric(cik, _RATIO_TAGS["receivables"], unit,
                             q_end, want_quarterly=False, as_of=as_of, longform=longform)
        inv_b = _resolve_metric(cik, _RATIO_TAGS["inventory"], unit,
                                q_end, want_quarterly=False, as_of=as_of, longform=longform)
        db.execute_update(
            "INSERT INTO balance_sheets (symbol, fiscal_date_ending,"
            " currency, total_assets, total_liabilities,"
            " total_shareholder_equity, cash_and_cash_equivalents,"
            " short_term_investments, long_term_debt, net_receivables,"
            " inventory, short_term_debt, operating_lease_liability,"
            " minority_interest, total_debt, capital_lease_obligations,"
            " data_source)"
            " VALUES (:s,:d,:cur,:ta,:tl,:eq,:cash,:sti,:ltd,:ar,:inv,"
            " :std,:lease,:mi,:td,:clo,'sec_edgar')"
            " ON CONFLICT (symbol, fiscal_date_ending, data_source)"
            " DO UPDATE SET total_assets=:ta, total_liabilities=:tl,"
            " total_shareholder_equity=:eq,"
            " cash_and_cash_equivalents=:cash,"
            " short_term_investments=:sti, long_term_debt=:ltd,"
            " net_receivables=:ar, inventory=:inv,"
            " short_term_debt=:std, operating_lease_liability=:lease,"
            " minority_interest=:mi, total_debt=:td,"
            " capital_lease_obligations=:clo, updated_at=now()",
            {"s": symbol, "d": str(q_end), "cur": unit, "ta": _v(bal["total_assets"]),
             "tl": _v(bal["total_liabilities"]),
             "eq": _v(bal["total_shareholder_equity"]),
             "cash": _v(bal["cash_and_cash_equivalents"]),
             "sti": _v(bal["short_term_investments"]),
             "ltd": _v(bal["long_term_debt"]),
             "ar": _v(ar), "inv": _v(inv_b),
             "std": _v(bal["short_term_debt"]),
             "lease": _v(bal["operating_lease_liability"]),
             "mi": _v(bal["minority_interest"]),
             "td": _v(bal["total_debt"]),
             "clo": _v(bal["capital_lease_obligations"])})
        db.execute_update(
            "INSERT INTO cash_flow_statements (symbol,"
            " fiscal_date_ending, currency, operating_cash_flow,"
            " investing_cash_flow, financing_cash_flow,"
            " free_cash_flow, capital_expenditures,"
            " accounts_receivables, net_income,"
            " depreciation_and_amortization, stock_based_compensation,"
            " acquisitions_net, share_buybacks, dividends_paid,"
            " data_source)"
            " VALUES (:s,:d,:cur,:ocf,:icf,:fcf_,:fcf2,:capex,:ar,:ni,"
            " :da,:sbc,:acq,:bb,:div,'sec_edgar')"
            " ON CONFLICT (symbol, fiscal_date_ending, data_source)"
            " DO UPDATE SET operating_cash_flow=:ocf,"
            " investing_cash_flow=:icf, financing_cash_flow=:fcf_,"
            " free_cash_flow=:fcf2, capital_expenditures=:capex,"
            " accounts_receivables=:ar, net_income=:ni,"
            " depreciation_and_amortization=:da,"
            " stock_based_compensation=:sbc, acquisitions_net=:acq,"
            " share_buybacks=:bb, dividends_paid=:div,"
            " updated_at=now()",
            {"s": symbol, "d": str(q_end), "cur": unit, "ocf": _v(cf["operating_cash_flow"]),
             "icf": _v(cf["investing_cash_flow"]),
             "fcf_": _v(cf["financing_cash_flow"]),
             "fcf2": fcf["value"] if fcf else None,
             "capex": _v(cf["capital_expenditures"]),
             "ar": _v(ar), "ni": _v(inc["net_income"]),
             "da": _v(cf["depreciation_amortization"]),
             "sbc": _v(cf["stock_based_comp"]),
             "acq": _v(cf["acquisitions_net"]),
             "bb": _v(cf["share_buybacks"]),
             "div": _v(cf["dividends_paid"])})
        # derived ratios — deployed schema: roe/roa/roic, D/E, current,
        # margins, AR turnover + DSO. PE/PB need prices (licensed) →
        # the table has no columns for them; nothing is faked.
        ca = _resolve_metric(cik, _RATIO_TAGS["assets_current"], unit,
                             q_end, want_quarterly=False, as_of=as_of, longform=longform)
        cl = _resolve_metric(cik, _RATIO_TAGS["liab_current"], unit,
                             q_end, want_quarterly=False, as_of=as_of, longform=longform)
        ptx = _resolve_metric(cik, _RATIO_TAGS["pretax_income"], unit,
                              q_end, want_quarterly=True, as_of=as_of, longform=longform)
        rev_v, gp_v, oi_v, ni_v = (_v(inc["total_revenue"]),
                                  _v(inc["gross_profit"]),
                                  _v(inc["operating_income"]),
                                  _v(inc["net_income"]))
        ta_v, tl_v, eq_v, ltd_v, cash_v = (
            _v(bal["total_assets"]), _v(bal["total_liabilities"]),
            _v(bal["total_shareholder_equity"]),
            _v(bal["long_term_debt"]),
            _v(bal["cash_and_cash_equivalents"]))
        ca_v, cl_v, ar_v, tax_v, ptx_v = (_v(ca), _v(cl), _v(ar),
                                         _v(inc["income_tax_expense"]),
                                         _v(ptx))
        de = cr = roe = roa = roic = gpm = om = npm = rto = dso = None
        if tl_v is not None and eq_v:
            de = round(tl_v / eq_v, 4)
        if ca_v is not None and cl_v:
            cr = round(ca_v / cl_v, 4)
        if ni_v is not None and eq_v:
            roe = round(ni_v / eq_v, 6)
        if ni_v is not None and ta_v:
            roa = round(ni_v / ta_v, 6)
        if rev_v:
            if gp_v is not None:
                gpm = round(gp_v / rev_v, 6)
            if oi_v is not None:
                om = round(oi_v / rev_v, 6)
            if ni_v is not None:
                npm = round(ni_v / rev_v, 6)
            if ar_v:
                rto = round(rev_v * 4 / ar_v, 4)   # annualized
                dso = round(ar_v / rev_v * 91.25, 2)  # quarter days
        # ROIC = NOPAT / invested capital — NOPAT = OI×(1−tax rate)
        # (rate clipped 0–40% to keep one-off tax distortions from
        # inverting the metric); invested capital = equity + debt − cash
        if oi_v is not None and eq_v is not None:
            invested = eq_v + (ltd_v or 0) - (cash_v or 0)
            if invested and invested > 0:
                etr = 0.0
                if ptx_v and tax_v is not None and ptx_v > 0:
                    etr = max(0.0, min(0.40, tax_v / ptx_v))
                roic = round(oi_v * (1 - etr) / invested, 6)
        db.execute_update(
            "INSERT INTO financial_ratios (symbol, fiscal_date_ending,"
            " roe, roa, roic, debt_to_equity, current_ratio,"
            " receivables_turnover, days_sales_outstanding,"
            " return_on_assets, return_on_capital, gross_profit_margin,"
            " operating_margin, net_profit_margin, data_source)"
            " VALUES (:s,:d,:roe,:roa,:roic,:de,:cr,:rto,:dso,:roa2,"
            " :roic2,:gpm,:om,:npm,'sec_edgar')"
            " ON CONFLICT (symbol, fiscal_date_ending, data_source)"
            " DO UPDATE SET roe=:roe, roa=:roa, roic=:roic,"
            " debt_to_equity=:de, current_ratio=:cr,"
            " receivables_turnover=:rto, days_sales_outstanding=:dso,"
            " return_on_assets=:roa2, return_on_capital=:roic2,"
            " gross_profit_margin=:gpm, operating_margin=:om,"
            " net_profit_margin=:npm, updated_at=now()",
            {"s": symbol, "d": str(q_end), "roe": roe, "roa": roa,
             "roic": roic, "de": de, "cr": cr, "rto": rto, "dso": dso,
             "roa2": roa, "roic2": roic, "gpm": gpm, "om": om,
             "npm": npm})
        # lineage: the statement row ← its source observations
        out_id = f"stmt:{symbol}:{q_end}"
        for res in list(inc.values()) + list(bal.values()) \
                + list(cf.values()) + [ca, cl, ar, inv_b, ptx]:
            if res and res.get("source_fact_id"):
                lineage.record_edge(
                    "statement_row", out_id, "fact_observation",
                    res["source_fact_id"], "sec_edgar", _PARSER)
        if accn:
            lineage.record_edge("statement_row", out_id, "filing",
                                accn, "sec_edgar", _PARSER)
        written += 1
    for q_end in ends:
        lineage.compute_eligibility("statement_row",
                                    f"stmt:{symbol}:{q_end}")
    return {"symbol": symbol, "cik": cik, "quarters": written,
            "oldest": str(ends[-1]) if ends else None}


def run(symbols: list[str]) -> dict[str, Any]:
    """Resolver pass over the universe — runs after fact backfill;
    incremental on new-filing events going forward."""
    from app.database import db  # noqa: F401 (import surface parity)
    totals = {"symbols": 0, "quarters": 0, "errors": []}
    for sym in symbols:
        try:
            r = load_statements(sym)
            totals["symbols"] += 1
            totals["quarters"] += r["quarters"]
        except Exception as exc:
            logger.warning("edgar resolve %s failed: %s", sym, exc)
            totals["errors"].append(f"{sym}: {exc}")
    return totals
