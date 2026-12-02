"""SEC EDGAR provider — the format-variance layer.

EDGAR filings are NOT uniform across issuers. These tests pin the
adapters that absorb the differences, plus one documented dead-end:

  A. _extract_text      — iXBRL entities (&#160;) must unescape before
                          whitespace collapse or section splitting
                          silently breaks on real filings
  B. cik_for            — ticker→CIK map, zero-pad, cache, miss
  C. submissions        — recent block → events; include_older merges
                          the paginated `filings.files` chunks
  D. recent_8k_releases — item-2.02 filter; the exhibit heuristic
                          (largest .htm that isn't an R-render, index
                          page, or the 8-K cover); primary-doc
                          fallback; stub-doc rejection
  E. FPI dead-end       — foreign private issuers file 6-K/20-F, never
                          8-K item 2.02 → releases = [] by design.
                          Verified live: TSM/ASML/NOK return zero.
                          Pinned so a future 6-K path changes the test,
                          not the silence.
"""
from __future__ import annotations

from datetime import date, timedelta

import app.providers.sec_edgar as E


class _Resp:
    def __init__(self, payload=None, text=None):
        self._payload, self.text = payload, text

    def json(self):
        return self._payload


def _filed(days_ago=10):
    return (date.today() - timedelta(days=days_ago)).isoformat()


def _subs(forms, items, accs, pdocs, extra_files=None):
    n = len(forms)
    recent = {"form": forms,
              "items": items,
              "filingDate": [_filed()] * n,
              "accessionNumber": accs,
              "primaryDocument": pdocs}
    f = {"recent": recent}
    if extra_files:
        f["files"] = [{"name": nm} for nm in extra_files]
    return {"filings": f, "name": "Test Co", "sic": "3571"}


def _patch_cik(monkeypatch):
    monkeypatch.setattr(E, "cik_for", lambda s: "0000320193")


# ---------- A. _extract_text ----------

def test_extract_text_unescapes_ixbrl_entities():
    """&#160; is EDGAR iXBRL's nbsp — if it survives unescaping,
    \\s+ never matches it and 'Q2 2026' splits wrong downstream."""
    t = E._extract_text("<p>Revenue was&#160;$4.2B in the&#160;"
                        "quarter</p>")
    assert t == "Revenue was $4.2B in the quarter"


def test_extract_text_drops_script_style_keeps_tables():
    t = E._extract_text(
        "<style>.r{color:red}</style><p>Body</p>"
        "<script>track()</script>"
        "<table><tr><td>Segment A</td><td>1,234</td></tr></table>")
    assert "Body" in t and "Segment A" in t and "1,234" in t
    assert "track()" not in t and "color:red" not in t


# ---------- B. cik_for ----------

def test_cik_for_zero_pads_and_caches(monkeypatch):
    monkeypatch.setattr(E, "_cik_cache", {})
    calls = []

    def fake_get(url, timeout=30):
        calls.append(url)
        return _Resp(payload={
            "0": {"ticker": "AAPL", "cik_str": 320193},
            "1": {"ticker": "MTSI", "cik_str": 1493594}})

    monkeypatch.setattr(E, "_get", fake_get)
    assert E.cik_for("aapl") == "0000320193"
    assert E.cik_for("MTSI") == "0001493594"
    assert len(calls) == 1           # ticker map fetched once


def test_cik_for_unknown_ticker_returns_none(monkeypatch):
    monkeypatch.setattr(E, "_cik_cache", {"AAPL": "0000320193"})
    assert E.cik_for("NOTREAL") is None


# ---------- C. submissions ----------

def test_submissions_recent_block_becomes_events(monkeypatch):
    _patch_cik(monkeypatch)
    monkeypatch.setattr(E, "_get", lambda url, timeout=30: _Resp(
        payload=_subs(["10-Q", "8-K"], ["", "2.02"],
                      ["acc-1", "acc-2"], ["q.htm", "k.htm"])))
    s = E.submissions("TEST")
    assert s["cik"] == "0000320193"
    assert len(s["events"]) == 2
    assert s["events"][1]["form"] == "8-K"
    assert s["events"][1]["items"] == "2.02"
    assert s["entity"]["sic"] == "3571"


def test_submissions_include_older_merges_file_chunks(monkeypatch):
    """Issuers with >1000 recent filings paginate history into
    filings.files — include_older must union both blocks."""
    _patch_cik(monkeypatch)

    def fake_get(url, timeout=30):
        if "older-001" in url:
            return _Resp(payload={
                "form": ["10-K"], "accessionNumber": ["old-acc"],
                "filingDate": ["2019-01-01"],
                "acceptanceDateTime": [""], "reportDate": [""],
                "primaryDocument": ["k.htm"], "items": [""]})
        return _Resp(payload=_subs(
            ["10-Q"], [""], ["new-acc"], ["q.htm"],
            extra_files=["older-001.json"]))

    monkeypatch.setattr(E, "_get", fake_get)
    assert [e["accession_number"] for e in
            E.submissions("TEST")["events"]] == ["new-acc"]
    assert {e["accession_number"] for e in
            E.submissions("TEST", include_older=True)["events"]} == \
        {"new-acc", "old-acc"}


# ---------- D. recent_8k_releases ----------

_DOC = ("<html><body>" + "The Company reported quarterly results. " * 30
        + "</body></html>")


def _release_env(monkeypatch, subs, index=None, docs=None):
    """Wire _get: submissions JSON, an optional index.json directory,
    and a {name: text} doc map. Returns the fetched doc names."""
    _patch_cik(monkeypatch)
    fetched = []

    def fake_get(url, timeout=30):
        if "submissions/CIK" in url:
            return _Resp(payload=subs)
        if url.endswith("index.json"):
            return _Resp(payload=index) if index else None
        for name, text in (docs or {}).items():
            if url.endswith(name):
                fetched.append(name)
                return _Resp(text=text)
        return None

    monkeypatch.setattr(E, "_get", fake_get)
    return fetched


def test_releases_item_2_02_filter(monkeypatch):
    """Only 8-Ks carrying item 2.02 are earnings releases — a 5.02
    (officer change) or bare 8-K must not feed extraction."""
    subs = _subs(["8-K", "8-K", "10-Q"],
                 ["2.02,9.01", "5.02", ""],
                 ["acc-rel", "acc-oth", "acc-q"],
                 ["c1.htm", "c2.htm", "q.htm"])
    _release_env(monkeypatch, subs, index=None,
                 docs={"c1.htm": _DOC})
    rels = E.recent_8k_releases("TEST", days=60)
    assert len(rels) == 1 and rels[0]["accession"] == "acc-rel"


def test_releases_exhibit_picks_largest_real_doc(monkeypatch):
    """Adversarial index: an R-render is the biggest .htm (XBRL
    report), the cover is the primary doc — the press release wins
    only because it's the largest REAL document."""
    subs = _subs(["8-K"], ["2.02"], ["acc-rel"], ["cover.htm"])
    index = {"directory": {"item": [
        {"name": "cover.htm", "size": 8000},       # primary — excluded
        {"name": "R1.htm", "size": 90000},          # XBRL render — excluded
        {"name": "R2.htm", "size": 85000},          # even though biggest
        {"name": "index.htm", "size": 9000},        # index — excluded
        {"name": "a2026q3ex991.htm", "size": 30000},# the press release
        {"name": "notes.htm", "size": 20000},
    ]}}
    fetched = _release_env(monkeypatch, subs, index=index,
                           docs={"a2026q3ex991.htm": _DOC})
    rels = E.recent_8k_releases("TEST", days=60)
    assert fetched == ["a2026q3ex991.htm"]
    assert rels[0]["url"].endswith("a2026q3ex991.htm")


def test_releases_fallback_to_primary_when_no_index(monkeypatch):
    """index.json 404 / malformed → use the 8-K cover document rather
    than skipping the filing."""
    subs = _subs(["8-K"], ["2.02"], ["acc-rel"], ["cover.htm"])
    _release_env(monkeypatch, subs, index=None,
                 docs={"cover.htm": _DOC})
    rels = E.recent_8k_releases("TEST", days=60)
    assert len(rels) == 1 and "quarterly results" in rels[0]["text"]


def test_releases_skips_stub_documents(monkeypatch):
    """A nearly-empty exhibit (<500 chars) is not a release — wrong-doc
    picks and boilerplate covers get rejected here."""
    subs = _subs(["8-K"], ["2.02"], ["acc-rel"], ["cover.htm"])
    _release_env(monkeypatch, subs, index=None,
                 docs={"cover.htm": "<html><body>see exhibit</body></html>"})
    assert E.recent_8k_releases("TEST", days=60) == []


def test_releases_cutoff_drops_old_filings(monkeypatch):
    subs = {"filings": {"recent": {
        "form": ["8-K"], "items": ["2.02"],
        "filingDate": ["2020-01-15"], "accessionNumber": ["acc-old"],
        "primaryDocument": ["c.htm"]}}}
    _release_env(monkeypatch, subs)
    assert E.recent_8k_releases("TEST", days=60) == []


# ---------- E. the FPI dead-end ----------

def test_foreign_private_issuers_return_no_releases(monkeypatch):
    """TSM/ASML/NOK file 6-K + 20-F — never an 8-K item 2.02. The
    guidance pipeline structurally cannot populate for FPIs today.
    If 6-K earnings-release support lands, THIS test should flip."""
    subs = _subs(["6-K", "6-K", "20-F"], ["", "", ""],
                 ["acc-1", "acc-2", "acc-3"],
                 ["e1.htm", "e2.htm", "f.htm"])
    _release_env(monkeypatch, subs,
                 docs={"e1.htm": _DOC, "e2.htm": _DOC})
    assert E.recent_8k_releases("TSM", days=400) == []
