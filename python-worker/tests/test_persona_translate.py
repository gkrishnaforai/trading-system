"""persona_translate — Stage-2 trigger x product outreach.

Pinned behaviours:
  A. play map — deterministic category -> play, no LLM relevance
  B. run() — pairs fresh triggers x active products, dedupes on
     (trigger, product), bounds LLM calls
  C. grounding — a hallucinated quote is replaced by a supplied
     verbatim quote
"""
from __future__ import annotations

from app.signals import persona_translate as P


def _trigger(**kw):
    return {"id": 7, "symbol": "TGT", "rule_id": "leadership_change",
            "category": "LEADERSHIP_CHANGE", "severity": "high",
            "period_end": "2026-12-10", "accn": "a1", "metric": None,
            "value": None, "delta_pct": None,
            "evidence": {"persons": [{"person_name": "Ms. Chen",
                                     "person_title": "CFO",
                                     "change_type": "departure"}],
                         "claims": [{"claim_type": "leadership_change",
                                     "raw_claim": "CFO resigned",
                                     "source_span": "Ms. Chen "
                                     "resigned as CFO"}]},
            **kw}


class FakeDB:
    def __init__(self, products=(), triggers=(), done=()):
        self.products = list(products)
        self.triggers = list(triggers)
        self.done = set(done)
        self.updates: list[tuple] = []

    def execute_query(self, sql, params=None):
        if "FROM subscriber_products" in sql:
            return self.products
        if "FROM signal_triggers" in sql:
            return self.triggers
        if "FROM persona_alerts" in sql:
            return [{"k": k} for k in self.done]
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params or {}))
        if "INSERT INTO persona_alerts" in sql:
            key = f"{params['ti']}|{params['pi']}"
            if key in self.done:
                return 0
            self.done.add(key)
            return 1
        return 1


_PRODUCT = {"id": 3, "user_id": "u1", "vertical": "recruiting",
            "product_desc": "executive search for finance leaders",
            "play_types": ["acquisition", "sourcing"]}


class _Resp:
    def __init__(self, obj):
        import json as _j
        self.choices = [type("C", (), {"message": type(
            "M", (), {"content": _j.dumps(obj)})()})()]


def test_play_map_is_deterministic():
    assert P._pick_play("LEADERSHIP_CHANGE", ["sourcing"]) == "sourcing"
    assert P._pick_play("LEADERSHIP_CHANGE",
                        ["acquisition"]) == "acquisition"
    assert P._pick_play("COST_REDUCTION", ["sourcing"]) == "sourcing"
    assert P._pick_play("EXPANSION_INVEST", ["sourcing"]) is None
    assert P._pick_play("UNKNOWN", ["acquisition"]) is None


def test_run_pairs_and_dedupes(monkeypatch):
    import app.llm.client as llm
    import app.database
    monkeypatch.setattr(llm, "llm_completion", lambda **kw:
                        _Resp({"angle": "Pitch CFO search now",
                               "quote": "invented not in filing"}))
    db = FakeDB(products=[_PRODUCT], triggers=[_trigger()])
    app.database.db = db
    out = P.run()
    assert out["written"] == 1
    ins = [p for s, p in db.updates if "persona_alerts" in s][0]
    assert ins["pi"] == 3 and ins["ti"] == 7
    assert ins["pt"] == "acquisition"          # map order wins
    assert ins["pn"] == "Ms. Chen" and ins["pti"] == "CFO"
    # grounding: invented quote replaced by the verbatim supply
    assert ins["q"] == "Ms. Chen resigned as CFO"
    out2 = P.run()                             # dedupe — no second row
    assert out2["written"] == 0


def test_no_products_short_circuits():
    import app.database
    app.database.db = FakeDB()
    assert P.run()["status"] == "no_products"


def test_sourcing_play_for_recruiter(monkeypatch):
    import app.llm.client as llm
    import app.database
    monkeypatch.setattr(llm, "llm_completion", lambda **kw:
                        _Resp({"angle": "Approach displaced engineers",
                               "quote": None}))
    db = FakeDB(
        products=[{**_PRODUCT, "play_types": ["sourcing"]}],
        triggers=[_trigger(category="COST_REDUCTION",
                           rule_id="restructuring_charge",
                           evidence={})])
    app.database.db = db
    out = P.run()
    assert out["written"] == 1
    ins = [p for s, p in db.updates if "persona_alerts" in s][0]
    assert ins["pt"] == "sourcing"
    assert ins["q"] is None
