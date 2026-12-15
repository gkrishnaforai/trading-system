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
    def __init__(self, products=(), triggers=(), done=(), config=()):
        self.products = list(products)
        self.triggers = list(triggers)
        self.done = set(done)
        self.config = list(config)
        self.updates: list[tuple] = []

    def execute_query(self, sql, params=None):
        if "FROM business_config" in sql:
            return self.config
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


# -- Form D bridge -------------------------------------------------------------

_OFFERING = {
    "accn": "0001112223-26-000001", "cik": "999",
    "issuer_name": "Westfield Hydraulics, Inc.",
    "industry_group": "Manufacturing", "is_pooled_fund": False,
    "amount_sold": 4_000_000.0, "offering_amount": 4_000_000.0,
    "investor_count": 23, "city": "Torrance",
    "state_or_country": "CA", "filing_date": "2026-01-05",
    "sale_date": "2025-09-24", "phone": "(310) 480-6538",
    "related_persons": [{"name": "Robert Ari Schacht",
                         "relationships": ["Executive Officer",
                                           "Director"]}],
}


class FormdDB:
    def __init__(self, products=(), offerings=(), done=(), config=()):
        self.products = list(products)
        self.offerings = list(offerings)
        self.done = set(done)
        self.config = list(config)
        self.updates: list[tuple] = []

    def execute_query(self, sql, params=None):
        if "FROM business_config" in sql:
            return self.config
        if "FROM subscriber_products" in sql:
            return self.products
        if "FROM signal_triggers" in sql:
            return []
        if "FROM form_d_offerings" in sql:
            return self.offerings
        if "FROM persona_alerts" in sql:
            if "form_d_accn IS NOT NULL" in sql:
                return [{"k": k} for k in self.done if k.startswith("fd:")]
            return [{"k": k} for k in self.done
                    if not k.startswith("fd:")]
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params or {}))
        if "INSERT INTO persona_alerts" in sql:
            key = (f"fd:{params['fa']}|{params['pi']}"
                   if "fa" in params
                   else f"{params['ti']}|{params['pi']}")
            if key in self.done:
                return 0
            self.done.add(key)
            return 1
        return 1




def _resp(content):
    m = type("M", (), {})()
    m.content = content
    c = type("C", (), {})()
    c.message = m
    r = type("R", (), {})()
    r.choices = [c]
    return r


def test_formd_offering_produces_angle(monkeypatch):
    """A fresh Form D offering x a subscribed product lands a
    persona_alerts row with source='formd' + accn link — the
    'startup raised, will hire' play that triggers can't express."""
    captured = []
    monkeypatch.setattr(
        "app.llm.client.llm_completion",
        lambda *a, **kw: (captured.append(kw), _resp(
            '{"angle": "Just closed a $4.0M round — hiring wave '
            'in ~90d.", "quote": "$4,000,000 sold"}'))[1])

    db = FormdDB(products=[_PRODUCT], offerings=[_OFFERING],
                 config=[{"key": "persona.llm", "value": True}])
    import app.database
    monkeypatch.setattr(app.database, "db", db)
    out = P.run()
    assert out["offerings"] == 1 and out["written"] == 1
    sql, params = db.updates[-1]
    assert params["fa"] == _OFFERING["accn"]
    assert params["pn"] == "Robert Ari Schacht"
    # the structured field line was supplied as quote evidence
    user_msg = captured[0]["messages"][1]["content"]
    assert "Westfield Hydraulics" in user_msg
    assert "$4,000,000 sold" in user_msg


def test_deterministic_angle_is_default(monkeypatch):
    """persona.llm unset → the composer writes the angle from the
    same evidence; a broken LLM path can't stop the pipeline."""
    def boom(*a, **kw):
        raise AssertionError("LLM must not be called")
    monkeypatch.setattr("app.llm.client.llm_completion", boom)
    db = FormdDB(products=[_PRODUCT], offerings=[_OFFERING])
    import app.database
    monkeypatch.setattr(app.database, "db", db)
    out = P.run()
    assert out["written"] == 1
    _, params = db.updates[-1]
    assert params["m"] == "deterministic"
    assert "Westfield Hydraulics" in params["a"]
    assert "executive search" in params["a"]      # product_desc hook
    assert params["q"].startswith("$4,000,000 sold")  # verbatim field


def test_formd_dedupes_per_offering_product(monkeypatch):
    monkeypatch.setattr(
        "app.llm.client.llm_completion",
        lambda *a, **kw: _resp('{"angle": "x", "quote": null}'))
    done = {f"fd:{_OFFERING['accn']}|{_PRODUCT['id']}"}
    db = FormdDB(products=[_PRODUCT], offerings=[_OFFERING],
                 done=done)
    import app.database
    monkeypatch.setattr(app.database, "db", db)
    out = P.run()
    assert out["written"] == 0


def test_pooled_fund_maps_to_fund_raise(monkeypatch):
    """A VC fund's own raise is dry-powder signal — never a
    'they will hire' sourcing play."""
    monkeypatch.setattr(
        "app.llm.client.llm_completion",
        lambda *a, **kw: _resp('{"angle": "x", "quote": null}'))
    fund = dict(_OFFERING, is_pooled_fund=True,
                issuer_name="Third Point Fund LP")
    db = FormdDB(products=[dict(_PRODUCT, play_types=["sourcing"])],
                 offerings=[fund])
    import app.database
    monkeypatch.setattr(app.database, "db", db)
    out = P.run()
    # product wants sourcing only; FUND_RAISE offers acquisition →
    # no play → zero pairs
    assert out["pairs"] == 0 and out["written"] == 0


def test_product_scope_filter():
    m = P._matches_product
    o = dict(_OFFERING)
    # unconstrained product takes everything
    assert m(o, {})
    # industries
    assert m(o, {"industries": ["Manufacturing"]})
    assert not m(o, {"industries": ["Technology"]})
    # states (case-insensitive)
    assert m(o, {"states": ["ca", "NY"]})
    assert not m(o, {"states": ["NY"]})
    # min raise floor — deal size = sold OR stated target
    assert m(o, {"min_sold": 1e6})
    assert not m(o, {"min_sold": 10e6})
    # intent filing: unsold but the $4M TARGET clears a $1M product
    assert m(dict(o, amount_sold=0), {"min_sold": 1e6})
    # and its target still fails a $10M product — unknown size is
    # not unconstrained, it's just not-a-raise yet
    assert not m(dict(o, amount_sold=None), {"min_sold": 10e6})


def test_scoped_product_skips_offering(monkeypatch):
    """An out-of-coverage offering never reaches the LLM — the
    product's industries gate at generation, not just display."""
    called = []
    monkeypatch.setattr(
        "app.llm.client.llm_completion",
        lambda *a, **kw: (called.append(1), _resp(
            '{"angle": "x", "quote": null}'))[1])
    db = FormdDB(products=[dict(_PRODUCT,
                               industries=["Technology"])],
                 offerings=[_OFFERING])
    import app.database
    monkeypatch.setattr(app.database, "db", db)
    out = P.run()
    assert out["pairs"] == 0 and out["written"] == 0
    assert not called


def test_intent_angle_lead():
    """A filed-but-unsold raise gets the 'intent' lead — the
    pre-money framing is the differentiator, not 'closed'."""
    o = dict(_OFFERING, amount_sold=0.0)
    pseudo, ctx = P._formd_pseudo(o, floor=100_000)
    assert pseudo["intent"] is True
    assert pseudo["rule_id"] == "form_d_intent"
    angle, quote, model = P._det_angle(
        pseudo, _PRODUCT, "acquisition", ctx)
    assert "intent to raise" in angle
    assert quote == "targeting $4,000,000 raise"   # target is quote
    assert model == "deterministic"
    # closed raise — sold clears the floor → the original framing
    pseudo2, _ = P._formd_pseudo(_OFFERING, floor=100_000)
    assert pseudo2["intent"] is False
    assert pseudo2["rule_id"] == "form_d_raise"
