"""business_cfg — the admin-editable knob layer: table rows merge
over code defaults, unknown keys rejected, engines respect overrides."""
from app.signals import business_cfg, filing_triggers


class FakeDB:
    def __init__(self, config_rows=None):
        self.config_rows = config_rows or []
        self.updates = []

    def execute_query(self, sql, params=None):
        if "business_config" in sql:
            return self.config_rows
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params))
        return 1


def test_load_merges_table_over_defaults():
    db = FakeDB([{"key": "persona.max_pairs", "value": 5}])
    cfg = business_cfg.load(db)
    assert cfg["persona.max_pairs"] == 5
    assert cfg["formd.alert_pooled"] is True          # default survives
    assert cfg["triggers.disabled"] == []


def test_load_unknown_keys_ignored():
    db = FakeDB([{"key": "typo.key", "value": 9}])
    cfg = business_cfg.load(db)
    assert "typo.key" not in cfg


def test_load_survives_missing_table(monkeypatch):
    class BadDB:
        def execute_query(self, sql, params=None):
            raise RuntimeError("relation does not exist")
    cfg = business_cfg.load(BadDB())
    assert cfg == business_cfg.DEFAULTS


def test_put_writes_and_rejects_unknown():
    db = FakeDB()
    n = business_cfg.put(db, {"formd.alert_min_sold": 5_000_000})
    assert n == 1
    assert "business_config" in db.updates[0][0]
    try:
        business_cfg.put(db, {"nonsense": 1})
        assert False
    except ValueError:
        pass


def test_disabled_rule_skipped(monkeypatch):
    """triggers.disabled must remove the rule from evaluation —
    the admin mute knob has to actually silence the rule."""
    fired = []

    monkeypatch.setattr(filing_triggers, "_fire",
                        lambda db, symbol, rule_id, **kw:
                        (fired.append(rule_id), 1)[1])

    class FireDB(FakeDB):
        def execute_query(self, sql, params=None):
            if "FROM filings" in sql or "filings f" in sql:
                return [{"accession_number": "a1",
                         "form": "8-K",
                         "items": "5.02",
                         "filing_date": "2026-01-10"}]
            return super().execute_query(sql, params)

    db = FireDB()
    cfg = business_cfg.DEFAULTS | {
        "triggers.disabled": ["leadership_change"]}
    filing_triggers._eval_form_events(
        db, "X", "1", __import__("datetime").date(2026, 1, 20), cfg)
    assert "leadership_change" not in fired


def test_lead_redaction_levels():
    """The seat feed strips PII per leads.contact_level — the lead
    is the company; person data is the removable layer."""
    from app.api.alerts_api import _redact_leads
    row = {"issuer_name": "Acme", "phone": "(310) 555-0100",
           "related_persons": [{"name": "Jo",
                                "relationships": ["Officer"]}],
           "website": "acme.com"}
    # names (default): phone out, public-record names stay
    names = dict(row); _redact_leads([names], "names")
    assert "phone" not in names and names["related_persons"]
    # none: company-only lead — officers collapse to a count
    none = dict(row); _redact_leads([none], "none")
    assert "related_persons" not in none and none["officer_count"] == 1
    # full: ops/debug — everything ships
    full = dict(row); _redact_leads([full], "full")
    assert full["phone"] == "(310) 555-0100"


def test_lead_persona_row_redaction():
    """person_name/title fields strip under 'none' too — a
    trigger-source named person counts as PII there."""
    from app.api.alerts_api import _redact_leads
    r = {"person_name": "Jane Doe", "person_title": "CFO",
         "related_persons": None}
    _redact_leads([r], "none")
    assert "person_name" not in r and r["officer_count"] == 1
