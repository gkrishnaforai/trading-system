"""filing_triggers — deterministic event rules over XBRL facts.

Pinned behaviours:
  A. _standalone_series — direct 80-100d durations win; YTD ladders
     derive quarters by subtraction (the YTD-vs-quarter trap);
     newest filed_at wins duplicates
  B. presence rules — episodic tags fire once per period, respect
     cooldown, suppress stale periods
  C. delta rules — QoQ/YoY breaches on standalone quarters only
  D. form events — 8-K item lists + NT filings
  E. run() — dedupe (one row per symbol+rule+period) + alert fan-out
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta

import pytest

from app.signals import filing_triggers as T


# -- story_join (Phase 3): trigger + narrative in one payload --------------

class StoryDB:
    """Routes the story_join queries — trigger rows w/o claims,
    filing_extractions + leadership_changes on the accession."""
    def __init__(self):
        self.updates: list[tuple] = []

    def execute_query(self, sql, params=None):
        if "FROM signal_triggers" in sql:
            return [{"id": 9, "symbol": "TGT",
                     "rule_id": "leadership_change",
                     "period_end": "2026-12-10", "accn": "acc9"}]
        if "FROM filing_extractions" in sql:
            return [{"section": "leadership",
                     "claim_type": "leadership_change",
                     "raw_claim": "CFO resigned",
                     "source_span": "Ms. Chen resigned as CFO"}]
        if "FROM leadership_changes" in sql:
            return [{"person_name": "Ms. Chen", "person_title": "CFO",
                     "change_type": "departure",
                     "effective": "immediately"}]
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params or {}))
        return 1


def test_story_join_attaches_claims_and_persons():
    db = StoryDB()
    n = T.story_join(db)
    assert n == 1
    upd = [p for s, p in db.updates if "UPDATE signal_triggers" in s]
    assert len(upd) == 1
    story = json.loads(upd[0]["j"])
    assert story["claims"][0]["source_span"] == \
        "Ms. Chen resigned as CFO"
    assert story["persons"][0]["person_name"] == "Ms. Chen"
    al = [p for s, p in db.updates if "UPDATE alert_items" in s]
    assert len(al) == 1
    det = json.loads(al[0]["j"])["story"]
    assert det["persons"][0]["change_type"] == "departure"


class EmptyStoryDB(StoryDB):
    def execute_query(self, sql, params=None):
        if "FROM signal_triggers" in sql:
            return [{"id": 9, "symbol": "TGT",
                     "rule_id": "leadership_change",
                     "period_end": "2026-12-10", "accn": "acc9"}]
        return []          # extraction hasn't landed yet


def test_story_join_skips_unextracted():
    db = EmptyStoryDB()
    assert T.story_join(db) == 0
    assert not [s for s, _ in db.updates
                if "UPDATE signal_triggers" in s]


def _run(db, *a, **kw):
    """T.run resolves app.database.db internally — point it at the
    per-test FakeDB (each test reassigns; no cleanup needed)."""
    import app.database
    app.database.db = db
    return T.run(*a, **kw)


def _fact(tag, pe, v, ps=None, filed="2026-12-01", accn="acc1",
          form="10-Q"):
    return {"period_start": ps, "period_end": pe, "value": v,
            "unit": "USD", "accn": accn, "form": form,
            "filed_at": filed, "tag": tag}


class FakeDB:
    """Substring-routed FakeDB; ON CONFLICT DO NOTHING emulated via
    the (symbol, rule_id, period_end) unique key."""
    def __init__(self, entities=None, facts=None, filings=None,
                 triggers=None):
        self.entities = entities or [{"symbol": "TEST", "cik": "0001"}]
        self.facts = facts or []
        self.filings = filings or []
        self.triggers = list(triggers or [])
        self.keys = {(t["symbol"], t["rule_id"], str(t["period_end"]))
                     for t in self.triggers}
        self.updates: list[tuple] = []
        self.alerts: list[dict] = []

    def execute_query(self, sql, params=None):
        p = params or {}
        if "FROM edgar_entities" in sql:
            return [e for e in self.entities
                    if not p.get("s") or e["symbol"] in p["s"]]
        if "FROM fact_observations" in sql:
            tags = set(p.get("tags") or [])
            return [f for f in self.facts
                    if f["tag"] in tags and f.get("cik", "0001") == p.get("c")]
        if "FROM signal_triggers" in sql:
            cutoff = date.today() - timedelta(days=p.get("d", 90))
            return [{"1": 1} for t in self.triggers
                    if t["symbol"] == p.get("s")
                    and t["rule_id"] == p.get("r")
                    and str(t["period_end"]) > str(cutoff)]
        if "FROM edgar_filings" in sql:
            lb = p.get("lb")
            return [f for f in self.filings
                    if str(f.get("filing_date", "")) >= str(lb)]
        return []

    def execute_update(self, sql, params=None):
        p = params or {}
        self.updates.append((sql, p))
        if "INSERT INTO signal_triggers" in sql:
            key = (p.get("s"), p.get("r"), str(p.get("pe")))
            if key in self.keys:
                return 0                      # ON CONFLICT DO NOTHING
            self.keys.add(key)
            self.triggers.append({"symbol": p.get("s"),
                                  "rule_id": p.get("r"),
                                  "period_end": p.get("pe")})
            return 1
        if "INSERT INTO alert_items" in sql:
            self.alerts.append(p)
            return 1
        return 1


# -- A. series --------------------------------------------------------------

def test_series_prefers_direct_standalone():
    q2 = date(2025, 6, 30)
    rows = [
        _fact("X", q2, 300, ps=date(2025, 4, 1)),        # direct 90d
        _fact("X", q2, 550, ps=date(2025, 1, 1)),        # YTD 180d
    ]
    s = T._standalone_series(rows)
    assert len(s) == 1 and s[0]["value"] == 300          # direct wins


def test_series_derives_q3_from_ytd_ladder():
    """Only cumulative facts → YTD9 - YTD6 = standalone Q3. The exact
    trap the spec calls out: never compare 9-month vs 3-month."""
    rows = [
        _fact("X", date(2025, 3, 31), 200, ps=date(2025, 1, 1)),
        _fact("X", date(2025, 6, 30), 450, ps=date(2025, 1, 1)),
        _fact("X", date(2025, 9, 30), 720, ps=date(2025, 1, 1)),
    ]
    s = T._standalone_series(rows)
    assert [r["period_end"] for r in s] == [
        date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30)]
    assert s[0]["value"] == 200                          # Q1 standalone
    assert s[1]["value"] == 250 and s[1]["_derived"]     # 450-200
    assert s[2]["value"] == 270 and s[2]["_derived"]     # 720-450


def test_series_newest_filed_wins_duplicates():
    rows = [_fact("X", date(2025, 3, 31), 100, ps=date(2025, 1, 1),
                  filed="2025-05-01"),
            _fact("X", date(2025, 3, 31), 110, ps=date(2025, 1, 1),
                  filed="2025-08-01")]                   # restated later
    s = T._standalone_series(rows)
    assert len(s) == 1 and s[0]["value"] == 110


def test_series_skips_instants_and_annual():
    rows = [_fact("X", date(2025, 3, 31), 100),          # no period_start
            _fact("X", date(2025, 12, 31), 400,
                  ps=date(2025, 1, 1))]                  # FY duration
    assert T._standalone_series(rows) == []


# -- B. presence rules --------------------------------------------------------

def _restructuring(v=42e6, pe=None):
    pe = pe or (date.today() - timedelta(days=100))
    return [_fact("RestructuringCharges", pe, v,
                  ps=pe - timedelta(days=92))]


def test_presence_rule_fires_and_alerts():
    db = FakeDB(facts=_restructuring())
    out = _run(db, ["TEST"], fact_window_days=400)
    assert out["fired"] == 1
    t = db.triggers[-1]
    assert t["rule_id"] == "restructuring_charge"
    assert db.alerts and db.alerts[0]["m"] == "HIGH"
    d = json.loads(db.alerts[0]["de"])
    assert d["category"] == "COST_REDUCTION"


def test_presence_stale_period_ignored():
    db = FakeDB(facts=_restructuring(pe=date(2020, 3, 31)))
    assert _run(db, ["TEST"], fact_window_days=210)["fired"] == 0


def test_presence_cooldown_suppresses_refire():
    prior = {"symbol": "TEST", "rule_id": "restructuring_charge",
             "period_end": date.today() - timedelta(days=30)}
    db = FakeDB(facts=_restructuring(pe=date.today() -
                                     timedelta(days=10)),
                triggers=[prior])
    assert _run(db, ["TEST"], fact_window_days=400)["fired"] == 0


# -- C. delta rules -----------------------------------------------------------

def _sga(vals, ends):
    return [_fact("SellingGeneralAndAdministrativeExpense", e, v,
                  ps=e - timedelta(days=92)) for e, v in zip(ends, vals)]


def test_delta_sga_cut_fires_on_qoq_breach():
    ends = [date.today() - timedelta(days=190),
            date.today() - timedelta(days=100)]
    db = FakeDB(facts=_sga([200e6, 170e6], ends))   # -15%
    out = _run(db, ["TEST"], fact_window_days=400)
    assert out["fired"] == 1
    ins = [p for sql, p in db.updates
           if "INSERT INTO signal_triggers" in sql][-1]
    assert ins["r"] == "sga_cut_qoq" and ins["d"] == pytest.approx(-0.15)


def test_delta_small_move_no_fire():
    ends = [date.today() - timedelta(days=190),
            date.today() - timedelta(days=100)]
    db = FakeDB(facts=_sga([200e6, 195e6], ends))   # -2.5% — under 10%
    assert _run(db, ["TEST"], fact_window_days=400)["fired"] == 0


def test_delta_yoy_uses_year_ago_not_prior_quarter():
    ends = [date.today() - timedelta(days=d)
            for d in (465, 375, 285, 190, 100)]
    # R&D yoy +20% (120 vs 100) but qoq only +4% — must fire yoy rule
    db = FakeDB(facts=[
        _fact("ResearchAndDevelopmentExpense", e, v,
              ps=e - timedelta(days=92))
        for e, v in zip(ends, [100e6, 105e6, 110e6, 115e6, 120e6])])
    out = _run(db, ["TEST"], fact_window_days=400)
    fired = [p for sql, p in db.updates
             if "INSERT INTO signal_triggers" in sql]
    assert any(p["r"] == "rd_spike_yoy" for p in fired)


# -- D. form events -----------------------------------------------------------

def _filing(form, items=None, days_ago=5):
    return {"accession_number": "a1", "form": form, "items": items,
            "filing_date": date.today() - timedelta(days=days_ago),
            "filed_at": datetime.now(), "cik": "0001"}


def test_8k_item_502_fires_leadership():
    db = FakeDB(filings=[_filing("8-K", "2.02,5.02")])
    _run(db, ["TEST"])
    assert any(t["rule_id"] == "leadership_change"
               for t in db.triggers)


def test_8k_without_matching_item_no_fire():
    db = FakeDB(filings=[_filing("8-K", "2.02,9.01")])
    _run(db, ["TEST"])
    assert not any(t["rule_id"] == "leadership_change"
                   for t in db.triggers)


def test_nt_10q_fires_filing_distress():
    db = FakeDB(filings=[_filing("NT 10-Q")])
    _run(db, ["TEST"])
    assert any(t["rule_id"] == "late_filing_q" for t in db.triggers)


def test_8k_205_fires_layoff_trigger():
    """Item 2.05 — exit/disposal costs — is THE layoff item; the
    recruiting/sourcing play keys off it."""
    db = FakeDB(filings=[_filing("8-K", "2.05,9.01")])
    _run(db, ["TEST"])
    assert any(t["rule_id"] == "layoff_disposal" for t in db.triggers)


def test_8k_stress_items_fire():
    db = FakeDB(filings=[_filing("8-K", "4.02,9.01"),
                         _filing("8-K", "1.03")])
    _run(db, ["TEST"])
    rules = {t["rule_id"] for t in db.triggers}
    assert "non_reliance" in rules and "bankruptcy" in rules


def test_old_filing_outside_lookback_ignored():
    db = FakeDB(filings=[_filing("8-K", "5.02", days_ago=90)])
    assert _run(db, ["TEST"])["fired"] == 0


# -- E. run() ---------------------------------------------------------------

def test_run_idempotent_rerun_fires_nothing():
    db = FakeDB(facts=_restructuring())
    assert _run(db, ["TEST"], fact_window_days=400)["fired"] == 1
    assert _run(db, ["TEST"], fact_window_days=400)["fired"] == 0
    assert len(db.alerts) == 1


def test_run_unresolved_symbol_skipped():
    db = FakeDB(entities=[], facts=_restructuring())
    out = _run(db, ["GHOST"], fact_window_days=400)
    assert out["skipped"] == 1 and out["fired"] == 0
