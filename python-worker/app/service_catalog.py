"""Service catalog — the DRY-check reference for new implementation.

Every module under app/services/ is inventoried dynamically: docstring
purpose, tables written (INSERT INTO ...), and live consumers (other
app modules that import it + DI container registrations). Table
existence is checked against the connected database.

Statuses:
  live     — consumed by live code (or DI-registered) and all
             write-tables exist
  blocked  — writes to tables that do not exist in postgres; the
             feature cannot work until a migration lands
  unwired  — no live consumers and no DI registration; dormant code
  planned  — kept deliberately for a future feature (curated below);
             the baseline to review BEFORE building something similar

The admin UI renders this at GET /admin/service-catalog, and the
service-catalog validator keeps it honest (missing tables, orphans
without a planned note, stale overrides).
"""
from __future__ import annotations

import ast
import os
import re
from typing import Any

_SERVICES_DIR = os.path.join(os.path.dirname(__file__), "services")
_APP_DIR = os.path.dirname(__file__)

_INSERT_RE = re.compile(r"INSERT\s+(?:OR\s+REPLACE\s+)?INTO\s+(\w+)", re.I)


def _di_registrations() -> set[str]:
    """Service names registered as factories in the DI container."""
    try:
        src = open(os.path.join(_APP_DIR, "di", "container.py")).read()
    except OSError:
        return set()
    out = set()
    for m in re.finditer(
            r"register_factory\(\s*['\"](\w+)['\"]", src):
        out.add(m.group(1))
    return out


def _consumers(stem: str) -> list[str]:
    """app/ modules (outside services/) that import this module."""
    hits: list[str] = []
    pat = re.compile(
        rf"from\s+app\.services\.{stem}\s+import"
        rf"|import\s+app\.services\.{stem}\b"
        rf"|from\s+\.{stem}\s+import")
    for dp, _, fns in os.walk(_APP_DIR):
        if "__pycache__" in dp:
            continue
        for fn in fns:
            if not fn.endswith(".py"):
                continue
            path = os.path.join(dp, fn)
            if path.endswith(f"services/{stem}.py"):
                continue
            try:
                if pat.search(open(path).read()):
                    hits.append(os.path.relpath(path, _APP_DIR))
            except OSError:
                pass
    return sorted(hits)


# Curated intent for unwired/blocked services — the "future
# implementation base". Key: module stem. Value: {"status", "note"}.
_OVERRIDES: dict[str, dict[str, str]] = {
    # Blog generation pipeline — planned feature, keep.
    "blog_generator": {
        "status": "planned",
        "note": "Blog generation pipeline (LLM drafts) — planned "
                "feature. Needs blog_drafts table + wiring."},
    "blog_topic_ranker": {
        "status": "planned",
        "note": "Ranks blog topics per user — blog pipeline. "
                "Needs blog_topics table."},
    "blog_context_builder": {
        "status": "planned",
        "note": "Builds per-symbol context for blog drafts — "
                "blog pipeline."},
    "blog_audit_service": {
        "status": "planned",
        "note": "Journals blog generation runs — blog pipeline. "
                "Needs blog_generation_audit table."},
    "report_generator": {
        "status": "planned",
        "note": "LLM stock reports — needs llm_generated_reports "
                "table."},
    # Market surfaces — mounted endpoints exist but tables missing.
    "market_movers_service": {
        "status": "planned",
        "note": "Mounted via market router — blocked on market_movers "
                "table."},
    "market_overview_service": {
        "status": "planned",
        "note": "Market overview — blocked on market_overview table."},
    "market_trends_service": {
        "status": "planned",
        "note": "Market trends — blocked on market_trends table."},
    "sector_performance_service": {
        "status": "planned",
        "note": "Sector performance — blocked on sector_performance "
                "table."},
    "analyst_ratings_service": {
        "status": "planned",
        "note": "Analyst ratings — analyst_ratings exists; "
                "analyst_consensus missing + sqlite upsert syntax."},
    "stock_comparison_service": {
        "status": "planned",
        "note": "Stock comparison API surface — unwired."},
    # Watchlist / portfolio surfaces.
    "watchlist_calculator": {
        "status": "planned",
        "note": "Watchlist perf calc — blocked on watchlist_items/"
                "watchlist_performance/watchlist_alerts tables."},
    "portfolio_service": {
        "status": "planned",
        "note": "DI-registered — blocked on portfolio_signals table "
                "+ sqlite upsert syntax."},
    # Swing strategy data path — exercised by swing tests.
    "multi_timeframe_service": {
        "status": "planned",
        "note": "Multi-timeframe data for swing strategy — blocked "
                "on multi_timeframe_data table + sqlite upsert "
                "syntax."},
    # Misc dormant modules worth noting.
    "data_orchestrator": {
        "status": "unwired",
        "note": "No consumers — superseded by ingestion profiles."},
    "flexible_data_service": {
        "status": "unwired",
        "note": "No consumers."},
    "macro_daily_job": {
        "status": "unwired",
        "note": "No consumers — macro runs via fundamentals/"
                "refresh schedulers."},
    "signal_history_tracker": {
        "status": "unwired",
        "note": "No consumers — signal_changes/signal_history "
                "tables exist."},
    "signal_stack_service": {
        "status": "unwired",
        "note": "No consumers."},
    "scheduler_service": {
        "status": "unwired",
        "note": "No consumers — writes job_execution_log."},
    "universal_alert_service": {
        "status": "unwired",
        "note": "Compatibility shim — real impl is "
                "universal_alert_service_enhanced."},
    "data_aggregation_service": {
        "status": "planned",
        "note": "Weekly aggregation via refresh_manager — blocked "
                "on multi_timeframe_data table."},
    "company_profile_scores_auto_service": {
        "status": "blocked",
        "note": "Writes company_profile_scores_auto — table "
                "missing."},
    "growth_calculation_service": {
        "status": "blocked",
        "note": "Writes enhanced_fundamentals — table missing."},
    "investment_health_service": {
        "status": "blocked",
        "note": "Writes investment_health_scores — table missing."},
    "alert_subscription_service": {
        "status": "blocked",
        "note": "Writes alert_subscriptions — table missing."},
    "rating_update_service": {
        "status": "blocked",
        "note": "Writes 'rating' — likely wrong table name "
                "(rating_change_log exists)."},
}


def catalog(db) -> list[dict[str, Any]]:
    """Full inventory of app/services — one row per module."""
    di = _di_registrations()
    # one relname fetch for every missing-table check — per-table
    # to_regclass queries were a roundtrip each and made this a ~9s
    # endpoint through pgbouncer
    existing = {r["relname"] for r in db.execute_query(
        "SELECT relname FROM pg_catalog.pg_class"
        " WHERE relnamespace = 'public'::regnamespace")}
    rows: list[dict[str, Any]] = []
    for fn in sorted(os.listdir(_SERVICES_DIR)):
        if not fn.endswith(".py") or fn.startswith("__"):
            continue
        stem = fn[:-3]
        path = os.path.join(_SERVICES_DIR, fn)
        try:
            tree = ast.parse(open(path).read())
            src = open(path).read()
        except (OSError, SyntaxError):
            continue
        doc = (ast.get_docstring(tree) or "").strip()
        purpose = doc.split("\n")[0][:140] if doc else ""
        writes = sorted(set(_INSERT_RE.findall(src)))
        missing = [t for t in writes if t != "database" and
                   t not in existing]
        consumers = _consumers(stem)
        in_di = stem in di
        over = _OVERRIDES.get(stem, {})

        if over.get("status"):
            status = over["status"]
        elif missing:
            status = "blocked"
        elif consumers or in_di:
            status = "live"
        else:
            status = "unwired"

        rows.append({
            "name": stem,
            "purpose": purpose,
            "status": status,
            "writes_tables": writes,
            "missing_tables": missing,
            "consumers": consumers,
            "di_registered": in_di,
            "note": over.get("note", ""),
        })
    return rows
