"""formd_enrich — free-only domain resolution.

Pinned behaviours:
  A. tokenization — legal suffixes stripped, strong tokens kept
  B. verification — homepage must carry distinctive tokens; parked
     pages and wrong companies fail
  C. run() — wikidata/llm/guess order, upsert once per cik, misses
     record tried_at
"""
from __future__ import annotations

from app.signals import formd_enrich as E


def test_tokens_strip_legal_suffixes():
    t = E._tokens("Superhuman Platform Inc.")
    assert t == ["superhuman", "platform"]
    assert E._tokens("The Acme AI Holdings, LLC") == ["acme", "ai"]
    assert E._tokens("Menlo Inflection V, L.P.") == ["menlo",
                                                    "inflection"]


def test_candidates_from_slug():
    c = E._candidates(["superhuman", "platform"])
    assert "superhumanplatform.com" in c
    assert "superhuman.io" in c
    assert "superhuman-platform.com" in c
    assert len(c) <= 10


class _FakeResp:
    def __init__(self, text="", status=200, payload=None):
        self.text = text
        self.status_code = status
        self._p = payload

    def json(self):
        return self._p


def test_verify_requires_name_tokens(monkeypatch):
    def fake_fetch(url, timeout=8):
        if "superhumanplatform.com" in url:
            return _FakeResp(
                "<html><head><title>Superhuman Platform — we ship"
                " fast</title></head></html>")
        return None
    monkeypatch.setattr(E, "_fetch", fake_fetch)
    assert E._verify("superhumanplatform.com",
                     ["superhuman", "platform"]) == "verified"


def test_verify_rejects_parked_page(monkeypatch):
    monkeypatch.setattr(
        E, "_fetch",
        lambda url, timeout=8: _FakeResp(
            "<html><head><title>Buy this domain</title></head>"
            "<body>for sale</body></html>"))
    assert E._verify("acmeai.com", ["acme", "ai"]) == "mismatch"


def test_verify_unreachable_is_not_mismatch(monkeypatch):
    monkeypatch.setattr(E, "_fetch", lambda u, timeout=8: None)
    assert E._verify("kalshi.com", ["kalshi"]) == "unreachable"


def test_wikidata_p856_resolution(monkeypatch):
    def fake_fetch(url, timeout=10):
        if "wbsearchentities" in url:
            return _FakeResp(payload={"search": [
                {"id": "Q123", "label": "Acme AI"}]})
        return _FakeResp(payload={"entities": {"Q123": {"claims": {
            "P856": [{"mainsnak": {"datavalue": {
                "value": "https://www.acmeai.com/"}}}]}}}})
    monkeypatch.setattr(E, "_fetch", fake_fetch)
    assert E.wikidata_domain("Acme AI, Inc.") == "acmeai.com"


class FakeDB:
    def __init__(self, issuers):
        self.issuers = issuers
        self.updates: list[tuple] = []

    def execute_query(self, sql, params=None):
        return self.issuers

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params or {}))
        return 1


def test_run_upserts_verified_domain(monkeypatch):
    import app.database
    monkeypatch.setattr(E, "wikidata_domain",
                        lambda name: "acmeai.com")
    monkeypatch.setattr(E, "_verify", lambda d, t: "verified")
    db = FakeDB([{"cik": "111", "issuer_name": "ACME AI INC.",
                  "city": "SF", "state_or_country": "CA",
                  "industry_group": "Technology"}])
    app.database.db = db
    out = E.run()
    assert out["resolved"] == 1
    ins = db.updates[0][1]
    assert ins["c"] == "111" and ins["w"] == "acmeai.com"
    assert ins["ds"] == "wikidata" and ins["v"] is True


def test_wikidata_unreachable_still_lands_unverified(monkeypatch):
    """A site that refuses the fetch isn't a wrong company —
    wikidata's label gate already pinned the entity."""
    import app.database
    monkeypatch.setattr(E, "wikidata_domain", lambda n: "kalshi.com")
    monkeypatch.setattr(E, "_verify", lambda d, t: "unreachable")
    db = FakeDB([{"cik": "333", "issuer_name": "KALSHI INC.",
                  "city": "NY", "state_or_country": "NY",
                  "industry_group": "Technology"}])
    app.database.db = db
    out = E.run()
    assert out["resolved"] == 1
    ins = db.updates[0][1]
    assert ins["w"] == "kalshi.com" and ins["v"] is False


def test_wikidata_mismatch_rejected(monkeypatch):
    """Reachable page naming something else = wrong entity — reject."""
    import app.database
    monkeypatch.setattr(E, "wikidata_domain", lambda n: "acme.biz")
    monkeypatch.setattr(E, "_verify", lambda d, t: "mismatch")
    monkeypatch.setattr(E, "_llm_domains", lambda *a: [])
    db = FakeDB([{"cik": "444", "issuer_name": "ACME AI INC.",
                  "city": "SF", "state_or_country": "CA",
                  "industry_group": "Technology"}])
    app.database.db = db
    out = E.run()
    assert out["resolved"] == 0
    assert db.updates[0][1]["w"] is None


def test_run_records_miss_without_website(monkeypatch):
    import app.database
    monkeypatch.setattr(E, "wikidata_domain", lambda n: None)
    monkeypatch.setattr(E, "_llm_domains", lambda *a: [])
    monkeypatch.setattr(E, "_verify", lambda d, t: False)
    db = FakeDB([{"cik": "222", "issuer_name": "ZZZ OBSCURE LLC",
                  "city": "Nowhere", "state_or_country": "NY",
                  "industry_group": None}])
    app.database.db = db
    out = E.run()
    assert out["resolved"] == 0 and out["tried"] == 1
    ins = db.updates[0][1]
    assert ins["w"] is None and ins["v"] is False
