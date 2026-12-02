"""edgar_documents — the bronze layer: fetched filing-document text,
stored once, reused by every extraction pass.

filing_extractions journals CLAIMS with provenance; this table stores
the DOCUMENT those claims came from. Re-extraction (a reprocess-zero-
claims backfill, a new extractor, a prompt revision) then costs zero
EDGAR fetches — the exact dead-end the outage window created.

One row per (accession_number, name): the document as filed, its
declared SGML type when known, the extracted visible text, and a
sha256 for change detection. Reads mirror filing_document_by_type's
pick rule (typed match → largest typed → largest real .htm) so a
cached set returns the same document the provider would pick.
"""
from __future__ import annotations

import re
from typing import Optional

_RFILE_RE = re.compile(r"R\d+\.htm$", re.I)


def ensure_table() -> None:
    from app.database import db
    db.execute_update(
        "CREATE TABLE IF NOT EXISTS edgar_documents ("
        " accession_number TEXT NOT NULL,"
        " name TEXT NOT NULL,"
        " cik TEXT,"
        " doc_type TEXT,"
        " source_sha256 TEXT,"
        " byte_size INT,"
        " text TEXT,"
        " fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " PRIMARY KEY (accession_number, name))")


def store_document(cik: str, accession: str, name: str, text: str,
                   doc_type: Optional[str] = None) -> None:
    """Idempotent raw-doc insert — used by exhibit_text on a provider
    fetch and by callers that obtained text another way (the live
    submissions path) so the bronze layer stays complete."""
    from app.database import db
    from app.signals import filing_extractions
    ensure_table()
    db.execute_update(
        "INSERT INTO edgar_documents (accession_number, name, cik,"
        " doc_type, source_sha256, byte_size, text)"
        " VALUES (:a,:n,:c,:t,:h,:b,:x)"
        " ON CONFLICT (accession_number, name) DO NOTHING",
        {"a": str(accession), "n": name, "c": str(cik),
         "t": doc_type, "h": filing_extractions.source_hash(text),
         "b": len(text), "x": text})


def _cached_pick(rows: list[dict], primary: Optional[str],
                 want: tuple) -> Optional[dict]:
    real = [r for r in rows
            if r.get("text")
            and (r["name"] or "").lower().endswith((".htm", ".html"))
            and r["name"] != primary
            and not _RFILE_RE.search(r["name"] or "")
            and "index" not in (r["name"] or "").lower()]
    typed = [r for r in real
             if r.get("doc_type")
             and any(r["doc_type"].upper().startswith(w.upper())
                     for w in want)]
    pool = typed or real
    return max(pool, key=lambda r: r.get("byte_size") or 0) \
        if pool else None


def exhibit_text(cik: str, accession: str,
                 primary: Optional[str] = None,
                 want: tuple = ("EX-99",),
                 min_chars: int = 0) -> Optional[dict]:
    """Cache-first typed exhibit fetch → {name, url, text, cached}.

    A cached document matching the pick rule returns without a single
    EDGAR call — reprocess runs, second extractors and prompt retries
    are free. On a miss the provider picks + fetches and the document
    lands here before returning."""
    from app.database import db
    from app.providers import sec_edgar

    ensure_table()
    acc = str(accession)
    rows = db.execute_query(
        "SELECT name, text, doc_type, byte_size FROM edgar_documents"
        " WHERE accession_number = :a", {"a": acc})
    hit = _cached_pick(rows, primary, want)
    if hit and len(hit["text"]) >= min_chars:
        return {"name": hit["name"], "text": hit["text"],
                "url": sec_edgar.doc_url(cik, acc, hit["name"]),
                "cached": True}
    pick = sec_edgar.filing_document_by_type(
        cik, acc, primary=primary, want=want, min_chars=min_chars)
    if not pick:
        return None
    store_document(cik, acc, pick["name"], pick["text"],
                   doc_type=pick.get("type"))
    pick["cached"] = False
    return pick
