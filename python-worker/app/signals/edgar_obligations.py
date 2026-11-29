"""Expected filing obligations — the pending-flag ledger.

Predicts *legal* filing obligations from a filer's own history
(fiscal-year-end + quarter-end pattern detected in edgar_filings)
plus the Reg S-X deadline matrix, then reconciles obligations
against actual filings. Earnings announcement dates are deliberately
NOT used: they are estimates, not legal deadlines.

Deadline matrix (days after period end, then rolled forward to the
next business day):
    10-K: large-accelerated 60 | accelerated 75 | non-accelerated 90
    10-Q: large/accelerated 40 | non-accelerated 45
    20-F / 40-F (foreign private issuers): 4 months (~120d)
Unknown filer status -> conservative longest deadline, confidence low.

Edge cases handled: no Q4 10-Q (the 10-K covers it), FPIs exempt
from quarterly obligations, Form 12b-25 (NT filings) extend the due
date (+15d annual, +5d quarterly), amendments match the base form's
obligation, newly-public filers only get forward obligations.
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Any, Optional

# quarters of history the ledger mirrors (matches the ~1yr data window)
_HISTORY_PERIODS = int(os.getenv("MP_EDGAR_OBLIGATION_HISTORY", "5"))
_FORWARD_PERIODS = 4                      # obligations generated ahead
_RULE_VERSION = 1

_DEADLINES = {
    "10-K": {"large-accelerated": 60, "accelerated": 75,
             "non-accelerated": 90, "unknown": 90},
    "10-Q": {"large-accelerated": 40, "accelerated": 40,
             "non-accelerated": 45, "unknown": 45},
    "20-F": {"unknown": 120},
    "40-F": {"unknown": 120},
}
_NT_BASE = {"NT 10-K": "10-K", "NT 10-Q": "10-Q",
            "NT 20-F": "20-F", "NT 40-F": "40-F", "12b-25": None}
_NT_EXTENSION = {"10-K": 15, "20-F": 15, "40-F": 15, "10-Q": 5}
_PERIODIC = ("10-K", "10-Q", "20-F", "40-F")
_ANNUAL = ("10-K", "20-F", "40-F")


def _biz_day(d: date) -> date:
    """Weekend -> next Monday. Federal-holiday awareness is left to
    the confidence flag — a deadline one business day early only
    makes 'overdue' marginally eager on ~10 days a year."""
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def _due(period_end: date, form: str, filer_status: str) -> date:
    days = _DEADLINES[form].get(filer_status) or _DEADLINES[form]["unknown"]
    return _biz_day(period_end + timedelta(days=days))


def _roll_months(d: date, months: int) -> date:
    """Add `months` months keeping day-of-month where legal."""
    y, m = d.year + (d.month - 1 + months) // 12, (d.month - 1 + months) % 12 + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m, day)
        except ValueError:
            continue
    return date(y, m, 28)


def detect_profile(rows: list[dict]) -> dict:
    """Infer the filer's calendar from observed periodic filings.
    rows: edgar_filings rows (form, report_period, is_amendment)."""
    per = [r for r in rows
           if r["form"] in _PERIODIC and r.get("report_period")
           and not r.get("is_amendment")]
    annuals = [r for r in per if r["form"] in _ANNUAL]
    quarters = [r for r in per if r["form"] == "10-Q"]
    is_fpi = bool([r for r in per if r["form"] in ("20-F", "40-F")]
                  ) and not any(r["form"] == "10-K" for r in per)
    fye = None
    if annuals:
        rps = sorted(r["report_period"] for r in annuals)
        fye = rps[-1]                       # latest FY end (month-day)
    # quarter-ends cluster by MONTH — "last Sunday" filers drift a few
    # days year to year (NVDA: Jul-26/27/28); one mmdd per month wins
    q_by_month: dict[str, str] = {}
    for r in sorted(quarters, key=lambda x: x["report_period"]):
        q_by_month[r["report_period"][5:7]] = r["report_period"]
    q_ends = sorted({v[5:] for v in q_by_month.values()})
    return {
        "is_fpi": is_fpi,
        "fye_mmdd": fye[5:] if fye else None,
        "quarter_mmdds": q_ends,
        "last_period": max(r["report_period"] for r in per) if per else None,
        "history": len(per),
        "annual_form": ("40-F" if any(r["form"] == "40-F" for r in per)
                        else "20-F" if is_fpi else "10-K"),
    }


def _expected_periods(profile: dict) -> list[tuple[date, str]]:
    """(period_end, form) pairs — recent history + forward roll.
    No Q4 10-Q: an FYE month-day maps to the annual form. FPIs get
    annual obligations only."""
    last = profile["last_period"]
    if not last:
        return []
    if isinstance(last, str):
        last = date.fromisoformat(last)
    fye = profile["fye_mmdd"]
    if not fye and profile["quarter_mmdds"]:
        # never seen an annual — assume Dec-31 rather than invent a
        # pattern; confidence flag already reflects the shallow history
        fye = "12-31"
    if not fye:
        return []
    # generate period ends from the OBSERVED month-day cycle — date
    # arithmetic loses month-ends (Sep-30 + 3mo = Dec-30, not Dec-31)
    cycle = sorted(set(profile["quarter_mmdds"] + [fye]))
    future: list[date] = []
    for y in range(last.year, last.year + 3):
        for mmdd in cycle:
            m, d = int(mmdd[:2]), int(mmdd[3:])
            try:
                pe = date(y, m, d)
            except ValueError:
                continue
            if pe > last:
                future.append(pe)
    seen = set(sorted(future)[:_FORWARD_PERIODS])
    # history: period_ends observed in filings land as obligations too,
    # so reconcile() marks them filed and the ledger reads truthfully
    out: list[tuple[date, str]] = []
    for pe in sorted(seen | set(profile.get("hist_ends", []))):
        mmdd = f"{pe.month:02d}-{pe.day:02d}"
        is_fye = mmdd == fye
        if profile["is_fpi"]:
            if not is_fye:
                continue                    # FPIs: no quarterly obligation
            out.append((pe, profile["annual_form"]))
        else:
            out.append((pe, "10-K" if is_fye else "10-Q"))
    return out


def rebuild_for_symbol(db, symbol: str, cik: str) -> dict[str, Any]:
    """Generate/refresh obligation rows for one issuer from its own
    filing history. Never clobbers a filed/exempt obligation."""
    rows = db.execute_query(
        "SELECT form, report_period::text AS report_period,"
        " is_amendment FROM edgar_filings"
        " WHERE cik = :cik AND (form IN ('10-K','10-Q','20-F','40-F')"
        "   OR form LIKE 'NT %' OR form = '12b-25')"
        " ORDER BY report_period",
        {"cik": cik}) or []
    profile = detect_profile(rows)
    profile["hist_ends"] = [
        date.fromisoformat(r["report_period"])
        for r in rows if r["form"] in _PERIODIC and r["report_period"]
        and not r["is_amendment"]
    ][-_HISTORY_PERIODS:]
    filer = "unknown"
    conf = "high" if profile["history"] >= 4 else (
        "medium" if profile["history"] >= 2 else "low")
    created = kept = 0
    pairs = _expected_periods(profile)
    prev_end: Optional[date] = None
    for period_end, form in pairs:
        due = _due(period_end, form, filer)
        db.execute_update(
            "INSERT INTO expected_filing_obligations"
            " (symbol, cik, form_type, period_start, period_end,"
            "  expected_due_date, filer_status, calculation_method,"
            "  confidence, status)"
            " VALUES (:s,:cik,:f,:ps,:pe,:due,:fs,'period-end+deadline',"
            "         :conf,'expected')"
            " ON CONFLICT (cik, form_type, period_end) DO NOTHING",
            {"s": symbol, "cik": cik, "f": form,
             "ps": prev_end + timedelta(days=1) if prev_end else None,
             "pe": period_end, "due": due, "fs": filer, "conf": conf})
        created += 1
        prev_end = period_end
    # superseded patterns — stale past-period expectations that no
    # longer fit the detected cycle (FYE change, mmdd drift) become
    # 'exempt', never silently deleted
    keep = [pe for pe, _ in pairs]
    if keep:
        db.execute_update(
            "UPDATE expected_filing_obligations SET status='exempt',"
            " note='pattern superseded', updated_at=now()"
            " WHERE cik=:cik AND status IN ('expected','overdue')"
            "   AND period_end < :today"
            "   AND period_end <> ALL(:keep)",
            {"cik": cik, "today": date.today(), "keep": keep})
    return {"symbol": symbol, "cik": cik, "fpi": profile["is_fpi"],
            "fye": profile["fye_mmdd"], "obligations": created,
            "confidence": conf}


def reconcile(db, cik: Optional[str] = None) -> dict[str, int]:
    """Match real filings to open obligations; extend on 12b-25;
    flag overdue. Returns transition counts."""
    scope = "AND o.cik = :cik" if cik else ""
    params = {"cik": cik} if cik else {}
    # file obligations against the nearest matching filing — report
    # periods drift a few days year to year ("last Sunday" filers),
    # so match within ±10 days, closest wins
    filed = db.execute_update(
        "UPDATE expected_filing_obligations o"
        " SET status='filed', accession_number=sub.accn,"
        "     filed_date=sub.fdate,"
        "     note=CASE WHEN sub.form LIKE '%/A' THEN 'amended: '"
        "              || sub.form ELSE o.note END,"
        "     updated_at=now()"
        " FROM (SELECT DISTINCT ON (o.id) o.id AS oid,"
        "        f.accession_number AS accn,"
        "        f.filing_date::date AS fdate, f.form"
        "   FROM expected_filing_obligations o"
        "   JOIN edgar_filings f ON f.cik = o.cik"
        "     AND regexp_replace(f.form, '/A$', '') = o.form_type"
        "     AND abs(f.report_period::date - o.period_end) <= 10"
        "   WHERE o.status IN ('expected','overdue') " + scope +
        "   ORDER BY o.id, abs(f.report_period::date - o.period_end),"
        "            f.filing_date NULLS LAST) sub"
        " WHERE o.id = sub.oid",
        params)
    # 12b-25 / NT forms: extend the due date, keep status expected
    nt_rows = db.execute_query(
        "SELECT f.cik, f.report_period::date AS rp,"
        "   regexp_replace(f.form, '^NT ', '') AS base,"
        "   f.filing_date::date AS nt_date"
        " FROM edgar_filings f WHERE (f.form LIKE 'NT %'"
        "   OR f.form = '12b-25')" + (" AND f.cik = :cik" if cik else ""),
        params) or []
    extended = 0
    for nt in nt_rows:
        base = nt["base"]
        if base not in _NT_EXTENSION:
            continue
        ext = _NT_EXTENSION[base]
        n = db.execute_update(
            "UPDATE expected_filing_obligations SET"
            " expected_due_date = :due, calculation_method="
            " 'extension-12b25', note = '12b-25 extension granted',"
            " updated_at = now()"
            " WHERE cik = :cik AND form_type = :f"
            "   AND abs(period_end - :pe) <= 10 AND status = 'expected'",
            {"cik": nt["cik"], "f": base, "pe": nt["rp"],
             "due": _biz_day(nt["rp"] + timedelta(days=
                 _DEADLINES[base]["unknown"] + ext))})
        extended += n or 0
    # overdue flagging + check bookkeeping
    db.execute_update(
        "UPDATE expected_filing_obligations SET status='overdue',"
        " last_checked_at=now(), updated_at=now()"
        " WHERE status='expected' AND expected_due_date < current_date"
        + scope, params)
    overdue = db.execute_query(
        "SELECT count(*) AS n FROM expected_filing_obligations"
        " WHERE status='overdue'" + (" AND cik=:cik" if cik else ""),
        params)[0]["n"]
    db.execute_update(
        "UPDATE expected_filing_obligations SET last_checked_at=now(),"
        " attempts = attempts + 1 WHERE status IN ('expected','overdue')"
        + scope, params)
    return {"filed": filed or 0, "extended": extended,
            "overdue_open": overdue}


def run(symbols: list[str]) -> dict[str, Any]:
    """Job body — rebuild + reconcile over a symbol set. Callers run
    the submissions scan first so edgar_filings is fresh."""
    from app.database import db
    gen = [rebuild_for_symbol(db, s, c) for s, c in _ciks(db, symbols)]
    rec = reconcile(db)
    open_rows = db.execute_query(
        "SELECT status, count(*) AS n FROM expected_filing_obligations"
        " GROUP BY status") or []
    return {"rebuilt": len(gen), "fpi": sum(1 for g in gen if g["fpi"]),
            "obligations": sum(g["obligations"] for g in gen),
            "reconcile": rec,
            "ledger": {r["status"]: r["n"] for r in open_rows}}


def _ciks(db, symbols: list[str]) -> list[tuple[str, str]]:
    rows = db.execute_query(
        "SELECT symbol, cik FROM edgar_ingest_state"
        " WHERE symbol = ANY(:syms) AND cik IS NOT NULL",
        {"syms": symbols}) or []
    got = {r["symbol"]: r["cik"] for r in rows}
    return [(s, got[s]) for s in symbols if s in got]


def status_rows(db, symbols: Optional[list[str]]) -> list[dict]:
    """Ledger read for the API — newest periods first per symbol.
    symbols=None returns the whole ledger (open-role view)."""
    where = " WHERE symbol = ANY(:syms)" if symbols else ""
    return db.execute_query(
        "SELECT symbol, form_type, period_end::text AS period_end,"
        " expected_due_date::text AS expected_due_date, status,"
        " accession_number, filed_date::text AS filed_date,"
        " filer_status, confidence, calculation_method"
        " FROM expected_filing_obligations" + where +
        " ORDER BY symbol, period_end DESC" +
        ("" if symbols else " LIMIT 2000"),
        {"syms": symbols} if symbols else {}) or []
