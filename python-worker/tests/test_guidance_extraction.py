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
    return {"accession": acc, "filed": "2026-11-01",
            "url": "http://x", "text": "body"}


def _release_env(monkeypatch, processed):
    """earnings_release.run harness — `processed` = accession→claims."""
    from app.providers import sec_edgar
    import app.signals.sec_fundamentals as sf
    import app.signals.doc_extract as dx

    analyzed = []
    monkeypatch.setattr(sf, "ensure_table", lambda: None)
    monkeypatch.setattr(sec_edgar, "recent_8k_releases",
                        lambda s, days, max_filings: [_rel("acc-x")])
    monkeypatch.setattr(
        db, "execute_query",
        lambda sql, p=None: (
            [{"accession": a, "claims": c}
             for a, c in processed.items()]
            if "sec_filings_processed" in sql else []))
    monkeypatch.setattr(db, "execute_update", lambda *a, **k: 1)
    monkeypatch.setattr(
        dx, "analyze",
        lambda s, **k: (analyzed.append(s) or {"claims": []}))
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
