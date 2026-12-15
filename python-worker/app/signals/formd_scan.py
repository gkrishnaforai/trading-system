"""formd_scan — Regulation D private-offering radar.

Form D is the cheapest high-value dataset on EDGAR: every private
placement filed within 15 days of first sale, submitted as clean
standardized XML — no LLM anywhere in this module.

Two fetches per filing:
  1. getcurrent atom feed (type=D) — the daily discovery surface;
     each entry carries cik + accession in its index href.
  2. primary_doc.xml — the structured submission: issuer entityType,
     industryGroupType, offering/sold/remaining amounts, investor
     count, and relatedPersonsInfo (officers + directors — the
     board-seat names recruiters and analysts want).

Pooled investment funds are stored but flagged — VC firms raising
their own fund are a DIFFERENT signal ("dry powder"), not a startup
raise. Private issuers have no ticker: alert symbol is 'D:{cik}' —
unmistakable, never collides with the equities universe.

Dedupe: UNIQUE(accn) — the feed re-lists amendments and recent
entries; re-runs are confirmations, never duplicates.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import xml.etree.ElementTree as ET
from typing import Optional

logger = logging.getLogger(__name__)

_FEED = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent"
         "&type=D&owner=include&count=100&output=atom")
_ARCHIVES = ("https://www.sec.gov/Archives/edgar/data/{cik}/"
             "{accn_nodash}/primary_doc.xml")
_ATOM = "{http://www.w3.org/2005/Atom}"

_MAX_DOCS = 40               # daily cap — a busy day files ~150 Ds


# -- HTTP seams (tests monkeypatch these) -----------------------------------

def _http(url: str) -> Optional[str]:
    from app.providers import sec_edgar
    r = sec_edgar._get(url)
    return r.text if r is not None else None


def feed() -> Optional[str]:
    return _http(_FEED)


def document(cik: str, accn_nodash: str) -> Optional[str]:
    return _http(_ARCHIVES.format(cik=cik.lstrip("0") or "0",
                                  accn_nodash=accn_nodash))


# -- parsing -----------------------------------------------------------------

def _entries(atom: str) -> list[dict]:
    """getcurrent atom → [{cik, accn, accn_nodash, title, updated}]."""
    out = []
    try:
        root = ET.fromstring(atom)
    except ET.ParseError as exc:
        logger.warning("formd feed parse: %s", exc)
        return out
    for e in root.findall(f"{_ATOM}entry"):
        link = e.find(f"{_ATOM}link")
        href = link.get("href") if link is not None else ""
        m = re.search(r"/data/(\d+)/", href or "")
        idm = re.search(r"accession-number=([\d-]+)",
                        (e.findtext(f"{_ATOM}id") or ""))
        accn = idm.group(1) if idm else None
        if not (m and accn):
            continue
        out.append({
            "cik": m.group(1),
            "accn": accn,
            "accn_nodash": accn.replace("-", ""),
            "title": (e.findtext(f"{_ATOM}title") or "").strip(),
            "updated": e.findtext(f"{_ATOM}updated"),
            "url": href})
    return out


def _text(el: Optional[ET.Element], path: str) -> Optional[str]:
    if el is None:
        return None
    v = el.findtext(path)
    return v.strip() if v and v.strip() else None


def _num(v: Optional[str]) -> Optional[float]:
    if v is None or v.lower() in ("indefinite", "n/a"):
        return None
    try:
        return float(v.replace(",", ""))
    except (ValueError, AttributeError):
        return None


def _parse_doc(xml: str, cik: str, accn: str) -> Optional[dict]:
    """primary_doc.xml → one form_d_offerings row dict."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        logger.warning("formd doc parse %s: %s", accn, exc)
        return None
    issuer = root.find(".//primaryIssuer")
    if issuer is None:
        return None
    addr = issuer.find("issuerAddress")
    persons = []
    for p in root.findall(".//relatedPersonInfo"):
        name = " ".join(filter(None, [
            _text(p, "relatedPersonName/firstName"),
            _text(p, "relatedPersonName/middleName"),
            _text(p, "relatedPersonName/lastName")]))
        rels = [r.text.strip() for r in
                p.findall(".//relationship")
                if r.text and r.text.strip()]
        clar = (_text(p, "relationshipClarification")
                or _text(p, "relationship/relationshipClarification"))
        if clar:
            rels.append(clar)
        geo = " ".join(filter(None, [
            _text(p, "relatedPersonAddress/city"),
            _text(p, "relatedPersonAddress/stateOrCountry")]))
        if name and not re.match(r"(?i)^(n/a|none)\b", name):
            persons.append({"name": name, "relationships": rels,
                            "geo": geo or None})
    offering = root.find(".//offeringData")
    amounts = offering.find("offeringSalesAmounts") \
        if offering is not None else None
    new_or_filing = offering.find("typeOfFiling/newOrFiling") \
        if offering is not None else None
    industry = _text(root, ".//industryGroupType")
    exs = [i.text.strip() for i in
           root.findall(".//federalExemptionsExclusions/item")
           if i.text and i.text.strip()]
    secs = offering.find("typesOfSecuritiesOffered") \
        if offering is not None else None
    kinds = [k for k, tag in (("equity", "isEquityType"),
                              ("debt", "isDebtType"),
                              ("option", "isOptionToAcquireType"))
             if (_text(secs, tag) or "").lower() == "true"]
    recips = [{"name": _text(r, "recipientName"),
               "bd": _text(r, "associatedBDName")}
              for r in root.findall(".//recipients/recipient")]
    return {
        "phone": _text(issuer, "issuerPhoneNumber"),
        "street1": _text(addr, "street1"),
        "street2": _text(addr, "street2"),
        "zip_code": _text(addr, "zipCode"),
        "sic_code": _text(root, ".//sicCode"),
        "exemptions": ",".join(exs) or None,
        "deal_types": ",".join(kinds) or None,
        "previous_accn": _text(root, ".//previousAccessionNumber"),
        "sale_date": _text(root,
                           ".//typeOfFiling/dateOfFirstSale/value"),
        "min_investment": _num(_text(
            offering, "minimumInvestmentAccepted")),
        "recipients": [r for r in recips if r.get("name")],
        "cik": cik,
        "accn": accn,
        "issuer_name": _text(issuer, "entityName") or "UNKNOWN",
        "entity_type": _text(issuer, "entityType"),
        "industry_group": industry,
        "is_pooled_fund": bool(industry and
                               "pooled investment" in industry.lower()),
        "is_amendment": bool(new_or_filing is not None and
                             new_or_filing.get("isAmendment") == "true"),
        "offering_amount": _num(_text(amounts, "totalOfferingAmount")),
        "amount_sold": _num(_text(amounts, "totalAmountSold")),
        "amount_remaining": _num(_text(amounts, "totalRemaining")),
        "investor_count": int(_num(_text(
            offering, "investors/totalNumberAlreadyInvested")) or 0)
            or None,
        "revenue_range": _text(offering, "issuerSize/revenueRange"),
        "city": _text(addr, "city"),
        "state_or_country": _text(addr, "stateOrCountry"),
        "year_of_inc": _text(issuer, "yearOfInc/value")
                       or _text(issuer, "yearOfInc/overFiveYears"),
        "persons": persons[:20],
    }


# -- persistence -------------------------------------------------------------

def _store(db, row: dict, filed_at: Optional[str]) -> bool:
    res = db.execute_update(
        "INSERT INTO form_d_offerings (cik, accn, issuer_name,"
        " entity_type, industry_group, is_pooled_fund, is_amendment,"
        " offering_amount, amount_sold, amount_remaining,"
        " investor_count, revenue_range, city, state_or_country,"
        " year_of_inc, persons, filing_date, filed_at,"
        " phone, street1, street2, zip_code, sic_code, exemptions,"
        " deal_types, previous_accn, sale_date, min_investment,"
        " recipients) VALUES"
        " (:cik,:a,:n,:et,:ig,:pf,:am,:oa,:sold,:rem,:ic,:rr,:city,:st,"
        " :yi,CAST(:p AS jsonb),:fd,:fa,"
        " :ph,:s1,:s2,:zp,:sic,:ex,:dt,:pa,:sd,:mi,CAST(:rc AS jsonb))"
        " ON CONFLICT (accn) DO NOTHING",
        {"cik": row["cik"], "a": row["accn"], "n": row["issuer_name"],
         "et": row["entity_type"], "ig": row["industry_group"],
         "pf": row["is_pooled_fund"], "am": row["is_amendment"],
         "oa": row["offering_amount"], "sold": row["amount_sold"],
         "rem": row["amount_remaining"], "ic": row["investor_count"],
         "rr": row["revenue_range"], "city": row["city"],
         "st": row["state_or_country"], "yi": row["year_of_inc"],
         "p": json.dumps(row.get("persons") or []),
         "fd": row.get("filing_date"), "fa": filed_at,
         "ph": row.get("phone"), "s1": row.get("street1"),
         "s2": row.get("street2"), "zp": row.get("zip_code"),
         "sic": row.get("sic_code"), "ex": row.get("exemptions"),
         "dt": row.get("deal_types"), "pa": row.get("previous_accn"),
         "sd": row.get("sale_date"), "mi": row.get("min_investment"),
         "rc": json.dumps(row.get("recipients") or [])})
    return res > 0


def _alert(db, row: dict, cfg: Optional[dict] = None) -> bool:
    """alert_items write — respects business_config: pooled-fund
    alerts are a separate signal an admin can mute, and
    alert_min_sold floors the DEAL size (sold or stated target).

    Three classes on one stream:
      closed raise — sold >= floor (a funded company)
      intent       — filed to raise with a target but hasn't sold
                     yet (the pre-money signal Crunchbase can't see)
      junk         — no sold and no target; not a lead, never writes
    """
    cfg = cfg or {}
    if row["is_pooled_fund"] and not cfg.get("formd.alert_pooled", True):
        return False
    floor = float(cfg.get("formd.alert_min_sold") or 0)
    sold = row.get("amount_sold")
    offer = row.get("offering_amount")
    deal = max(float(sold or 0), float(offer or 0))
    if deal < floor:
        return False
    intent = float(sold or 0) < floor          # filed, not yet sold
    fp = hashlib.sha1(f"formd:{row['accn']}".encode()).hexdigest()[:32]
    amt = (f"${sold/1e6:,.1f}M sold" if sold
           else (f"targeting ${float(offer)/1e6:,.1f}M" if offer
                 else "offering disclosed"))
    kind = ("fund raise" if row["is_pooled_fund"]
            else "intent to raise" if intent else "private raise")
    geo = " ".join(filter(None, [row.get("city"),
                                 row.get("state_or_country")]))
    db.execute_update(
        "INSERT INTO alert_items (symbol, event_type, direction,"
        " materiality, title, detail, fingerprint, source,"
        " source_timestamp, status, priority_score) VALUES"
        " (:s,'form_d','UP','MEDIUM',:t,CAST(:d AS jsonb),:fp,"
        " 'formd_scan',now(),'new',110)"
        " ON CONFLICT (fingerprint) DO NOTHING",
        {"s": f"D:{row['cik']}", "fp": fp,
         "t": f"Form D — {row['issuer_name'][:60]}: {amt} ({kind})",
         "d": json.dumps({
             "cik": row["cik"], "accn": row["accn"],
             "issuer": row["issuer_name"],
             "industry": row["industry_group"],
             "pooled": row["is_pooled_fund"],
             "amendment": row["is_amendment"],
             "offering": row["offering_amount"],
             "sold": row["amount_sold"],
             "intent": intent,
             "investors": row["investor_count"],
             "geo": geo or None,
             "persons": [p["name"] for p in row["persons"]][:8]})})
    return True


# -- entry point --------------------------------------------------------------

def run(*, max_docs: int = _MAX_DOCS) -> dict:
    """Poll the D/D-A feed, parse each new filing's XML, ledger it,
    alert once. Idempotent — accn dedupe makes re-runs safe."""
    from app.database import db
    from app.signals import business_cfg
    cfg = business_cfg.load(db)
    atom = feed()
    if not atom:
        return {"status": "feed_unavailable"}
    entries = _entries(atom)
    if not entries:
        return {"status": "empty", "entries": 0}
    have = {r["accn"] for r in (db.execute_query(
        "SELECT accn FROM form_d_offerings"
        " WHERE accn = ANY(:a)",
        {"a": [e["accn"] for e in entries]}) or [])}
    todo = [e for e in entries if e["accn"] not in have][:max_docs]
    stored = alerted = 0
    for e in todo:
        xml = document(e["cik"], e["accn_nodash"])
        if not xml:
            continue
        row = _parse_doc(xml, e["cik"], e["accn"])
        if not row:
            continue
        row["filing_date"] = (e["updated"] or "")[:10] or None
        if _store(db, row, e["updated"]):
            stored += 1
            if _alert(db, row, cfg):
                alerted += 1
    return {"status": "ok", "entries": len(entries),
            "new": len(todo), "stored": stored, "alerts": alerted}
