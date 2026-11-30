"""Filing diff (brain P0) — the deterministic "what changed" detector.

Compute is pure set-algebra over (section, topic); diff_accession
wires it to extraction rows + thesis_events with a baseline rule:
a (cik, form)'s first topic-bearing filing is the baseline, not a
diff — every baseline claim as "new" would flood the ledger.
"""
from __future__ import annotations

from app.signals import filing_diff as D


def _row(i, section, topic, direction="positive",
         claim_type="risk_factor"):
    return {"id": i, "section": section, "normalized_claim": topic,
            "direction": direction, "claim_type": claim_type,
            "raw_claim": f"claim {i}"}


def test_compute_events_new_and_dropped():
    cur = [_row(1, "risk_factors", "supply_constraints")]
    prev = [_row(2, "risk_factors", "customer_concentration")]
    ev = D._compute_events(cur, prev)
    kinds = {e["event_type"] for e in ev}
    assert kinds == {"new_claim", "dropped_claim"}
    assert ev[0]["summary"]


def test_compute_events_direction_flip_only_pos_neg():
    cur = [_row(1, "mda", "demand_visibility", "negative")]
    prev = [_row(2, "mda", "demand_visibility", "positive")]
    assert [e["event_type"] for e in
            D._compute_events(cur, prev)] == ["direction_flip"]


def test_compute_events_mixed_is_not_a_flip():
    """positive → mixed is a hedge, not a reversal — no event."""
    cur = [_row(1, "mda", "pricing_power", "mixed")]
    prev = [_row(2, "mda", "pricing_power", "positive")]
    assert D._compute_events(cur, prev) == []


def test_compute_events_unchanged_set_is_quiet():
    rows = [_row(1, "mda", "capex_commitment")]
    assert D._compute_events(rows, rows) == []


def test_diff_baseline_emits_nothing(monkeypatch):
    """First topic-bearing filing per (cik, form): diffed, no events —
    there is no predecessor to change against."""
    db = _FakeDB(extractions={"a1": [_row(1, "mda", "t1")]},
                 meta={"a1": _meta()})
    monkeypatch.setattr(D, "_prior", lambda *a, **k: None)
    out = D.diff_accession(db, "a1")
    assert out["status"] == "baseline"
    assert not [s for s, p in db.updates if "thesis_events" in s]
    assert _diffed(db)


def test_diff_full_flow_writes_events(monkeypatch):
    db = _FakeDB(
        extractions={"a2": [_row(1, "mda", "t_new", "negative")],
                     "a1": [_row(2, "mda", "t_old", "positive")]},
        meta={"a2": _meta()})
    monkeypatch.setattr(D, "_prior", lambda *a, **k: "a1")
    out = D.diff_accession(db, "a2")
    assert out["status"] == "diffed" and out["events"] == 2
    ins = [p for s, p in db.updates if "thesis_events" in s]
    kinds = {p["et"] for p in ins}
    assert kinds == {"new_claim", "dropped_claim"}
    assert all(p["pa"] == "a1" for p in ins)
    assert _diffed(db)


def test_diff_no_extractions_still_marks_cursor(monkeypatch):
    """A done filing with zero landed claims must not re-diff forever."""
    db = _FakeDB(extractions={"a1": []}, meta={"a1": _meta()})
    out = D.diff_accession(db, "a1")
    assert out["status"] == "no_extractions"
    assert _diffed(db)


def _meta(cik="1", form="10-Q", fd="2026-11-01"):
    return {"cik": cik, "symbol": "X", "form": form,
            "filing_date": fd, "status": "done"}


def _diffed(db) -> bool:
    return any("diffed_at" in s for s, p in db.updates)


class _FakeDB:
    def __init__(self, extractions=None, meta=None):
        self.extractions = extractions or {}
        self.meta = meta or {}
        self.updates = []

    def execute_query(self, sql, params=None):
        if "filing_narratives" in sql:
            m = self.meta.get(params["a"])
            return [m] if m else []
        if "filing_extractions" in sql:
            return list(self.extractions.get(params["a"], []))
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params))
        return 1
