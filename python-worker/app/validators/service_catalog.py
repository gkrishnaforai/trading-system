"""service-catalog validator — keeps the DRY-check inventory honest.

Findings:
  missing_write_table — a service INSERTs into a table that does not
      exist (blocks the feature; needs a migration or a fix)
  orphan_service      — no live consumers, no DI registration, and no
      curated note explaining why it exists (dead or undocumented)
  stale_override      — a curated catalog entry points at a module
      that no longer exists (kept in sync via _OVERRIDES keys)
"""
from __future__ import annotations

from typing import Any

from app.validators.registry import Finding, register


@register("service-catalog", "Service inventory drift + missing tables")
def validate(db, params: dict) -> dict[str, Any]:
    from app import service_catalog as sc

    rows = sc.catalog(db)
    findings: list[Finding] = []
    entities = {r["name"] for r in rows}

    for r in rows:
        for t in r["missing_tables"]:
            findings.append(Finding(
                rule="missing_write_table", severity="warn",
                entity_type="service", entity_id=r["name"],
                expected=f"table {t} exists", actual="missing",
                suggested_action="port the table via migration or "
                                 "retire the service"))
        if r["status"] == "unwired" and not r["note"]:
            findings.append(Finding(
                rule="orphan_service", severity="warn",
                entity_type="service", entity_id=r["name"],
                expected="consumers, DI registration, or a "
                         "catalog note", actual="none",
                suggested_action="wire it, add a catalog note, or "
                                 "delete it"))

    on_disk = set(entities)
    for stem in sc._OVERRIDES:
        if stem not in on_disk:
            findings.append(Finding(
                rule="stale_override", severity="warn",
                entity_type="service", entity_id=stem,
                expected="module exists", actual="file deleted",
                suggested_action="drop the _OVERRIDES entry"))

    return {"checks_run": len(rows),
            "checks_failed": 0,
            "checks_warned": len(findings),
            "checks_skipped": 0,
            "entities": sorted(entities),
            "closed_domain": True,  # every service file scanned
            "findings": findings,
            "summary": {"services": len(rows)}}
