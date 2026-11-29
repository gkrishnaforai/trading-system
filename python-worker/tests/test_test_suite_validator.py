"""test-suite validator — pytest results → findings ledger.

  A. xml parse   — failure/error → findings (classname::name entity);
                   skipped tests counted but NOT entities (not
                   evaluated → can't resolve); pass → entity only
  B. report      — checks_run/failed/skipped mirror suite totals
  C. subprocess  — crash rc → pytest_crashed error finding;
                   timeout → pytest_timeout; JOBS + registry entries
  D. live smoke  — real `pytest -k fingerprint` subprocess through
                   validate() → contract-shaped report, entities
                   populated, no fake findings
"""
from __future__ import annotations

import subprocess

import pytest

from app import validators
from app.validators import registry as reg
from app.validators import test_suite as ts

XML = """<?xml version="1.0"?>
<testsuite name="t" tests="5" failures="1" errors="1" skipped="1">
  <testcase classname="tests.test_a" name="test_pass">
  </testcase>
  <testcase classname="tests.test_a" name="test_fail">
    <failure message="assert 1 == 2">stack trace here</failure>
  </testcase>
  <testcase classname="tests.test_a" name="test_err">
    <error message="fixture boom">err text</error>
  </testcase>
  <testcase classname="tests.test_a" name="test_skip">
    <skipped message="live">skipped</skipped>
  </testcase>
  <testcase classname="tests.test_a" name="test_pass2">
  </testcase>
</testsuite>
"""


def _write(tmp_path, xml=XML):
    p = tmp_path / "r.xml"
    p.write_text(xml)
    return str(p)


def test_xml_parses_verdicts(tmp_path):
    r = ts._report_from_xml(_write(tmp_path))
    assert r["checks_run"] == 5 and r["checks_failed"] == 2 \
        and r["checks_skipped"] == 1
    assert len(r["findings"]) == 2


def test_finding_entity_is_nodeid(tmp_path):
    r = ts._report_from_xml(_write(tmp_path))
    ids = {f.entity_id: f for f in r["findings"]}
    assert "tests.test_a::test_fail" in ids
    assert "tests.test_a::test_err" in ids
    assert ids["tests.test_a::test_fail"].severity == "fail"
    assert ids["tests.test_a::test_err"].severity == "error"
    assert ids["tests.test_a::test_fail"].rule == "pytest_failure"
    assert ids["tests.test_a::test_fail"].detail["message"] == \
        "assert 1 == 2"


def test_entities_exclude_skipped(tmp_path):
    """Entities drive scope-aware resolution: skipped tests were not
    evaluated, so they must not close their own findings."""
    r = ts._report_from_xml(_write(tmp_path))
    assert "tests.test_a::test_skip" not in r["entities"]
    assert "tests.test_a::test_pass" in r["entities"]
    assert "tests.test_a::test_fail" in r["entities"]
    assert len(r["entities"]) == 4   # 3 ran + 1 failing = evaluated


def test_scope_pattern_becomes_k_filter(monkeypatch):
    """params.scope.pattern → -k flag on the pytest command."""
    calls = []

    class P:
        returncode = 0
        stderr = ""
        stdout = ""

    monkeypatch.setattr(ts.subprocess, "run",
                        lambda *a, **kw: calls.append(a[0]) or P())
    monkeypatch.setattr(ts, "_report_from_xml",
                        lambda p: {"checks_run": 0, "entities": [],
                                   "findings": [], "summary": {}})
    ts.validate(None, {"scope": {"pattern": "portfolio"}})
    assert "-k" in calls[0] and "portfolio" in calls[0]


def test_pytest_crash_is_error_finding(monkeypatch):
    class P:
        returncode = 4          # usage error — not a parseable code
        stderr = "INTERNALERROR: boom"
        stdout = ""

    monkeypatch.setattr(ts.subprocess, "run", lambda *a, **kw: P())
    r = ts.validate(None, {})
    assert r["checks_failed"] == 1
    f = r["findings"][0]
    assert f.rule == "pytest_crashed" and f.severity == "error"
    assert "boom" in f.detail["stderr"]


def test_timeout_is_error_finding(monkeypatch):
    def boom(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="pytest", timeout=1)
    monkeypatch.setattr(ts.subprocess, "run", boom)
    r = ts.validate(None, {})
    f = r["findings"][0]
    assert f.rule == "pytest_timeout" and f.severity == "error"


def test_registered_and_schedulable():
    assert "test-suite" in reg.VALIDATORS
    import app.api.board_api as ba
    assert "validate-test-suite" in ba.JOBS
    assert ba._JOB_TIMEOUT["validate-test-suite"] >= 15 * 60


def test_real_subprocess_smoke():
    """Spawn real pytest scoped to fast tests — proves the whole
    subprocess → junitxml → report path works, not just the parser.
    The repo has one pre-existing collection error
    (test_custodian_repair) which surfaces as a pytest_error finding
    regardless of -k — a scoped run only clears *test* failures."""
    r = ts.validate(None, {"scope": {"pattern": "fingerprint"}})
    assert r["checks_run"] > 0
    assert r["entities"], "no entities — tests should have run"
    assert all("::" in e for e in r["entities"])
    # the fingerprint tests pass — the only allowed finding is the
    # known collection error riding as a pytest_error node
    assert all(f.rule == "pytest_error" for f in r["findings"])
    assert all("collection" in (f.detail["message"] + f.entity_id)
               for f in r["findings"])
