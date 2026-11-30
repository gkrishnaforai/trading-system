"""test-suite validator — the pytest suite as a validation run.

Runs the worker's own test suite via `python -m pytest`, parses the
JUnit XML report, and turns every failure/error into a finding whose
entity is the test nodeid. Because entities are the tests that
actually RAN, the registry's scope-aware resolution auto-closes a
finding the moment a test starts passing again — fixed issues
disappear from the open-issues view with no triage.

Skipped tests are counted but excluded from entities: a skipped
test wasn't evaluated, so it can't resolve an older finding (a
`-k`-scoped run only resolves what it exercised).

params.scope.pattern — forwarded to pytest as `-k <expr>` (e.g.
"portfolio or validation") or a path fragment; blank = full suite.
"""
from __future__ import annotations

import logging
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

from app.validators.registry import Finding, register

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_PYTEST_TIMEOUT_S = 12 * 60


def _nodeid(tc: ET.Element) -> str:
    """JUnit classname::name — the stable entity id across runs."""
    return f"{tc.get('classname', '')}::{tc.get('name', '')}"


def _report_from_xml(xml_path: str) -> dict:
    """JUnit XML → the registry report shape. Entities = tests that
    ran (minus skipped); findings = failures + errors."""
    tree = ET.parse(xml_path)
    root = tree.getroot()
    suites = (root.findall("testsuite") if root.tag == "testsuites"
              else [root])
    entities: list[str] = []
    findings: list[dict] = []
    checks = {"run": 0, "failed": 0, "skipped": 0}
    for suite in suites:
        checks["run"] += int(suite.get("tests", 0))
        checks["skipped"] += int(suite.get("skipped", 0))
        for tc in suite.iter("testcase"):
            nodeid = _nodeid(tc)
            verdict = next((c for c in tc
                            if c.tag in ("failure", "error")), None)
            if verdict is not None:
                checks["failed"] += 1
                entities.append(nodeid)
                findings.append(Finding(
                    rule=f"pytest_{verdict.tag}",
                    severity="fail" if verdict.tag == "failure"
                            else "error",
                    entity_type="test", entity_id=nodeid,
                    detail={
                        "message": (verdict.get("message") or "")[:500],
                        "output": (verdict.text or "")[:1500]},
                    suggested_action="fix the test or the code it "
                                     "pins — resolves on next run"))
            elif not any(c.tag == "skipped" for c in tc):
                entities.append(nodeid)
    return {"checks_run": checks["run"],
            "checks_failed": checks["failed"],
            "checks_skipped": checks["skipped"],
            "entities": entities,
            "closed_domain": True,  # every existing test ran — a
                                    # missing nodeid is retired, not
                                    # just unevaluated
            "findings": findings,
            "summary": {"skipped": checks["skipped"],
                        "suites": len(suites)}}


@register("test-suite", "Pytest suite — every test as an entity")
def validate(db, params: dict) -> dict:
    """Spawn pytest, harvest the JUnit report. A subprocess — the
    suite's own imports/fixtures must not leak into the worker's
    process state."""
    scope = (params or {}).get("scope") or {}
    pattern = scope.get("pattern")
    if scope.get("symbols") and not pattern:
        # a symbol-scoped sweep can't slice the suite meaningfully —
        # report honestly rather than silently running all of pytest
        return {"checks_run": 0, "checks_failed": 0,
                "checks_warned": 0, "checks_skipped": 1,
                "entities": [], "findings": [],
                "summary": {"skipped":
                            "symbols scope unsupported — "
                            "use scope.pattern or run all"}}
    args = ["-m", "pytest", "tests/", "-q", "--tb=no", "-p",
            "no:cacheprovider", "--continue-on-collection-errors"]
    if pattern:
        args += ["-k", pattern]
    with tempfile.NamedTemporaryFile(
            suffix=".xml", delete=False) as f:
        xml_path = f.name
    args += [f"--junitxml={xml_path}"]
    try:
        proc = subprocess.run(
            [sys.executable] + args, cwd=_PROJECT_ROOT,
            capture_output=True, text=True,
            timeout=_PYTEST_TIMEOUT_S)
        # rc: 0 pass / 1 failures / 2 collection errors / 5 none
        # collected — --continue-on-collection-errors writes those
        # into the XML as error nodes, so all four parse normally;
        # anything else means pytest itself is broken
        if proc.returncode not in (0, 1, 2, 5):
            return {"checks_run": 1, "checks_failed": 1,
                    "entities": ["pytest-process"],
                    "findings": [Finding(
                        rule="pytest_crashed", severity="error",
                        entity_type="test",
                        entity_id="pytest-process",
                        detail={"rc": proc.returncode,
                                "stderr": proc.stderr[-1500:],
                                "stdout": proc.stdout[-500:]},
                        suggested_action="pytest itself failed to "
                                         "run — check the suite "
                                         "environment")],
                    "summary": {"exit_code": proc.returncode}}
        try:
            return _report_from_xml(xml_path)
        except (ET.ParseError, FileNotFoundError):
            return {"checks_run": 1, "checks_failed": 1,
                    "entities": ["pytest-process"],
                    "findings": [Finding(
                        rule="pytest_crashed", severity="error",
                        entity_type="test",
                        entity_id="pytest-process",
                        detail={"rc": proc.returncode,
                                "stderr": proc.stderr[-1500:],
                                "note": "no parseable JUnit report"},
                        suggested_action="pytest died before writing "
                                         "its report")],
                    "summary": {"exit_code": proc.returncode}}
    except subprocess.TimeoutExpired:
        return {"checks_run": 1, "checks_failed": 1,
                "entities": ["pytest-timeout"],
                "findings": [Finding(
                    rule="pytest_timeout", severity="error",
                    entity_type="test", entity_id="pytest-timeout",
                    detail={"timeout_s": _PYTEST_TIMEOUT_S},
                    suggested_action="suite exceeded the run "
                                     "budget — split or scope it")],
                "summary": {"timeout": True}}
    finally:
        Path(xml_path).unlink(missing_ok=True)
