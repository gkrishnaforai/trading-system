"""Filing narrative (Phase C) — section splitting, the verbatim-
grounding gate, and the extract→journal→evidence flow."""
from __future__ import annotations

from app.signals import filing_narrative as N


def _filing_text(form="10-Q"):
    """TOC + body: headers appear twice; body follows the LAST one."""
    body_mda = ("Revenue increased 28% driven by demand. " * 40)
    body_risk = ("We face supply concentration risk. " * 40)
    if form == "10-Q":
        return (
            "Item 1. Financial Statements Item 2. Management's "
            "Discussion and Analysis Item 1A. Risk Factors "
            "PART I Item 1. Financial Statements [tables] "
            "Item 2. Management's Discussion and Analysis "
            + body_mda +
            " Item 3. Quantitative and Qualitative Disclosures x"
            " PART II Item 1. Legal Proceedings y "
            "Item 1A. Risk Factors " + body_risk +
            " Item 2. Unregistered Sales z")
    return (
        "Item 1A. Risk Factors Item 7. Management's Discussion "
        "Item 1. Business x Item 1A. Risk Factors " + body_risk +
        " Item 2. Properties y Item 7. Management's Discussion "
        "and Analysis " + body_mda + " Item 8. Financial "
        "Statements z")


def test_split_10q_sections_uses_last_occurrence():
    """The TOC lists every header — splitting must land on the BODY
    (last occurrence), not the table of contents."""
    s = N._split_sections(_filing_text("10-Q"), "10-Q")
    assert set(s) == {"mda", "risk_factors"}
    assert "Revenue increased 28%" in s["mda"]
    assert "supply concentration" in s["risk_factors"]
    assert "Unregistered" not in s["risk_factors"]   # ends at next item


def test_split_10k_item7_and_1a():
    s = N._split_sections(_filing_text("10-K"), "10-K")
    assert set(s) == {"mda", "risk_factors"}
    assert "Revenue increased" in s["mda"]


def test_split_returns_empty_when_no_sections():
    assert N._split_sections("no items here at all " * 50, "10-Q") == {}


# -- 8-K item extraction -------------------------------------------------------

def _eightk_text():
    """Item index at top, bodies below — last-occurrence wins."""
    body_502 = ("Ms. Chen resigned as CFO effective immediately. " * 30)
    body_201 = ("The Company completed the acquisition of TargetCo "
                "for $310 million. " * 25)
    return (
        "Item 5.02 Departure of Directors Item 2.01 Completion of "
        "Acquisition Item 9.01 Financial Statements "
        "Item 5.02 Departure of Directors " + body_502 +
        " Item 2.01 Completion of Acquisition " + body_201 +
        " Item 9.01 Financial Statements SIGNATURES x")


def test_split_8k_extracts_trigger_items():
    s = N._split_sections(_eightk_text(), "8-K")
    assert set(s) == {"leadership", "acquisition"}
    assert "resigned as CFO" in s["leadership"]
    assert "TargetCo" in s["acquisition"]
    # bodies are sliced at the next Item — the 9.01 tail and the
    # SIGNATURES block never leak into a section
    assert "SIGNATURES" not in s["acquisition"]
    assert "acquisition of TargetCo" not in s["leadership"]


def test_trigger_items_filters_to_extract_set():
    assert N._trigger_items("2.02,5.02,9.01") == {"5.02"}
    assert N._trigger_items("2.02,9.01") == set()
    assert N._trigger_items(None) == set()


def test_valid_accepts_event_claim_types():
    body = "text " * 100
    for t in ("leadership_change", "corporate_event"):
        assert N._valid({"type": t, "text": "x", "quote": "text"},
                        body) is None


def test_leadership_claim_lands_person_row(monkeypatch):
    """5.02 claims carry WHO — person/title/change land in
    leadership_changes keyed by (accn, person, change)."""
    from app.providers import sec_edgar
    from app.signals import narrative_ledger
    import app.llm.client as llm

    monkeypatch.setattr(sec_edgar, "filing_document",
                        lambda *a: _eightk_text())
    monkeypatch.setattr(llm, "llm_completion",
                        lambda **kw: _Resp({"claims": [
                            {"type": "leadership_change",
                             "text": "CFO Chen resigned",
                             "quote": "Ms. Chen resigned as CFO "
                                      "effective immediately.",
                             "direction": "neutral",
                             "person": "Ms. Chen", "title": "CFO",
                             "change": "departure",
                             "effective": "immediately"}]}))
    monkeypatch.setattr(narrative_ledger, "emit",
                        lambda *a, **k: "nc_9")
    from app.utils import lineage as lin
    monkeypatch.setattr(lin, "record_edge", lambda *a, **k: None)
    db = _FakeDB()
    out = N.extract_filing(db, {
        "accession_number": "a2", "symbol": "TGT", "cik": "1",
        "form": "8-K", "primary_document": "x.htm",
        "filing_date": "2026-12-10"})
    assert out["status"] == "done"
    rows = [p for s, p in db.updates if "leadership_changes" in s]
    assert len(rows) == 1
    r = rows[0]
    assert r["pn"] == "Ms. Chen" and r["pt"] == "CFO"
    assert r["ct"] == "departure" and r["cid"] == "nc_9"
    assert "resigned as CFO" in r["q"]


def test_pending_filings_includes_trigger_item_8k(monkeypatch):
    """8-Ks reach extraction only when they carry a trigger item —
    pure 2.02 earnings releases stay in the other pipeline."""
    from app.providers import sec_edgar
    monkeypatch.setattr(sec_edgar, "cik_for", lambda s: "1")
    rows = [
        {"accession_number": "a1", "cik": "1", "form": "10-Q",
         "items": None},
        {"accession_number": "a2", "cik": "1", "form": "8-K",
         "items": "2.02,5.02"},
        {"accession_number": "a3", "cik": "1", "form": "8-K",
         "items": "2.02,9.01"},                        # routine — out
        {"accession_number": "a4", "cik": "1", "form": "8-K",
         "items": None},                              # no items — out
    ]
    class DB:
        def execute_query(self, sql, params=None):
            return rows
    out = N._pending_filings(DB(), ["NVDA"])
    assert {r["accession_number"] for r in out} == {"a1", "a2"}


def test_split_rejects_stub_sections():
    """A header followed by <400 chars isn't a body — it's a stray
    TOC-style match; don't emit a 'section' for it."""
    text = "Item 2. Management's Discussion and Analysis too short " \
           + "Item 3. Other " + "padding " * 100
    assert "mda" not in N._split_sections(text, "10-Q")


def test_grounding_gate_drops_paraphrase():
    body = "the quick brown fox " * 30
    ok = {"type": "operating_trend", "text": "claim",
          "quote": "the quick brown fox", "direction": "tailwind"}
    bad = dict(ok, quote="a lazy dog that was never written")
    assert N._valid(ok, body) is None
    assert N._valid(bad, body) == "quote not verbatim in section"


def test_valid_rejects_unknown_type_and_empty_text():
    body = "text " * 100
    assert N._valid({"type": "price_target", "text": "x",
                     "quote": "text"}, body) == "unknown claim type"
    assert N._valid({"type": "risk_factor", "text": "  ",
                     "quote": "text"}, body) == "empty claim text"


def test_extract_filing_no_doc_journals_status(monkeypatch):
    """Fetch failure → status row, no extraction attempted."""
    from app.providers import sec_edgar
    monkeypatch.setattr(sec_edgar, "filing_document", lambda *a: None)
    db = _FakeDB()
    out = N.extract_filing(db, {
        "accession_number": "a1", "symbol": "X", "cik": "1",
        "form": "10-Q", "primary_document": "x.htm"})
    assert out["status"] == "no_doc"
    j = [p for s, p in db.updates
         if "filing_narratives" in s][0]
    assert j["st"] == "no_doc"


def test_extract_filing_full_flow(monkeypatch):
    """Fetch → sections → LLM → validate → emit → evidence + links
    + lineage. Grounded claims land; paraphrases die."""
    from app.providers import sec_edgar
    from app.signals import narrative_ledger
    from app.utils import lineage as lin
    import app.llm.client as llm
    import json as _json

    monkeypatch.setattr(sec_edgar, "filing_document",
                        lambda *a: _filing_text())
    monkeypatch.setattr(llm, "llm_completion",
                        lambda **kw: _Resp({"claims": [
                            {"type": "operating_trend",
                             "text": "revenue grew on demand",
                             "quote": "Revenue increased 28% driven "
                                      "by demand.",
                             "direction": "tailwind",
                             "metric": "revenue", "value": 2.7e9,
                             "prior_value": None, "period": "FY26 Q3"},
                            {"type": "risk_factor",
                             "text": "made-up risk",
                             "quote": "this quote is not in the filing",
                             "direction": "headwind",
                             "metric": None}]}))
    emitted = []
    monkeypatch.setattr(narrative_ledger, "emit",
                        lambda *a, **k: emitted.append((a, k)) or "nc_1")
    edges = []
    monkeypatch.setattr(lin, "record_edge",
                        lambda ot, oid, it, iid, ds, **kw:
                        edges.append((ot, oid, it, iid, ds)))
    db = _FakeDB()
    out = N.extract_filing(db, {
        "accession_number": "a1", "symbol": "NVDA", "cik": "1",
        "form": "10-Q", "primary_document": "x.htm",
        "filing_date": "2026-11-01",
        "document_url": "https://x"})
    assert out["status"] == "done"
    # mda: grounded claim lands, paraphrase dies. risk_factors: the
    # mda-grounded quote isn't a substring of THAT section — dies too
    assert out["emitted"] == 1
    assert out["dropped"] == 3
    kinds = {a[3] for a, k in emitted}      # claim_type positional
    assert kinds == {"reported_fact"}
    assert all(k["source"].startswith("edgar_10-Q")
               for a, k in emitted)
    assert all(k["status"] == "supported" for a, k in emitted)
    ev = [p for s, p in db.updates if "claim_evidence" in s]
    assert len(ev) == 1 and ev[0]["sec"] == "mda"
    links = [p for s, p in db.updates if "claim_metric_links" in s]
    assert links and links[0]["m"] == "revenue"
    assert edges == [("narrative_claim", "nc_1",
                      "edgar_filing", "a1", "sec_edgar")]


def test_extract_records_extraction_when_claim_dedupes(monkeypatch):
    """emit() returning None (claim already ledgered) must NOT skip the
    filing_extractions row — a repeated claim in a new filing is itself
    an observation (continuing, not new)."""
    from app.providers import sec_edgar
    from app.signals import narrative_ledger
    import app.llm.client as llm

    monkeypatch.setattr(sec_edgar, "filing_document",
                        lambda *a: _filing_text())
    monkeypatch.setattr(llm, "llm_completion",
                        lambda **kw: _Resp({"claims": [
                            {"type": "operating_trend",
                             "text": "revenue grew on demand",
                             "topic": "demand_growth",
                             "quote": "Revenue increased 28% driven "
                                      "by demand.",
                             "direction": "tailwind",
                             "metric": "revenue", "value": 2.7e9,
                             "prior_value": None, "period": "FY26 Q3"}]}))
    monkeypatch.setattr(narrative_ledger, "emit",
                        lambda *a, **k: None)      # dedup hit
    db = _FakeDB()
    out = N.extract_filing(db, {
        "accession_number": "a1", "symbol": "NVDA", "cik": "1",
        "form": "10-Q", "primary_document": "x.htm",
        "filing_date": "2026-11-01"})
    assert out["status"] == "done"
    fx = [p for s, p in db.updates if "filing_extractions" in s]
    assert fx and fx[0]["nc"] == "demand_growth"
    assert fx[0]["ev"] == "filing_narrative_v2"


def test_topic_slug_normalization():
    from app.signals import filing_extractions as fx
    assert fx.topic_slug("Customer Concentration!") == \
        "customer_concentration"
    assert fx.topic_slug("supply_constraints") == "supply_constraints"
    assert fx.topic_slug("") is None
    assert fx.topic_slug("1bad slug!!") is None


class _Resp:
    """Minimal litellm response stub."""
    def __init__(self, payload: dict):
        import json
        msg = type("M", (), {"content": json.dumps(payload)})
        self.choices = [type("C", (), {"message": msg})]


class _FakeDB:
    def __init__(self):
        self.updates = []

    def execute_query(self, *a, **k):
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params))
        return 1
