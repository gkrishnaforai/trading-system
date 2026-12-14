"""formd_backfill — SEC quarterly dataset loader.

Pinned behaviours:
  A. TSV join — submission + issuer + offering + persons merge by accn
  B. state filter — only requested states land
  C. flags — pooled funds + amendments tagged correctly
  D. dedupe — accn re-runs insert nothing
"""
from __future__ import annotations

import io
import zipfile

from app.signals import formd_backfill as B


def _tsv(header: str, *rows: str) -> str:
    return "\n".join([header, *rows]) + "\n"


def _zip() -> bytes:
    subs = _tsv(
        "ACCESSION_NUMBER\tSUBMISSION_TYPE\tFILING_DATE",
        "0001-26-000001\tD\t2026-06-15",
        "0002-26-000002\tD\t2026-06-16",
        "0003-26-000003\tD/A\t2026-06-17",
        "0004-26-000004\tD\t2026-06-18")
    issuers = _tsv(
        "ACCESSION_NUMBER\tCIK\tENTITY_NAME\tENTITY_TYPE\tCITY\t"
        "STATEORCOUNTRY\tYEAROFINC_VALUE",
        "0001-26-000001\t111\tACME AI INC.\tCorporation\t"
        "SAN FRANCISCO\tCA\t2023",
        "0002-26-000002\t222\tBETA FUND LP\tLimited Partnership\t"
        "NEW YORK\tNY\t2020",
        "0003-26-000003\t333\tGAMMA BIO INC.\tCorporation\tBOSTON\tMA\t2019",
        "0004-26-000004\t444\tDELTA LABS\tLLC\tBROOKLYN\tNY\t2024")
    offering = _tsv(
        "ACCESSION_NUMBER\tINDUSTRYGROUPTYPE\tREVENUERANGE\t"
        "TOTALOFFERINGAMOUNT\tTOTALAMOUNTSOLD\tTOTALREMAINING\t"
        "TOTALNUMBERALREADYINVESTED",
        "0001-26-000001\tTechnology\t$1-$1,000,000\t15000000\t"
        "12500000\t2500000\t7",
        "0002-26-000002\tPooled Investment Fund\tDeclined to Disclose\t"
        "50000000\t5000000\t45000000\t3",
        "0003-26-000003\tBiotechnology\tNo Revenues\t2000000\t"
        "2000000\t0\t2",
        "0004-26-000004\tTechnology\t$1-$1,000,000\t800000\t400000\t"
        "400000\t1")
    persons = _tsv(
        "ACCESSION_NUMBER\tFIRSTNAME\tLASTNAME\tRELATIONSHIP",
        "0001-26-000001\tJANE\tDOE\tExecutive Officer",
        "0001-26-000001\tJANE\tDOE\tDirector",
        "0001-26-000001\tBOB\tVENTURE\tDirector")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("FORMDSUBMISSION.tsv", subs)
        z.writestr("ISSUERS.tsv", issuers)
        z.writestr("OFFERING.tsv", offering)
        z.writestr("RELATEDPERSONS.tsv", persons)
    return buf.getvalue()


class FakeDB:
    def __init__(self):
        self.have: set = set()
        self.updates: list[tuple] = []

    def execute_query(self, sql, params=None):
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params or {}))
        if "INSERT INTO form_d_offerings" in sql:
            if params["a"] in self.have:
                return 0
            self.have.add(params["a"])
            return 1
        return 1


def test_load_zip_filters_states_and_joins():
    zf = zipfile.ZipFile(io.BytesIO(_zip()))
    rows = B._load_zip(zf, ("CA", "NY"))
    assert len(rows) == 3              # MA (GAMMA BIO) excluded
    acme = rows[0]
    assert acme["issuer_name"] == "ACME AI INC."
    assert acme["industry_group"] == "Technology"
    assert acme["is_pooled_fund"] is False
    assert acme["is_amendment"] is False
    assert acme["amount_sold"] == 12.5e6
    assert acme["investor_count"] == 7
    assert acme["state_or_country"] == "CA"
    assert acme["filing_date"] == "2026-06-15"
    jane = [p for p in acme["persons"] if p["name"] == "JANE DOE"][0]
    assert set(jane["relationships"]) == {"Executive Officer",
                                          "Director"}
    beta = rows[1]
    assert beta["is_pooled_fund"] is True
    assert beta["issuer_name"] == "BETA FUND LP"
    delta = rows[2]
    assert delta["issuer_name"] == "DELTA LABS"


def test_amendment_flagged():
    zf = zipfile.ZipFile(io.BytesIO(_zip()))
    rows = B._load_zip(zf, ("MA",))     # GAMMA BIO is the D/A filer
    assert len(rows) == 1
    assert rows[0]["is_amendment"] is True


def test_run_inserts_and_dedupes(monkeypatch):
    import app.database
    db = FakeDB()
    app.database.db = db
    out = B.run(states=("CA", "NY"), zip_bytes=_zip())
    assert out["matched"] == 3 and out["inserted"] == 3
    ins = [p for s, p in db.updates if "form_d_offerings" in s]
    assert len(ins) == 3
    assert {p["st"] for p in ins} == {"CA", "NY"}
    out2 = B.run(states=("CA", "NY"), zip_bytes=_zip())
    assert out2["inserted"] == 0       # accn dedupe holds
