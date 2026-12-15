"""formd_backfill — bulk-load Reg D issuers from SEC quarterly datasets.

SEC flattens every Form D filing into quarterly ZIPs of TSVs
(FORMDSUBMISSION + ISSUERS + OFFERING + RELATEDPERSONS) — the same
structured fields the live feed parses from XML, pre-extracted since
2008. This loader seeds form_d_offerings for a state list so the
private-company radar covers a region without waiting on live filings.

Sources tried in order (the path has moved over the years):
  /files/structureddata/data/form-d-data-sets/{q}_d.zip   (current)
  /files/datastandardsinnovation/data/form-d-data-sets/{q}_d.zip
  /files/data/form-d-data-sets/{q}_d.zip

Column names differ across dataset vintages (some ALLCAPS, some
underscored) — headers are normalized then resolved by alias, so a
schema tweak degrades a field to NULL rather than killing the load.

Backfills never alert — history isn't an inbox event. Amendments
(D/A) are stored flagged; leaderboards exclude them by convention.
"""
from __future__ import annotations

import csv
import io
import logging
import re
import zipfile
from datetime import date
from typing import Optional

from app.signals.formd_scan import _store

logger = logging.getLogger(__name__)

_URLS = (
    "https://www.sec.gov/files/structureddata/data/"
    "form-d-data-sets/{q}_d.zip",
    "https://www.sec.gov/files/datastandardsinnovation/data/"
    "form-d-data-sets/{q}_d.zip",
    "https://www.sec.gov/files/data/form-d-data-sets/{q}_d.zip",
)
_DEFAULT_STATES = ("CA", "NY")
_BACKFILL_QUARTERS = 2            # default: seed the last 6 months


# -- fetching ----------------------------------------------------------------

def _http_bytes(url: str) -> Optional[bytes]:
    from app.providers import sec_edgar
    r = sec_edgar._get(url, timeout=120)
    return r.content if r is not None else None


def fetch_quarter(quarter: str) -> Optional[bytes]:
    """'2026q3' → zip bytes, trying known URL roots."""
    for tpl in _URLS:
        b = _http_bytes(tpl.format(q=quarter))
        if b and b[:2] == b"PK":
            return b
    logger.warning("formd backfill: %s not found at known roots",
                   quarter)
    return None


def _recent_quarters(n: int) -> list[str]:
    y, m = date.today().year, date.today().month
    q = (m - 1) // 3 + 1
    out = []
    while len(out) < n:
        q -= 1
        if q == 0:
            y, q = y - 1, 4
        out.append(f"{y}q{q}")
    return out


# -- TSV parsing --------------------------------------------------------------

def _norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


_COLS = {
    "accn": ["ACCESSIONNUMBER", "ACCESSIONNO"],
    "sub_type": ["SUBMISSIONTYPE"],
    "filing_date": ["FILINGDATE", "FILINGDATETIME"],
    "cik": ["CIK", "ISSUERCIK", "ISSUERKEY"],
    "name": ["ENTITYNAME", "ISSUERNAME", "COMPANYNAME"],
    "entity_type": ["ENTITYTYPE"],
    "city": ["CITY"],
    "state": ["STATEORCOUNTRY", "STATE", "STATECODE"],
    "year_inc": ["YEAROFINCVALUE", "YEAROFINC", "YEARINCORPORATED"],
    "industry": ["INDUSTRYGROUPTYPE", "INDUSTRYGROUP"],
    "revenue": ["REVENUERANGE", "ISSUERSIZEREVENUERANGE"],
    "offer": ["TOTALOFFERINGAMOUNT", "OFFERINGAMOUNT"],
    "sold": ["TOTALAMOUNTSOLD", "AMOUNTSOLD"],
    "remaining": ["TOTALREMAINING", "REMAINING"],
    "investors": ["TOTALNUMBERALREADYINVESTED", "NUMBERINVESTORS"],
    "first": ["FIRSTNAME", "PERSONFIRSTNAME"],
    "last": ["LASTNAME", "PERSONLASTNAME"],
    "rel": ["RELATIONSHIP", "RELATIONSHIPS", "PERSONRELATIONSHIP"],
    "rel1": ["RELATIONSHIP1"],
    "rel2": ["RELATIONSHIP2"],
    "rel3": ["RELATIONSHIP3"],
    "rel_clar": ["RELATIONSHIPCLARIFICATION"],
    "middle": ["MIDDLENAME"],
    "phone": ["ISSUERPHONENUMBER", "PHONENUMBER", "PHONE"],
    "street1": ["STREET1"],
    "street2": ["STREET2"],
    "zip": ["ZIPCODE", "ZIP"],
    "sic": ["SICCODE", "SIC"],
    "exemptions": ["FEDERALEXEMPTIONSITEMSLIST", "EXEMPTIONSLIST"],
    "prev_accn": ["PREVIOUSACCESSIONNUMBER"],
    "sale_date": ["SALEDATE", "DATEOFFIRSTSALEVALUE"],
    "min_invest": ["MINIMUMINVESTMENTACCEPTED"],
    "equity": ["ISEQUITYTYPE"],
    "debt": ["ISDEBTTYPE"],
    "option": ["ISOPTIONTOACQUIRETYPE"],
    "recip": ["RECIPIENTNAME"],
    "recip_bd": ["ASSOCIATEDBDNAME", "ASSOCIATEDBD"],
}


def _resolve(header: list[str]) -> dict[str, Optional[int]]:
    """Header → column-index map for the fields we care about."""
    normed = [_norm(h) for h in header]
    out = {}
    for field, aliases in _COLS.items():
        out[field] = next(
            (i for i, h in enumerate(normed) if h in aliases), None)
    return out


def _cell(row: list[str], idx: Optional[int]) -> Optional[str]:
    if idx is None or idx >= len(row):
        return None
    v = (row[idx] or "").strip()
    return v or None


def _num(v: Optional[str]) -> Optional[float]:
    if not v or v.lower() in ("indefinite", "n/a"):
        return None
    try:
        return float(re.sub(r"[$,\s]", "", v))
    except ValueError:
        return None


def _rows(buf: bytes) -> tuple[dict, list[list[str]]]:
    """TSV bytes → (col-index map, data rows)."""
    rd = csv.reader(io.StringIO(buf.decode("utf-8", "replace")),
                    delimiter="\t")
    rows = [r for r in rd if any(c.strip() for c in r)]
    if not rows:
        return {}, []
    return _resolve(rows[0]), rows[1:]


def _member(zf: zipfile.ZipFile, key: str) -> Optional[bytes]:
    for n in zf.namelist():
        if n.lower().endswith(".tsv") and key in n.lower():
            return zf.read(n)
    return None


def _load_zip(zf: zipfile.ZipFile,
              states: tuple[str, ...]) -> list[dict]:
    """One quarterly zip → form_d_offerings row dicts for `states`."""
    subs = _member(zf, "submission")
    issuers = _member(zf, "issuer")
    if not subs or not issuers:
        logger.warning("formd zip missing submission/issuer tsv")
        return []
    sc, srows = _rows(subs)
    ic, irows = _rows(issuers)
    sub = {}
    for r in srows:
        a = _cell(r, sc.get("accn"))
        if a:
            sub[a] = {"type": (_cell(r, sc.get("sub_type")) or "D"),
                      "date": _cell(r, sc.get("filing_date")),
                      "sic": _cell(r, sc.get("sic"))}
    # offering facts — one row per accession
    offer = {}
    ob = _member(zf, "offering")
    if ob:
        oc, orows = _rows(ob)
        for r in orows:
            a = _cell(r, oc.get("accn"))
            if a:
                offer[a] = r, oc
    # related persons — many rows per accession; each person row
    # carries their own address + up to 3 relationship slots
    persons: dict[str, list[dict]] = {}
    pb = _member(zf, "related")
    if pb:
        pc, prows = _rows(pb)
        for r in prows:
            a = _cell(r, pc.get("accn"))
            name = " ".join(filter(None, [
                _cell(r, pc.get("first")),
                _cell(r, pc.get("middle")),
                _cell(r, pc.get("last"))]))
            if not (a and name):
                continue
            rels = [x.strip() for x in re.split(
                r"[,;]", _cell(r, pc.get("rel")) or "") if x.strip()]
            for rk in ("rel1", "rel2", "rel3"):
                v = _cell(r, pc.get(rk))
                if v and v not in rels:
                    rels.append(v)
            clar = _cell(r, pc.get("rel_clar"))
            if clar:
                rels.append(clar)
            geo = " ".join(filter(None, [_cell(r, pc.get("city")),
                                         _cell(r, pc.get("state"))]))
            bucket = persons.setdefault(a, [])
            for p in bucket:
                if p["name"] == name:
                    p["relationships"] = sorted(
                        set(p["relationships"]) | set(rels))
                    break
            else:
                bucket.append({"name": name, "relationships": rels,
                               "geo": geo or None})
    # placement agents / broker-dealers — who ran the raise
    recips: dict[str, list[dict]] = {}
    rb = _member(zf, "recipient")
    if rb:
        qc, qrows = _rows(rb)
        for r in qrows:
            a = _cell(r, qc.get("accn"))
            nm = _cell(r, qc.get("recip"))
            if a and nm:
                recips.setdefault(a, []).append(
                    {"name": nm, "bd": _cell(r, qc.get("recip_bd"))})
    want = {s.upper() for s in states}
    # "ALL" (or an empty list) disables the state gate entirely
    scoped = bool(want) and "ALL" not in want
    out = []
    for r in irows:
        a = _cell(r, ic.get("accn"))
        st = (_cell(r, ic.get("state")) or "").upper()
        if not a or (scoped and st not in want):
            continue
        orow, oc = offer.get(a, ([], {}))
        industry = _cell(orow, oc.get("industry"))
        s = sub.get(a, {})
        kinds = [k for k, col in (("equity", "equity"), ("debt", "debt"),
                                 ("option", "option"))
                 if (_cell(orow, oc.get(col)) or "").lower() == "true"]
        out.append({
            "cik": _cell(r, ic.get("cik")) or "0",
            "accn": a,
            "issuer_name": _cell(r, ic.get("name")) or "UNKNOWN",
            "entity_type": _cell(r, ic.get("entity_type")),
            "industry_group": industry,
            "phone": _cell(r, ic.get("phone")),
            "street1": _cell(r, ic.get("street1")),
            "street2": _cell(r, ic.get("street2")),
            "zip_code": _cell(r, ic.get("zip")),
            "sic_code": s.get("sic"),
            "exemptions": _cell(orow, oc.get("exemptions")),
            "deal_types": ",".join(kinds) or None,
            "previous_accn": _cell(orow, oc.get("prev_accn")),
            "sale_date": (_cell(orow, oc.get("sale_date"))
                          or "")[:10] or None,
            "min_investment": _num(_cell(orow, oc.get("min_invest"))),
            "recipients": recips.get(a, []),
            "is_pooled_fund": bool(
                industry and "pooled investment" in industry.lower()),
            "is_amendment": "A" in (s.get("type") or "D").upper()
                            and "/" in (s.get("type") or ""),
            "offering_amount": _num(_cell(orow, oc.get("offer"))),
            "amount_sold": _num(_cell(orow, oc.get("sold"))),
            "amount_remaining": _num(_cell(orow, oc.get("remaining"))),
            "investor_count": int(
                _num(_cell(orow, oc.get("investors"))) or 0) or None,
            "revenue_range": _cell(orow, oc.get("revenue")),
            "city": _cell(r, ic.get("city")),
            "state_or_country": st,
            "year_of_inc": _cell(r, ic.get("year_inc")),
            "persons": persons.get(a, [])[:20],
            "filing_date": (s.get("date") or "")[:10] or None,
        })
    return out


# -- entry point --------------------------------------------------------------

def run(*, states: Optional[tuple[str, ...]] = None,
        quarters: Optional[list[str]] = None,
        zip_path: Optional[str] = None,
        zip_bytes: Optional[bytes] = None) -> dict:
    """Load Form D issuers for `states` from quarterly dataset zips.
    Sources: explicit zip_bytes > zip_path > quarter downloads
    (default: last _BACKFILL_QUARTERS). Dedupe by accn — re-runs are
    safe, and live-feed rows already stored are never overwritten."""
    from app.database import db
    from app.signals import business_cfg
    if not states:
        states = tuple(business_cfg.get(db, "formd.states")
                       or _DEFAULT_STATES)
    zips: list[tuple[str, bytes]] = []
    if zip_bytes:
        zips.append(("inline", zip_bytes))
    elif zip_path:
        with open(zip_path, "rb") as f:
            zips.append((zip_path, f.read()))
    else:
        for q in (quarters or _recent_quarters(_BACKFILL_QUARTERS)):
            b = fetch_quarter(q)
            if b:
                zips.append((q, b))
    inserted = matched = 0
    detail = []
    for label, b in zips:
        try:
            zf = zipfile.ZipFile(io.BytesIO(b))
        except zipfile.BadZipFile:
            logger.warning("formd backfill %s: bad zip", label)
            continue
        rows = _load_zip(zf, states)
        n = 0
        for row in rows:
            if _store(db, row, None):
                n += 1
        matched += len(rows)
        inserted += n
        detail.append({"src": label, "matched": len(rows),
                       "inserted": n})
    return {"status": "ok", "states": list(states),
            "sources": detail, "matched": matched,
            "inserted": inserted}
