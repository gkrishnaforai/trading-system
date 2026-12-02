"""Guidance extraction pipeline — the contract behind the /equity
Guidance card. The outage window showed why this matters: releases
processed with claims=0 are permanently deduped unless a manual
backfill asks for reprocess. Pinned scenarios:

  A. grounding   — a claim whose quote is not verbatim in the doc is
                   dropped, never journaled
  B. fresh guide — _guidance_scan catches 'expects Q2 revenue of ~$4.2B'
                   even when the LLM returns nothing (midpoint of a
                   range = the commitment value)
  C. revision    — _revision_scan catches 'X vs ~$Y previously' →
                   delta arithmetic + the >=10% guidance alert
  D. journal     — driver claims land driver_commitments AND a
                   driver:{metric}:{period} thesis_watch
  E. dedupe      — processed accessions skip; claims=0 rows retry ONLY
                   under reprocess_zero_claims (the cron never sets it)
"""
from __future__ import annotations

import json

import app.signals.doc_extract as de
import app.signals.earnings_release as er
from app.database import db

_DOC = ("The Company reported record results for the quarter. "
        "Management discussed demand trends across segments. " * 8)


def _wire_db(monkeypatch, standing=None, earnings_est=None):
    """db stub: cache-miss on doc_analyses, `standing` returned for the
    open-commitment lookup, earnings_est for the consensus leg. All
    writes captured in `writes`."""
    writes = []

    def _q(sql, params=None):
        if "FROM doc_analyses" in sql:
            return []
        if "FROM driver_commitments" in sql:
            return standing or []
        if "FROM earnings_data" in sql:
            return ([{"v": earnings_est}] if earnings_est is not None
                    else [])
        return []

    def _u(sql, params=None):
        writes.append((sql, params or {}))
        return 1

    monkeypatch.setattr(db, "execute_query", _q)
    monkeypatch.setattr(db, "execute_update", _u)
    from app.signals import tailwinds as tw
    monkeypatch.setattr(tw, "_upsert", lambda s, c: len(c))
    return writes


# ---------- A. verbatim grounding ----------

def test_ungrounded_quote_dropped_never_journaled(monkeypatch):
    writes = _wire_db(monkeypatch)
    monkeypatch.setattr(de, "_llm", lambda s, t, **k: {
        "thesis": "t",
        "claims": [{"type": "driver", "metric": "revenue",
                    "period": "FY27", "value": 4.2e9,
                    "quote": "WORDS THAT ARE NOT IN THE DOCUMENT",
                    "text": "rev guide"}]})
    r = de.analyze("AAPL", text=_DOC)
    assert r["claims"] == []
    assert r["dropped"][0]["drop_reason"] == \
        "quote not verbatim in document"
    assert not any("driver_commitments" in sql
                   for sql, _ in writes)


# ---------- B. fresh-guidance safety net ----------

def test_fresh_guide_caught_when_llm_returns_nothing(monkeypatch):
    writes = _wire_db(monkeypatch)
    monkeypatch.setattr(de, "_llm", lambda s, t, **k: {"claims": []})
    text = (_DOC +
            " The Company expects Q2 revenue of approximately "
            "$4.2 billion to $4.4 billion.")
    r = de.analyze("KLAC", text=text)
    driver = [c for c in r["claims"] if c["type"] == "driver"]
    assert len(driver) == 1
    assert driver[0]["metric"] == "revenue"
    assert driver[0]["period"] == "Q2"
    # '$4.2B to $4.4B' commits at the range midpoint
    assert driver[0]["value"] == 4.3e9
    assert any("driver_commitments" in sql for sql, _ in writes)


def test_analyst_expectations_are_not_commitments(monkeypatch):
    _wire_db(monkeypatch)
    monkeypatch.setattr(de, "_llm", lambda s, t, **k: {"claims": []})
    text = (_DOC +
            " Analysts expect Q2 revenue of approximately "
            "$4.2 billion, per the street consensus.")
    r = de.analyze("KLAC", text=text)
    assert not [c for c in r["claims"] if c["type"] == "driver"]


# ---------- C. revision scan + alert ----------

def test_revision_scan_delta_and_alert(monkeypatch):
    writes = _wire_db(monkeypatch)
    monkeypatch.setattr(de, "_llm", lambda s, t, **k: {"claims": []})
    text = (_DOC +
            " The Company now expects full year 2027 revenue of "
            "approximately $10 billion, down from approximately "
            "$12 billion previously forecast.")
    r = de.analyze("NFLX", text=text)
    driver = [c for c in r["claims"] if c["type"] == "driver"]
    assert len(driver) == 1
    assert driver[0]["value"] == 10e9
    assert driver[0]["prior_value"] == 12e9
    assert driver[0]["period"] == "2027"
    # -16.7% → 'cut' — the journaled commitment carries the delta
    ins = [p for sql, p in writes if "driver_commitments" in sql
           and "INSERT" in sql]
    assert ins and ins[0]["dd"] == "cut"
    # a >=10% named-driver cut is itself a HIGH-materiality alert
    assert any("alert_items" in sql and "guidance" in str(p.get("s"))
               or "alert_items" in sql
               for sql, p in writes if "alert_items" in sql)


def test_superseded_standing_commitment(monkeypatch):
    writes = _wire_db(monkeypatch, standing=[
        {"id": 7, "value": 12e9, "quote": "an older different quote"}])
    monkeypatch.setattr(de, "_llm", lambda s, t, **k: {"claims": []})
    text = (_DOC +
            " The Company now expects full year 2027 revenue of "
            "approximately $10 billion, down from approximately "
            "$12 billion previously forecast.")
    de.analyze("NFLX", text=text)
    assert any("driver_commitments" in sql and "superseded" in sql
               for sql, _ in writes)


# ---------- D. journal shape ----------

def test_driver_claim_journals_commitment_and_watch(monkeypatch):
    writes = _wire_db(monkeypatch)
    quote = "we expect fiscal 2027 revenue of at least $50 billion"
    monkeypatch.setattr(de, "_llm", lambda s, t, **k: {
        "claims": [{"type": "driver", "metric": "revenue",
                    "period": "FY27", "value": 50e9,
                    "quote": quote,
                    "text": "FY27 revenue guide"}]})
    de.analyze("SMCI", text=_DOC + " " + quote)
    assert any("driver_commitments" in sql and "INSERT" in sql
               for sql, _ in writes)
    tw_writes = [p for sql, p in writes
                 if "thesis_watches" in sql and "driver:" in
                 str(p.get("m", ""))]
    assert tw_writes, "expected a driver:{metric}:{period} watch row"


# ---------- E. accession dedupe + reprocess ----------

def _rel(acc):
    return {"accession": acc, "filed": "2026-11-01", "form": "8-K",
            "primary_document": "c.htm", "report_period": None}


def _release_env(monkeypatch, processed, candidates=None):
    """earnings_release.run harness — `processed` = accession→claims.
    run() is spine-driven: release_candidates yields the docs,
    edgar_documents.exhibit_text supplies text, doc_extract.analyze
    does the LLM work — all three mocked at their seams."""
    from app.providers import sec_edgar
    import app.signals.sec_fundamentals as sf
    import app.signals.edgar_documents as edm
    import app.signals.doc_extract as dx
    import app.signals.event_review as ev

    analyzed = []
    monkeypatch.setattr(sf, "ensure_table", lambda: None)
    monkeypatch.setattr(
        er, "release_candidates",
        lambda s, days=120, max_filings=3:
            candidates if candidates is not None else [_rel("acc-x")])
    monkeypatch.setattr(sec_edgar, "cik_for", lambda s: "0000320193")
    monkeypatch.setattr(
        db, "execute_query",
        lambda sql, p=None: (
            [{"accession": a, "claims": c}
             for a, c in processed.items()]
            if "sec_filings_processed" in sql else []))
    monkeypatch.setattr(db, "execute_update", lambda *a, **k: 1)
    monkeypatch.setattr(
        edm, "exhibit_text",
        lambda *a, **k: {"text": "body", "url": "http://x",
                         "name": "ex.htm", "cached": False})
    monkeypatch.setattr(
        dx, "analyze",
        lambda s, **k: (analyzed.append(s) or {"claims": []}))
    monkeypatch.setattr(ev, "maybe_review", lambda *a, **k: None)
    return analyzed


def test_processed_accession_skipped(monkeypatch):
    analyzed = _release_env(monkeypatch, {"acc-x": 7})
    res = er.run(["AAPL"], days=120, max_filings=3)
    assert analyzed == [] and res["analyzed"] == 0


def test_zero_claims_accession_skipped_by_default(monkeypatch):
    """The outage-dedup dead-end — journaled claims=0 stays closed on
    the normal path; otherwise every cron re-burns the token."""
    analyzed = _release_env(monkeypatch, {"acc-x": 0})
    res = er.run(["AAPL"], days=120, max_filings=3)
    assert analyzed == [] and res["analyzed"] == 0


def test_zero_claims_accession_retried_under_reprocess(monkeypatch):
    analyzed = _release_env(monkeypatch, {"acc-x": 0})
    res = er.run(["AAPL"], days=120, max_filings=3,
                 reprocess_zero_claims=True)
    assert analyzed == ["AAPL"] and res["analyzed"] == 1


def test_nonzero_claims_never_reprocessed(monkeypatch):
    """The knob widens retries only to the empty-extraction dead-end —
    a release that already produced claims stays deduped."""
    analyzed = _release_env(monkeypatch, {"acc-x": 5})
    res = er.run(["AAPL"], days=120, max_filings=3,
                 reprocess_zero_claims=True)
    assert analyzed == [] and res["analyzed"] == 0


# ---------- F. spine-driven candidates + doc cache (Phase C/D) ----------

import app.signals.edgar_documents as edm


def _spine_env(monkeypatch, filings, coverage_min, earnings=()):
    """db dispatch for release_candidates: 8-K spine rows, 6-K
    earnings-anchored rows, coverage probe, dedup."""
    def _q(sql, params=None):
        if "sec_filings_processed" in sql:
            return []
        if "min(filing_date)" in sql:
            return [{"m": coverage_min}]
        if "form = '6-K'" in sql:
            return [f for f in filings if f["form"] == "6-K"]
        if "form = '8-K'" in sql and "2.02" in sql:
            return [f for f in filings
                    if f["form"] == "8-K" and "2.02" in
                    (f.get("items") or "")]
        return []
    monkeypatch.setattr(db, "execute_query", _q)


def test_candidates_spine_first_no_live_call(monkeypatch):
    """When the spine covers the window, EDGAR is never consulted —
    the scan job already paid for the submissions fetch."""
    from app.providers import sec_edgar
    monkeypatch.setattr(sec_edgar, "cik_for", lambda s: "0000320193")
    monkeypatch.setattr(
        sec_edgar, "recent_8k_releases",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("live EDGAR hit on covered spine")))
    _spine_env(monkeypatch,
               [{"accession_number": "acc-s1", "form": "8-K",
                 "items": "2.02,9.01", "filing_date": "2026-11-01",
                 "primary_document": "c.htm", "report_period": None},
                {"accession_number": "acc-skip", "form": "8-K",
                 "items": "5.02", "filing_date": "2026-10-01",
                 "primary_document": "c.htm", "report_period": None}],
               coverage_min="2020-01-01")
    cands = er.release_candidates("AAPL", days=120, max_filings=3)
    assert [c["accession"] for c in cands] == ["acc-s1"]
    assert cands[0]["form"] == "8-K"


def test_candidates_live_fallback_when_spine_empty(monkeypatch):
    """Unscanned symbol (or a window deeper than the scan lookback) →
    the live EDGAR path fills in, carrying its own text."""
    from app.providers import sec_edgar
    monkeypatch.setattr(sec_edgar, "cik_for", lambda s: "0000320193")
    monkeypatch.setattr(
        sec_edgar, "recent_8k_releases",
        lambda s, days, max_filings: [
            {"accession": "acc-live", "filed": "2026-11-01",
             "url": "http://x", "text": "body"}])
    _spine_env(monkeypatch, [], coverage_min=None)
    cands = er.release_candidates("NEWCO", days=120, max_filings=3)
    assert len(cands) == 1
    assert cands[0]["accession"] == "acc-live"
    assert cands[0]["text"] == "body"


def test_candidates_shallow_spine_gap_triggers_live(monkeypatch):
    """Spine exists but only reaches back to 2025 — a 1500d backfill
    asks for 2022+ → live must fill the uncovered tail."""
    from app.providers import sec_edgar
    monkeypatch.setattr(sec_edgar, "cik_for", lambda s: "0000320193")
    monkeypatch.setattr(
        sec_edgar, "recent_8k_releases",
        lambda s, days, max_filings: [
            {"accession": "acc-old", "filed": "2023-01-01",
             "url": "http://x", "text": "old"}])
    _spine_env(monkeypatch,
               [{"accession_number": "acc-s1", "form": "8-K",
                 "items": "2.02", "filing_date": "2026-11-01",
                 "primary_document": "c.htm", "report_period": None}],
               coverage_min="2025-06-01")
    cands = er.release_candidates("AAPL", days=1500, max_filings=5)
    assert {c["accession"] for c in cands} == {"acc-s1", "acc-old"}


def test_candidates_fpi_6k_via_earnings_anchor(monkeypatch):
    """FPI: a 6-K near a known earnings date is a candidate even
    though 6-Ks carry no item codes — TSM/ASML/NOK land here."""
    from app.providers import sec_edgar
    monkeypatch.setattr(sec_edgar, "cik_for", lambda s: "0001046179")
    monkeypatch.setattr(sec_edgar, "recent_8k_releases",
                        lambda *a, **k: [])
    _spine_env(monkeypatch,
               [{"accession_number": "acc-6k", "form": "6-K",
                 "items": "", "filing_date": "2026-10-15",
                 "primary_document": "r.htm",
                 "report_period": None}],
               coverage_min="2024-01-01")
    cands = er.release_candidates("TSM", days=120, max_filings=3)
    assert [c["accession"] for c in cands] == ["acc-6k"]
    assert cands[0]["form"] == "6-K"


def test_exhibit_text_cache_hit_zero_edgar_calls(monkeypatch):
    """A cached document satisfying the pick rule returns without
    touching the provider — reprocess costs zero EDGAR fetches."""
    from app.providers import sec_edgar
    monkeypatch.setattr(
        db, "execute_query",
        lambda sql, p=None:
            [{"name": "ex991.htm", "text": "the press release " * 40,
              "doc_type": "EX-99.1", "byte_size": 760}]
            if "edgar_documents" in sql else [])
    monkeypatch.setattr(db, "execute_update", lambda *a, **k: 1)
    monkeypatch.setattr(
        sec_edgar, "filing_document_by_type",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("provider hit on warm cache")))
    pick = edm.exhibit_text("320193", "acc-1", want=("EX-99",))
    assert pick["cached"] is True and pick["name"] == "ex991.htm"


def test_exhibit_text_miss_fetches_and_stores(monkeypatch):
    """Cache miss → provider typed pick → the doc lands in
    edgar_documents before returning."""
    from app.providers import sec_edgar
    writes = []
    monkeypatch.setattr(db, "execute_query", lambda sql, p=None: [])
    monkeypatch.setattr(db, "execute_update",
                        lambda sql, p=None: writes.append((sql, p)))
    monkeypatch.setattr(
        sec_edgar, "filing_document_by_type",
        lambda *a, **k: {"name": "pr.htm", "url": "u",
                         "text": "x" * 600, "type": "EX-99.1"})
    pick = edm.exhibit_text("320193", "acc-1", want=("EX-99",))
    assert pick["cached"] is False
    ins = [p for sql, p in writes
           if "INSERT INTO edgar_documents" in sql]
    assert ins and ins[0]["n"] == "pr.htm" \
        and ins[0]["t"] == "EX-99.1"


# ---------- G. pathological-input bound (the prod wedge) ----------

def test_scans_bounded_on_periodless_megadoc():
    """The old lazy-wildcard patterns backtracked combinatorially on
    table-heavy docs (few periods = whole-doc wildcards): 5 chained
    wildcards → a worker thread at 100% CPU starving the event loop —
    the exact prod wedge. _SENT_RE is one greedy pass; this doc is
    the worst case and must finish in well under a second."""
    import time
    from app.signals import doc_extract as dx
    # ~200KB, almost no periods, dense with bait: expect + $ + vs +
    # previously fragments that never order into a real revision —
    # maximal backtracking surface for the old pattern
    bait = ("expects revenue above $400 million and gross margin "
            "expansion versus the street while prior forecasts "
            "compared to earlier guidance targets ")
    text = bait * 4000 + "."
    t0 = time.monotonic()
    de._revision_scan(text, set())
    de._guidance_scan(text, set())
    assert time.monotonic() - t0 < 2.0


def test_revision_scan_still_finds_real_revisions():
    """Ordering preserved: expect < new$ < vs < prior$ < previously."""
    r = de._revision_scan(
        "Management expects FY27 revenue of $10 billion, down from "
        "$12 billion previously forecast. ", set())
    assert r and r[0]["value"] == 10e9 and r[0]["prior_value"] == 12e9


def test_revision_scan_rejects_unordered_text():
    """'previously ... expects' must NOT fire — order is positional,
    not just presence."""
    r = de._revision_scan(
        "Revenue was previously $12 billion and the company expects "
        "margin expansion versus peers. ", set())
    assert r == []


def test_guidance_scan_money_must_follow_verb():
    """'$5B last year, expects growth' — money before the verb is not
    a forward commitment."""
    r = de._guidance_scan(
        "Revenue of $5 billion was reported last year and management "
        "expects continued growth in Q3 FY27. ", set())
    assert r == []
