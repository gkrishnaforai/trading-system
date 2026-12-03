"""Validation framework — registry lifecycle + resolution semantics.

Per-pipeline suites cover the validators themselves; this pins the
control plane every one of them rides on:

  A. registry     — validators registered; unknown name raises
  B. fingerprint  — deterministic, validator|rule|entity-scoped
  C. scope        — all / symbols (sorted, uppercased, hashed) / custom
  D. lifecycle    — run row opens 'running', closes 'completed' with
                    outcome; findings ledgered with fingerprints;
                    checks_passed derived; a crash records 'failed'
                    + error and reraises
  E. outcome      — fail > pass_with_warnings > pass; zero checks is
                    insufficient_data, not a fake pass
  F. resolution   — scope-aware: an entity evaluated-but-clean closes
                    its fingerprints; an entity OUTSIDE the run's
                    scope keeps its findings open
  G. open_findings— resolved fingerprints drop out of the view
  H. run_all      — sweep order + one crash doesn't abort
  I. jobs seam    — validate-* entries reach registry.run
  J. api models   — feedback kind enum + length caps
"""
from __future__ import annotations

import pytest

from app import validators
from app.validators import registry as reg
from app.validators.registry import Finding


class RecordingDB:
    """FakeDB for the registry: execute_query routes on SQL
    substrings; execute_update records (sql, params) so lifecycle and
    resolution writes are assertable."""
    def __init__(self, open_by_entity=None):
        # {entity_id: [fingerprint, ...]} — simulates the open-
        # fingerprint scan (DISTINCT ON latest report, filtered to
        # ANY(:ents) when the run is entity-scoped)
        self.open_by_entity = open_by_entity or {}
        self.updates: list[tuple] = []

    def execute_query(self, sql, params=None):
        params = params or {}
        if "d.fingerprint" in sql and "validation_findings" in sql:
            ents = params.get("ents") or self.open_by_entity.keys()
            out = []
            for ent in ents:
                out += [{"fingerprint": fp, "entity_id": ent}
                        for fp in self.open_by_entity.get(ent, [])]
            return out
        if "FROM validation_findings" in sql:
            return []   # open_findings is SQL-checked separately
        return []

    def execute_update(self, sql, params=None):
        self.updates.append((sql, params))
        return 1


def patch_db(monkeypatch, fake: RecordingDB) -> RecordingDB:
    import app.database
    monkeypatch.setattr(app.database, "db", fake)
    return fake


def _register_tmp(name, report):
    """A throwaway validator returning a fixed report."""
    VALIDATORS_backup = dict(reg.VALIDATORS)
    reg.VALIDATORS[name] = ("tmp", lambda db, params: report)
    return VALIDATORS_backup


# -- A. registry ---------------------------------------------------------------

def test_all_pipeline_validators_registered():
    assert set(reg.VALIDATORS) == {
        "company-health", "data-lineage", "financial-statements",
        "golden-company-health", "quarterly-resolver", "sec-facts",
        "sec-fmp-parity",
        "sec-ingestion", "service-catalog", "test-suite"}


def test_unknown_validator_raises():
    with pytest.raises(KeyError, match="unknown validator"):
        reg.run("not-a-validator")


# -- B. fingerprint ------------------------------------------------------------

def test_fingerprint_is_deterministic_and_scoped():
    f = Finding(rule="dup", severity="fail", entity_id="COHR")
    assert f.fingerprint("sec-facts") == f.fingerprint("sec-facts")
    # validator + entity both change the fingerprint
    assert f.fingerprint("sec-facts") != f.fingerprint("company-health")
    g = Finding(rule="dup", severity="fail", entity_id="NVDA")
    assert f.fingerprint("sec-facts") != g.fingerprint("sec-facts")
    assert len(f.fingerprint("x")) == 40


# -- C. scope ------------------------------------------------------------------

def test_scope_defaults_to_all():
    assert reg._scope_of({}) == ("all", None, None)
    assert reg._scope_of({"scope": "all"}) == ("all", None, None)


def test_scope_symbols_sorted_hashed():
    st, scope, h = reg._scope_of(
        {"scope": {"symbols": ["mdb", "COHR", "aapl"]}})
    assert st == "symbols"
    assert scope == {"symbols": ["AAPL", "COHR", "MDB"]}
    # same set in any order → same hash (partial-run identity)
    _st2, _sc2, h2 = reg._scope_of(
        {"scope": {"symbols": ["aapl", "mdb", "cohr"]}})
    assert h == h2 and len(h) == 12


def test_scope_custom_hashes_payload():
    st, scope, h = reg._scope_of({"scope": {"since": "2025-01-01"}})
    assert st == "custom" and h and len(h) == 12


# -- D. lifecycle ---------------------------------------------------------------

def _run_inserts(fake):
    return [(sql, p) for sql, p in fake.updates
            if "INSERT INTO validation_runs" in sql]


def _run_closes(fake):
    return [(sql, p) for sql, p in fake.updates
            if "UPDATE validation_runs" in sql]


def _finding_inserts(fake):
    return [(sql, p) for sql, p in fake.updates
            if "INSERT INTO validation_findings" in sql]


def _resolution_inserts(fake):
    return [p for sql, p in fake.updates
            if "INSERT INTO finding_resolutions" in sql]


def test_run_records_lifecycle_and_findings(monkeypatch):
    fake = patch_db(monkeypatch, RecordingDB())
    report = {
        "checks_run": 10, "checks_failed": 1, "checks_warned": 2,
        "checks_skipped": 1,
        "entities": ["COHR"],
        "findings": [Finding(rule="score_mismatch", severity="fail",
                             entity_id="COHR", expected=75,
                             actual=71)],
        "summary": {"symbols": 1},
        "actions": [{"repaired": "COHR"}],
    }
    backup = _register_tmp("tmp-val", report)
    try:
        out = reg.run("tmp-val",
                      {"_triggered_by": "manual",
                       "_job_run_id": "jr-9"})
    finally:
        reg.VALIDATORS.clear()
        reg.VALIDATORS.update(backup)

    assert out["outcome"] == "fail" and out["findings"] == 1
    # opened 'running' with scope + trigger metadata
    _sql, p = _run_inserts(fake)[0]
    assert p["v"] == "tmp-val" and p["tb"] == "manual"
    assert p["jrid"] == "jr-9" and p["st"] == "all"
    # closed 'completed' — checks_passed derived = 10-1-2-1 = 6
    _sql, p = _run_closes(fake)[0]
    assert p["o"] == "fail" and p["cr"] == 10 and p["cp"] == 6 \
        and p["cf"] == 1 and p["cw"] == 2 and p["cs"] == 1 \
        and p["fn"] == 1
    # finding ledgered with a fingerprint + expected/actual jsonb
    _sql, p = _finding_inserts(fake)[0]
    assert p["fp"] and p["se"] == "fail" and p["ei"] == "COHR"
    assert '"expected": 75' not in p["ex"]  # raw value, not wrapped
    assert p["ex"] == "75"


def test_crash_records_failed_and_reraises(monkeypatch):
    fake = patch_db(monkeypatch, RecordingDB())
    def boom(db, params):
        raise RuntimeError("db gone")
    backup = dict(reg.VALIDATORS)
    reg.VALIDATORS["tmp-crash"] = ("tmp", boom)
    try:
        with pytest.raises(RuntimeError, match="db gone"):
            reg.run("tmp-crash")
    finally:
        reg.VALIDATORS.clear()
        reg.VALIDATORS.update(backup)
    _sql, p = _run_closes(fake)[0]
    # the only UPDATE is the failure close — status written in SQL
    assert "status='failed'" in _sql and "db gone" in p["e"]


# -- E. outcome ----------------------------------------------------------------

def test_outcome_precedence(monkeypatch):
    fake = patch_db(monkeypatch, RecordingDB())
    cases = [
        ([Finding(rule="r", severity="fail", entity_id="E")], "fail"),
        ([Finding(rule="r", severity="error", entity_id="E")], "fail"),
        ([Finding(rule="r", severity="warn", entity_id="E")],
         "pass_with_warnings"),
        ([], "pass"),
    ]
    backup = dict(reg.VALIDATORS)
    try:
        for i, (findings, want) in enumerate(cases):
            reg.VALIDATORS[f"tmp-{i}"] = (
                "t", lambda db, p, f=findings:
                {"checks_run": 3, "findings": f,
                 "entities": ["E"]})
            out = reg.run(f"tmp-{i}")
            assert out["outcome"] == want, findings
    finally:
        reg.VALIDATORS.clear()
        reg.VALIDATORS.update(backup)


def test_zero_checks_is_insufficient_data(monkeypatch):
    patch_db(monkeypatch, RecordingDB())
    backup = dict(reg.VALIDATORS)
    reg.VALIDATORS["tmp-empty"] = (
        "t", lambda db, p: {"checks_run": 0, "findings": []})
    try:
        assert reg.run("tmp-empty")["outcome"] == "insufficient_data"
    finally:
        reg.VALIDATORS.clear()
        reg.VALIDATORS.update(backup)


# -- F. resolution — the scope-aware invariant ----------------------------------

def test_clean_entity_resolves_out_of_scope_entity_survives(
        monkeypatch):
    """COHR's stale fingerprint closes when its clean re-run lands;
    NVDA's identical finding stays open — a partial run must never
    resolve what it didn't examine."""
    fp_cohr = "a" * 40
    fp_nvda = "b" * 40
    fake = patch_db(monkeypatch, RecordingDB(
        open_by_entity={"COHR": [fp_cohr], "NVDA": [fp_nvda]}))
    backup = dict(reg.VALIDATORS)
    reg.VALIDATORS["tmp-scope"] = (
        "t", lambda db, p:
        {"checks_run": 1, "findings": [], "entities": ["COHR"]})
    try:
        out = reg.run("tmp-scope")
    finally:
        reg.VALIDATORS.clear()
        reg.VALIDATORS.update(backup)
    assert out["resolved"] == 1
    resolutions = _resolution_inserts(fake)
    assert [p["fp"] for p in resolutions] == [fp_cohr]


def test_fresh_finding_keeps_its_fingerprint_open(monkeypatch):
    """A finding re-reported this run is NOT resolved — resolution
    only applies to fingerprints absent from the fresh set."""
    fp = Finding(rule="score_mismatch", severity="fail",
                 entity_id="COHR").fingerprint("tmp-val")
    fake = patch_db(monkeypatch, RecordingDB(
        open_by_entity={"COHR": [fp]}))
    backup = dict(reg.VALIDATORS)
    reg.VALIDATORS["tmp-val"] = (
        "t", lambda db, p:
        {"checks_run": 1, "entities": ["COHR"],
         "findings": [Finding(rule="score_mismatch",
                              severity="fail", entity_id="COHR")]})
    try:
        out = reg.run("tmp-val")
    finally:
        reg.VALIDATORS.clear()
        reg.VALIDATORS.update(backup)
    assert out["resolved"] == 0
    assert _resolution_inserts(fake) == []


def test_closed_domain_all_scope_resolves_every_unfreshed(monkeypatch):
    """A full-domain run resolves open fingerprints it didn't
    re-report anywhere — including entities outside any entity list:
    the validator saw its whole domain, so absent = gone."""
    kept = Finding(rule="r", severity="fail",
                   entity_id="COHR").fingerprint("tmp-closed")
    fp_gone = "c" * 40
    fake = patch_db(monkeypatch, RecordingDB(
        open_by_entity={"COHR": [kept], "OLD": [fp_gone]}))
    backup = dict(reg.VALIDATORS)
    reg.VALIDATORS["tmp-closed"] = (
        "t", lambda db, p:
        {"checks_run": 2, "closed_domain": True,
         "findings": [{"rule": "r", "severity": "fail",
                       "entity_type": "symbol",
                       "entity_id": "COHR"}],
         "entities": ["COHR"]})
    try:
        out = reg.run("tmp-closed")
    finally:
        reg.VALIDATORS.clear()
        reg.VALIDATORS.update(backup)
    assert out["resolved"] == 1
    resolutions = _resolution_inserts(fake)
    assert [p["fp"] for p in resolutions] == [fp_gone]


def test_closed_domain_ignored_on_scoped_run(monkeypatch):
    """A symbols-scoped run can never claim full coverage — a report
    carrying closed_domain must still resolve entity-scoped only."""
    fp_nvda = "e" * 40
    fake = patch_db(monkeypatch, RecordingDB(
        open_by_entity={"NVDA": [fp_nvda]}))
    backup = dict(reg.VALIDATORS)
    reg.VALIDATORS["tmp-part"] = (
        "t", lambda db, p:
        {"checks_run": 1, "closed_domain": True,
         "findings": [], "entities": ["COHR"]})
    try:
        out = reg.run("tmp-part",
                      {"scope": {"symbols": ["COHR"]}})
    finally:
        reg.VALIDATORS.clear()
        reg.VALIDATORS.update(backup)
    # NVDA was out of scope — its fingerprint must survive even though
    # the report claimed closed_domain
    assert out["resolved"] == 0
    assert _resolution_inserts(fake) == []


def test_empty_entity_list_resolves_nothing(monkeypatch):
    """A validator that evaluates no entities (e.g. empty scope)
    must not resolve anything — coverage-aware resolution."""
    fake = patch_db(monkeypatch, RecordingDB(
        open_by_entity={"COHR": ["c" * 40]}))
    backup = dict(reg.VALIDATORS)
    reg.VALIDATORS["tmp-none"] = (
        "t", lambda db, p:
        {"checks_run": 0, "findings": [], "entities": []})
    try:
        reg.run("tmp-none")
    finally:
        reg.VALIDATORS.clear()
        reg.VALIDATORS.update(backup)
    assert _resolution_inserts(fake) == []


# -- G. open_findings -----------------------------------------------------------

def test_open_findings_excludes_resolved_sql():
    """The derived view's SQL is the contract: findings with a
    resolution row must not surface."""
    captured = {}
    class DB(RecordingDB):
        def execute_query(self, sql, params=None):
            captured["sql"] = sql
            return []
    reg.open_findings(DB())
    assert "NOT EXISTS" in captured["sql"] \
        and "finding_resolutions" in captured["sql"]


# -- H. run_all ------------------------------------------------------------------

def test_run_all_survives_one_crash(monkeypatch):
    fake = patch_db(monkeypatch, RecordingDB())
    backup = dict(reg.VALIDATORS)
    reg.VALIDATORS.clear()
    reg.VALIDATORS["ok-1"] = ("t", lambda db, p:
                              {"checks_run": 1, "findings": []})
    reg.VALIDATORS["bad"] = ("t", lambda db, p: 1 / 0)
    reg.VALIDATORS["ok-2"] = ("t", lambda db, p:
                              {"checks_run": 1, "findings": []})
    try:
        out = reg.run_all()
    finally:
        reg.VALIDATORS.clear()
        reg.VALIDATORS.update(backup)
    assert set(out["validators"]) == {"ok-1", "ok-2"}
    assert len(out["errors"]) == 1 and "bad" in out["errors"][0]


# -- I. jobs seam -----------------------------------------------------------------

def test_validate_jobs_registered():
    from app.api.board_api import JOBS
    assert "validate-company-health" in JOBS
    assert "validate-all" in JOBS
    # the old one-off name is gone — the namespace is validate-*
    assert "health-verify" not in JOBS


@pytest.mark.asyncio
async def test_validate_company_health_dispatches_to_registry(
        monkeypatch):
    """The JOBS entry must reach validators.run with its params —
    params are how the console's scope reaches the validator."""
    import app.validators as v
    from app.api import board_api
    seen = {}

    def fake_run(name, params):
        seen["name"] = name
        seen["params"] = params
        return {"outcome": "pass"}

    monkeypatch.setattr(v, "run", fake_run)
    await board_api._j_validate_company_health(
        {"scope": {"symbols": ["COHR"]}, "repair": True})
    assert seen["name"] == "company-health"
    assert seen["params"]["scope"] == {"symbols": ["COHR"]}
    assert seen["params"]["repair"] is True


@pytest.mark.asyncio
async def test_validate_all_dispatches_to_run_all(monkeypatch):
    import app.validators as v
    from app.api import board_api
    calls = []
    monkeypatch.setattr(v, "run_all",
                        lambda p: calls.append(p) or {"ok": 1})
    out = await board_api._j_validate_all({"scope": "all"})
    assert calls == [{"scope": "all"}] and out == {"ok": 1}


# -- J. api models -----------------------------------------------------------------

def test_feedback_submit_model_caps():
    from pydantic import ValidationError
    from app.api.validation_api import FeedbackSubmit
    with pytest.raises(ValidationError):
        FeedbackSubmit(kind="rage", title="valid title")
    with pytest.raises(ValidationError):
        FeedbackSubmit(kind="bug", title="x" * 201)
    ok = FeedbackSubmit(kind="feature", title="dark mode please")
    assert ok.kind == "feature"


def test_feedback_patch_status_enum():
    from pydantic import ValidationError
    from app.api.validation_api import FeedbackPatch
    with pytest.raises(ValidationError):
        FeedbackPatch(status="deleted")
    assert FeedbackPatch(status="triaged").status == "triaged"
