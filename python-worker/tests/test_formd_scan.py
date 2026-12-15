"""formd_scan — Reg D private-offering radar.

Pinned behaviours:
  A. feed parsing — atom entries → cik + accession from the href/id
  B. doc parsing — issuer/industry/amounts/persons from the XML;
     pooled-fund flag; amendment flag
  C. run() — stores each new filing once (accn dedupe), alerts once
"""
from __future__ import annotations

from app.signals import formd_scan as F


_FEED = """<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
 <entry>
  <title>D  - ACME AI INC. (0002223334) (Filer)</title>
  <link rel="alternate" type="text/html"
   href="https://www.sec.gov/Archives/edgar/data/2223334/000222333426000001/0002223334-26-000001-index.htm"/>
  <updated>2026-12-10T14:22:38-05:00</updated>
  <category scheme="https://www.sec.gov/" label="form type" term="D"/>
  <id>urn:tag:sec.gov,2008:accession-number=0002223334-26-000001</id>
 </entry>
</feed>"""

_DOC = """<?xml version="1.0"?>
<edgarSubmission>
 <primaryIssuer>
  <entityName>ACME AI INC.</entityName>
  <issuerCik>0002223334</issuerCik>
  <entityType>Corporation</entityType>
  <issuerAddress>
   <street1>1 MARKET ST</street1>
   <city>SAN FRANCISCO</city>
   <stateOrCountry>CA</stateOrCountry>
   <zipCode>94105</zipCode>
  </issuerAddress>
  <yearOfInc><value>2023</value></yearOfInc>
 </primaryIssuer>
 <relatedPersonsInfo>
  <relatedPersonInfo>
   <relatedPersonName>
    <firstName>JANE</firstName><lastName>DOE</lastName>
   </relatedPersonName>
   <relationship>
    <relationship>Executive Officer</relationship>
    <relationship>Director</relationship>
   </relationship>
  </relatedPersonInfo>
  <relatedPersonInfo>
   <relatedPersonName>
    <firstName>BOB</firstName><lastName>VENTURE</lastName>
   </relatedPersonName>
   <relationship><relationship>Director</relationship></relationship>
  </relatedPersonInfo>
 </relatedPersonsInfo>
 <offeringData>
  <industryGroup><industryGroupType>Technology</industryGroupType>
  </industryGroup>
  <issuerSize><revenueRange>$1-$1,000,000</revenueRange></issuerSize>
  <typeOfFiling><newOrFiling isAmendment="false">New</newOrFiling>
  </typeOfFiling>
  <offeringSalesAmounts>
   <totalOfferingAmount>15000000</totalOfferingAmount>
   <totalAmountSold>12500000</totalAmountSold>
   <totalRemaining>2500000</totalRemaining>
  </offeringSalesAmounts>
  <investors><totalNumberAlreadyInvested>7</totalNumberAlreadyInvested>
  </investors>
 </offeringData>
</edgarSubmission>"""


class FakeDB:
    def __init__(self, have=()):
        self.have = set(have)
        self.updates: list[tuple] = []

    def execute_query(self, sql, params=None):
        if "FROM form_d_offerings" in sql:
            return [{"accn": a} for a in self.have
                    if a in (params or {}).get("a", [])]
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params or {}))
        if "INSERT INTO form_d_offerings" in sql:
            if params["a"] in self.have:
                return 0
            self.have.add(params["a"])
            return 1
        return 1


def test_feed_entries_parse():
    es = F._entries(_FEED)
    assert len(es) == 1
    e = es[0]
    assert e["cik"] == "2223334"
    assert e["accn"] == "0002223334-26-000001"
    assert e["accn_nodash"] == "000222333426000001"


def test_doc_parse_extracts_everything():
    row = F._parse_doc(_DOC, "2223334", "a1")
    assert row["issuer_name"] == "ACME AI INC."
    assert row["industry_group"] == "Technology"
    assert row["is_pooled_fund"] is False
    assert row["is_amendment"] is False
    assert row["offering_amount"] == 15e6
    assert row["amount_sold"] == 12.5e6
    assert row["amount_remaining"] == 2.5e6
    assert row["investor_count"] == 7
    assert row["state_or_country"] == "CA"
    assert row["city"] == "SAN FRANCISCO"
    assert row["persons"][0]["name"] == "JANE DOE"
    assert "Director" in row["persons"][0]["relationships"]
    assert row["persons"][1]["name"] == "BOB VENTURE"


def test_pooled_fund_flagged():
    row = F._parse_doc(
        _DOC.replace("Technology", "Pooled Investment Fund"),
        "1", "a1")
    assert row["is_pooled_fund"] is True


def test_run_stores_and_alerts_once(monkeypatch):
    monkeypatch.setattr(F, "feed", lambda: _FEED)
    monkeypatch.setattr(F, "document", lambda *a: _DOC)
    import app.database
    db = FakeDB()
    app.database.db = db
    out = F.run()
    assert out["stored"] == 1 and out["alerts"] == 1
    ins = [p for s, p in db.updates if "form_d_offerings" in s][0]
    assert ins["n"] == "ACME AI INC." and ins["sold"] == 12.5e6
    assert '"BOB VENTURE"' in ins["p"]
    al = [p for s, p in db.updates if "alert_items" in s][0]
    assert al["s"] == "D:2223334" and "ACME AI" in al["t"]
    out2 = F.run()          # second pass — accn dedupe
    assert out2["stored"] == 0


def test_alert_closed_intent_junk_split():
    """Deal-size floor (sold OR target) decides inclusion; sold<floor
    with a stated target alerts as 'intent to raise' — the pre-sale
    signal. A filing with NO money data at all is junk."""
    row = {"accn": "a1", "cik": "1", "issuer_name": "ACME",
           "industry_group": "Technology", "is_pooled_fund": False,
           "is_amendment": False, "offering_amount": 5e6,
           "investor_count": 3, "city": "SF", "state_or_country": "CA",
           "persons": []}
    cfg = {"formd.alert_min_sold": 100_000}
    db = FakeDB()
    # closed raise — sold >= floor
    assert F._alert(db, dict(row, amount_sold=250_000), cfg) is True
    # intent — filed with a $5M target, money not yet moved
    assert F._alert(db, dict(row, amount_sold=0), cfg) is True
    assert F._alert(db, dict(row, amount_sold=50_000), cfg) is True
    assert F._alert(db, dict(row, amount_sold=None), cfg) is True
    ins = [p for s, p in db.updates if "alert_items" in s]
    detail = __import__('json').loads(ins[-1]["d"])
    assert detail["intent"] is True
    assert "intent to raise" in ins[-1]["t"]
    # junk — no sold, no target, dust target — none of it is a lead
    assert F._alert(db, dict(row, amount_sold=None,
                             offering_amount=None), cfg) is False
    assert F._alert(db, dict(row, amount_sold=0,
                             offering_amount=20_000), cfg) is False
