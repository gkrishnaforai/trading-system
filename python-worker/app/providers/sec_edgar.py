"""SEC EDGAR provider — free, authoritative US-filings data.

Three reads we need:
  company_tickers.json  ticker → CIK (cached in-process for the run)
  companyfacts          all XBRL facts ever filed (RPO, goodwill,
                        acquisition cash, share counts — things FMP
                        doesn't carry)
  submissions           recent filing index → 8-K exhibit documents

Fair-use: SEC asks for a declared User-Agent and ≤10 req/s. We send a
project UA and self-throttle to ~4 req/s — this job is patient, not
fast. Everything here is read-only public data; no auth.
"""
from __future__ import annotations

import html as _html
import json
import logging
import re
import threading
import time
from typing import Any, Optional

import requests

logger = logging.getLogger(__name__)

import os

# SEC rejects UAs with placeholder contacts (admin@localhost → 403)
# — the address doesn't need to be yours, but it must parse like one.
_UA = os.getenv("SEC_USER_AGENT",
                "EquityZoom/1.0 research@equityzoom.io")
_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
_SUBS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
_DOC_URL = ("https://www.sec.gov/Archives/edgar/data/{cik}/"
            "{acc_nodash}/{name}")

_session = requests.Session()
_session.headers.update({"User-Agent": _UA,
                         "Accept-Encoding": "gzip, deflate"})

_lock = threading.Lock()
_last_req = 0.0
_MIN_GAP = 0.25                    # ~4 req/s, well under the 10/s cap

_cik_cache: dict[str, str] = {}


def _get(url: str, timeout: int = 30) -> Optional[requests.Response]:
    """The ONLY way EDGAR HTTP leaves this codebase — one session,
    one throttle, the shared breaker + fetch_failures ledger. 4xx is
    a routine miss (filing absent/moved); exceptions and 5xx are
    provider health and get ledgered."""
    global _last_req
    from app.utils.http_resilience import breaker, fail
    if not breaker("sec_edgar").allow():
        logger.debug("edgar breaker open — skipping %s", url)
        return None
    with _lock:
        wait = _MIN_GAP - (time.monotonic() - _last_req)
        if wait > 0:
            time.sleep(wait)
        _last_req = time.monotonic()
    try:
        r = _session.get(url, timeout=timeout)
        if r.status_code == 200:
            breaker("sec_edgar").success()
            return r
        if r.status_code >= 500:
            fail("sec_edgar", url,
                 RuntimeError(f"HTTP {r.status_code}"))
        else:
            logger.debug("edgar %s → %s", url, r.status_code)
    except Exception as exc:
        fail("sec_edgar", url, exc)
        logger.debug("edgar %s failed: %s", url, exc)
    return None


def cik_for(symbol: str) -> Optional[str]:
    """Ticker → zero-padded 10-digit CIK. The ticker map is ~2MB and
    changes rarely — one fetch per process."""
    sym = symbol.upper().strip()
    if sym in _cik_cache:
        return _cik_cache[sym]
    if not _cik_cache:
        r = _get(_TICKERS_URL, timeout=60)
        if not r:
            return None
        try:
            for row in r.json().values():
                t = str(row.get("ticker") or "").upper()
                cik = str(row.get("cik_str") or "").zfill(10)
                if t and cik:
                    _cik_cache[t] = cik
        except Exception as exc:
            logger.debug("edgar ticker map parse: %s", exc)
            return None
    return _cik_cache.get(sym)


def company_facts(symbol: str) -> Optional[dict]:
    """Full XBRL companyfacts blob (us-gaap + dei namespaces)."""
    cik = cik_for(symbol)
    if not cik:
        return None
    r = _get(_FACTS_URL.format(cik=cik), timeout=60)
    try:
        return r.json() if r else None
    except Exception:
        return None


def submissions(symbol: str, include_older: bool = False) -> Optional[dict]:
    """Full filings index for one issuer — the event log the spine
    keys off. Returns {cik, events: [...]} where each event carries
    accession, form, filing/acceptance dates, report period, primary
    doc and items. include_older pulls the paginated `filings.files`
    chunks for issuers whose `recent` (>1000 rows) doesn't reach back
    far enough — almost every filer's 2y window lives in `recent`."""
    cik = cik_for(symbol)
    if not cik:
        return None
    r = _get(_SUBS_URL.format(cik=cik), timeout=60)
    if not r:
        return None
    try:
        subs = r.json()
    except Exception:
        return None
    events: list[dict] = []

    def _emit(block: dict) -> None:
        forms = block.get("form", [])
        accs = block.get("accessionNumber", [])
        fdates = block.get("filingDate", [])
        adts = block.get("acceptanceDateTime", [])
        rdates = block.get("reportDate", [])
        pdocs = block.get("primaryDocument", [])
        pdescs = block.get("primaryDocDescription", [])
        items_l = block.get("items", [])
        for i, form in enumerate(forms):
            acc = str(accs[i]) if i < len(accs) else None
            if not acc:
                continue
            events.append({
                "accession_number": acc,
                "form": form,
                "filing_date": fdates[i] if i < len(fdates) else None,
                "acceptance_datetime": adts[i] if i < len(adts) else None,
                "report_period": rdates[i] if i < len(rdates) else None,
                "primary_document": (pdocs[i] if i < len(pdocs) else None),
                "primary_doc_description":
                    (pdescs[i] if i < len(pdescs) else None),
                "items": items_l[i] if i < len(items_l) else None,
            })

    filings = subs.get("filings", {})
    _emit(filings.get("recent", {}) or {})
    if include_older:
        for f in filings.get("files", []) or []:
            name = f.get("name")
            if not name:
                continue
            fr = _get(f"https://data.sec.gov/submissions/{name}",
                      timeout=60)
            if fr:
                try:
                    _emit(fr.json())
                except Exception:
                    pass
    # entity-level identity — SIC is the cohort key for Phase D
    entity = {"name": subs.get("name"),
              "sic": subs.get("sic"),
              "sic_description": subs.get("sicDescription"),
              "fy_end": subs.get("fiscalYearEnd"),
              "entity_type": subs.get("entityType")}
    return {"cik": cik, "events": events, "entity": entity}


def _extract_text(html: str) -> str:
    """Filing HTML → readable text. Inline-XBRL tags carry the facts
    as attributes; we want the visible prose."""
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html,
               flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    # html.unescape handles ALL entities — named AND numeric. EDGAR's
    # iXBRL emits &#160; for nbsp; a whack-a-mole replace list missed
    # it, and \s+ never matched the entity text — silently breaking
    # section splitting on real filings.
    t = _html.unescape(t)
    return re.sub(r"\s+", " ", t).strip()


def recent_8k_releases(symbol: str, days: int = 120,
                       max_filings: int = 3) -> list[dict]:
    """Recent 8-K filings carrying item 2.02 (results of operations) —
    the earnings-release event. Returns [{accession, filed, url, text}]
    with the EX-99 press-release text extracted where findable."""
    cik = cik_for(symbol)
    if not cik:
        return []
    r = _get(_SUBS_URL.format(cik=cik))
    if not r:
        return []
    try:
        subs = r.json()
        recent = subs.get("filings", {}).get("recent", {})
    except Exception:
        return []
    forms = recent.get("form", [])
    items = recent.get("items", [])
    dates = recent.get("filingDate", [])
    accs = recent.get("accessionNumber", [])
    docs = recent.get("primaryDocument", [])

    from datetime import date, timedelta
    cutoff = date.today() - timedelta(days=days)
    out: list[dict] = []
    for i, form in enumerate(forms):
        if len(out) >= max_filings:
            break
        if form != "8-K" or "2.02" not in str(items[i] if i < len(items)
                                            else ""):
            continue
        try:
            filed = date.fromisoformat(str(dates[i]))
        except Exception:
            continue
        if filed < cutoff:
            continue
        acc = str(accs[i])
        primary = docs[i] if i < len(docs) else None
        # filer-declared TYPE names the press release (EX-99.*);
        # the largest-.htm heuristic is only the fallback when the
        # index doesn't surface types
        pick = filing_document_by_type(cik, acc, primary=primary,
                                       want=("EX-99",), min_chars=500)
        if not pick:
            continue
        out.append({"accession": acc,
                    "filed": str(filed),
                    "url": pick["url"],
                    "text": pick["text"]})
    return out


def filing_document(cik: str, accession: str,
                    primary_doc: str) -> Optional[str]:
    """Fetch one filing's primary document → extracted text.
    MD&A / Risk Factors live in the filing body, not XBRL exhibits."""
    if not cik or not accession or not primary_doc:
        return None
    r = _get(_DOC_URL.format(cik=str(int(cik)),
                             acc_nodash=str(accession).replace("-", ""),
                             name=primary_doc),
             timeout=60)
    if not r:
        return None
    return _extract_text(r.text)


def recent_filings(symbol: str, forms: tuple = ("10-Q", "10-K"),
                   days: int = 45, max_filings: int = 5) -> list[dict]:
    """Recent filings of given forms — [{accession, form, filed,
    period_end}] — metadata only, no doc fetch. The completion
    reconciler uses this to detect when a 10-Q/10-K covering a
    reported quarter has landed on EDGAR."""
    from datetime import date, timedelta
    cik = cik_for(symbol)
    if not cik:
        return []
    r = _get(_SUBS_URL.format(cik=cik))
    if not r:
        return []
    try:
        recent = r.json().get("filings", {}).get("recent", {})
    except Exception:
        return []
    forms_l = recent.get("form", [])
    dates = recent.get("filingDate", [])
    accs = recent.get("accessionNumber", [])
    periods = recent.get("reportDate", [])
    cutoff = date.today() - timedelta(days=days)
    out: list[dict] = []
    for i, form in enumerate(forms_l):
        if len(out) >= max_filings:
            break
        if form not in forms:
            continue
        try:
            filed = date.fromisoformat(str(dates[i]))
        except Exception:
            continue
        if filed < cutoff:
            continue
        out.append({"accession": str(accs[i]) if i < len(accs) else None,
                    "form": form, "filed": str(filed),
                    "period_end": (str(periods[i])
                                   if i < len(periods) else None)})
    return out


def doc_url(cik: str, accession: str, name: str) -> str:
    """The canonical Archives URL — every consumer builds the same
    string (edgar_filings_scan, focus_intel, insider_flow used to
    each format their own)."""
    return _DOC_URL.format(cik=str(int(cik)),
                           acc_nodash=str(accession).replace("-", ""),
                           name=name)


def fetch_document(cik: str, accession: str,
                   name: str) -> Optional[bytes]:
    """Raw bytes of one document — for consumers that parse the
    structure themselves (Form 4 XML, DEFA14A). Text consumers want
    filing_document / filing_document_by_type instead."""
    if not cik or not accession or not name:
        return None
    r = _get(doc_url(cik, accession, name), timeout=60)
    return r.content if r else None


_INDEX_PAGE_RE = re.compile(r"-index\.html?$", re.I)
_RFILE_RE = re.compile(r"R\d+\.htm$", re.I)


def _format_files_types(html: str) -> dict[str, str]:
    """'{acc}-index.htm' → {filename: SGML TYPE}. The 'Document
    Format Files' table is the filer-declared type manifest —
    EX-99.1 vs 8-K vs GRAPHIC vs EX-101.* — so document selection
    doesn't guess from names or sizes."""
    m = re.search(
        r'<table[^>]*summary="Document Format Files"[^>]*>(.*?)</table>',
        html, re.S | re.I)
    if not m:
        return {}
    types: dict[str, str] = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", m.group(1),
                          re.S | re.I):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)
        if len(cells) < 4:
            continue
        name = re.sub(r"<[^>]+>", "", cells[2]).strip()
        typ = re.sub(r"<[^>]+>", "", cells[3]).strip()
        if name:
            types[name] = typ
    return types


def document_index(cik: str, accession: str) -> list[dict]:
    """One filing's document manifest — [{name, size, type}].
    index.json supplies name/size; the '{acc}-index.htm[l]' format-
    files table supplies the declared TYPE ('' when unavailable)."""
    r = _get(doc_url(cik, accession, "index.json"))
    if not r:
        return []
    try:
        items = r.json()["directory"]["item"]
    except Exception:
        return []
    types: dict[str, str] = {}
    page = next((str(it.get("name")) for it in items
                 if _INDEX_PAGE_RE.search(str(it.get("name") or ""))),
                None)
    if page:
        pr = _get(doc_url(cik, accession, page), timeout=30)
        if pr:
            types = _format_files_types(pr.text)
    out = []
    for it in items:
        name = str(it.get("name") or "")
        if not name:
            continue
        out.append({"name": name,
                    "size": int(it.get("size") or 0),
                    "type": types.get(name, "")})
    return out


def _is_real_htm(name: str, primary: Optional[str]) -> bool:
    return (name.lower().endswith((".htm", ".html"))
            and name != primary
            and not _RFILE_RE.search(name)
            and "index" not in name.lower())


def filing_document_by_type(cik: str, accession: str,
                            primary: Optional[str] = None,
                            want: tuple = ("EX-99",),
                            min_chars: int = 0) -> Optional[dict]:
    """Pick + fetch + extract one document by declared SGML TYPE —
    'EX-99' covers every EX-99.x press-release exhibit; multiple
    matches take the largest. Falls back to the largest real .htm
    (the old heuristic) when types are absent, then to the primary
    doc. Returns {name, url, text} or None."""
    items = document_index(cik, accession)
    pick = ptype = None
    if items:
        real = [it for it in items if _is_real_htm(it["name"], primary)]
        typed = [it for it in real
                 if any(it["type"].upper().startswith(w.upper())
                        for w in want)]
        pool = typed or real
        if pool:
            sel = max(pool, key=lambda it: it["size"])
            pick, ptype = sel["name"], sel["type"]
    name = pick or primary
    if not name:
        return None
    text = filing_document(cik, accession, name)
    if text is None or len(text) < min_chars:
        return None
    return {"name": name,
            "url": doc_url(cik, accession, name), "text": text,
            "type": ptype}
