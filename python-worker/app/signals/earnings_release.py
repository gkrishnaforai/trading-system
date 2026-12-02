"""Earnings-release extraction — filings index → doc_extract.

The edgar_filings spine already carries every issuer's filing index
(the scan job refreshes it): domestic issuers' 8-K item 2.02 press
releases AND foreign private issuers' 6-Ks (FPIs never file 8-Ks —
their earnings releases arrive as 6-K EX-99 exhibits, anchored here
to known earnings dates ±3d). Live EDGAR covers only what the spine
doesn't: unscanned symbols and backfills deeper than the scan
lookback.

Document text comes through edgar_documents — the bronze cache — so
re-extraction never re-hits EDGAR. Deduped on accession number —
each release is analyzed exactly once. LLM spend is bounded: only
tracked symbols, only new filings, max 3 releases per symbol per run.
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def release_candidates(symbol: str, days: int = 120,
                       max_filings: int = 3) -> list[dict]:
    """Spine-first earnings-release candidates —
    [{accession, filed, form, primary_document, report_period,
      text?, url?}].

    8-K item 2.02 rows for domestics; 6-K rows anchored to known
    earnings dates for FPIs. Live EDGAR is consulted only when the
    spine can't cover the window (unscanned symbol, or a backfill
    deeper than the scan lookback) — its results carry text/url and
    still warm the doc cache in run()."""
    from datetime import date, timedelta
    from app.database import db
    from app.providers import sec_edgar

    cik = sec_edgar.cik_for(symbol)
    if not cik:
        return []
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    rows = db.execute_query(
        "SELECT accession_number, filing_date, report_period,"
        " primary_document, form FROM edgar_filings"
        " WHERE cik = :c AND form = '8-K'"
        "   AND COALESCE(items,'') ILIKE '%2.02%'"
        "   AND filing_date >= :d",
        {"c": cik, "d": cutoff})
    # FPI path: 6-Ks carry no item codes — anchor to a known earnings
    # date within ±3 days instead of guessing from descriptions
    rows += db.execute_query(
        "SELECT f.accession_number, f.filing_date, f.report_period,"
        " f.primary_document, f.form FROM edgar_filings f"
        " WHERE f.cik = :c AND f.form = '6-K'"
        "   AND f.filing_date >= :d"
        "   AND EXISTS ("
        "     SELECT 1 FROM ("
        "       SELECT earnings_date FROM earnings_calendar"
        "        WHERE symbol = :s"
        "       UNION SELECT earnings_date FROM earnings_data"
        "        WHERE stock_symbol = :s) ed"
        "     WHERE abs(f.filing_date::date - ed.earnings_date::date)"
        "           <= 3)",
        {"c": cik, "d": cutoff, "s": symbol.upper()})
    cands = [{"accession": r["accession_number"],
              "filed": str(r["filing_date"]),
              "form": r["form"],
              "primary_document": r.get("primary_document"),
              "report_period": (str(r["report_period"])
                                if r.get("report_period") else None)}
             for r in rows]
    # spine coverage: min filing_date over ALL forms bounds what the
    # scan actually loaded — anything older needs the live path
    cov = db.execute_query(
        "SELECT min(filing_date) AS m FROM edgar_filings"
        " WHERE cik = :c", {"c": cik})
    spine_min = str(cov[0]["m"]) if cov and cov[0]["m"] else None
    if not cands or not spine_min or spine_min > cutoff:
        try:
            live = sec_edgar.recent_8k_releases(
                symbol, days=days, max_filings=max_filings)
        except Exception as exc:
            logger.warning("live releases fallback failed %s: %s",
                           symbol, exc)
            live = []
        have = {c["accession"] for c in cands}
        cands += [{"accession": r["accession"], "filed": r["filed"],
                   "form": "8-K", "primary_document": None,
                   "report_period": None,
                   "text": r["text"], "url": r["url"]}
                  for r in live if r["accession"] not in have]
    cands.sort(key=lambda c: c["filed"], reverse=True)
    return cands[:max_filings]


def run(symbols: list[str], days: int = 120,
        max_filings: int = 3,
        reprocess_zero_claims: bool = False) -> dict[str, Any]:
    from app.database import db
    from app.providers import sec_edgar
    from app.signals import doc_extract, edgar_documents, sec_fundamentals

    sec_fundamentals.ensure_table()
    # accession → claims count. A release analyzed while the LLM was
    # down (or every claim died at grounding) journals claims=0 and
    # would otherwise be closed forever — reprocess_zero_claims lets a
    # manual backfill retry exactly those, never legit-empty docs
    # repeatedly (the knob is param-gated: the 20-min cron never
    # re-spends the tokens).
    done = {r["accession"]: r["claims"] for r in db.execute_query(
        "SELECT accession, claims FROM sec_filings_processed")}

    filings = analyzed = claims = 0
    errors: list[str] = []
    for sym in symbols:
        try:
            rels = release_candidates(sym, days=days,
                                      max_filings=max_filings)
        except Exception as exc:
            errors.append(f"{sym}: {exc}")
            continue
        cik = sec_edgar.cik_for(sym)
        for rel in rels:
            filings += 1
            prev = done.get(rel["accession"])
            if prev is not None and not (
                    reprocess_zero_claims and not prev):
                continue
            try:
                text, url = rel.get("text"), rel.get("url")
                if text:
                    # live-path doc — warm the bronze cache so the
                    # next consumer pays zero EDGAR fetches
                    edgar_documents.store_document(
                        cik, rel["accession"],
                        (url or "").rsplit("/", 1)[-1] or "doc.htm",
                        text)
                else:
                    pick = edgar_documents.exhibit_text(
                        cik, rel["accession"],
                        primary=rel.get("primary_document"),
                        want=("EX-99",), min_chars=500)
                    if not pick:
                        continue
                    text, url = pick["text"], pick["url"]
                res = doc_extract.analyze(
                    sym, text=text, url=url,
                    title=f"{sym} {rel['form']} earnings release "
                          f"{rel['filed']}")
                n = len(res.get("claims") or [])
                db.execute_update(
                    "INSERT INTO sec_filings_processed "
                    "(accession, symbol, form, filed, url, claims) "
                    "VALUES (:a,:s,:fm,:f,:u,:c) "
                    "ON CONFLICT (accession) DO NOTHING",
                    {"a": rel["accession"], "s": sym,
                     "fm": rel["form"],
                     "f": rel["filed"], "u": url, "c": n})
                analyzed += 1
                claims += n
                # a new earnings release IS a material event — the
                # review picks up guidance claims now journaled
                from app.signals import event_review
                event_review.maybe_review(sym, "sec:8k")
            except Exception as exc:
                errors.append(f"{sym} {rel['accession']}: {exc}")
                if len(errors) >= 10:
                    break
    return {"symbols": len(symbols), "filings_seen": filings,
            "analyzed": analyzed, "claims": claims, "errors": errors}
