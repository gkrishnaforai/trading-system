"""doc_extract content-hash dedupe — the same document arriving via
any path (manual re-paste, syndicated URL, second filing channel)
must be a cache hit, never a second LLM call. Pins:

  A. cache hit    — existing (symbol, doc_hash) row returns stored
                    claims WITHOUT touching the LLM
  B. normalized   — whitespace/case variants hash identically
  C. miss         — a different body proceeds to extraction
  D. error path   — no-text returns the paste-body error, no LLM
"""
from __future__ import annotations

import json

import app.signals.doc_extract as de
from app.database import db


_TEXT = ("Seagate expects fiscal second quarter revenue of "
         "2.5 billion dollars plus or minus 100 million. " * 10)


def _stored_claims():
    return [{"type": "driver", "text": "rev guide", "quote": "q",
             "metric": "revenue", "period": "FQ2",
             "value": 2500000000}]


def test_same_doc_is_cache_hit_no_llm(monkeypatch):
    def _q(sql, params=None):
        if "FROM doc_analyses" in sql:
            return [{"claims": json.dumps(_stored_claims()),
                     "dropped": "[]", "thesis": "t", "url": "u",
                     "title": "T", "created_at": "2026-01-01"}]
        return []
    monkeypatch.setattr(db, "execute_query", _q)
    # the LLM must never be reached on a hit
    monkeypatch.setattr(de, "_llm",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("LLM called on cached doc")))
    r = de.analyze("STX", text=_TEXT, url="http://x")
    assert r["cached"] is True
    assert r["claims"] == _stored_claims()
    assert "no LLM call" in r["note"]


def test_hash_is_normalized():
    h1 = de._doc_hash(_TEXT)
    h2 = de._doc_hash(_TEXT.upper().replace("  ", " "))
    h3 = de._doc_hash("different body " * 30)
    assert h1 == h2 and h1 != h3


def test_new_doc_proceeds_to_llm(monkeypatch):
    monkeypatch.setattr(db, "execute_query", lambda s, p=None: [])
    monkeypatch.setattr(db, "execute_update", lambda *a, **k: 1)
    called = {}
    def _fake_llm(sym, t, **k):
        called["hit"] = True
        return {"claims": []}
    monkeypatch.setattr(de, "_llm", _fake_llm)
    r = de.analyze("STX", text="completely different filing body " * 30)
    assert called["hit"] is True
    assert r.get("cached") is not True


def test_no_text_returns_paste_error():
    r = de.analyze("STX", text="")
    assert "no document text" in r["error"]
