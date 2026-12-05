"""
FastAPI Server for Python Worker
Provides endpoints for data fetching, indicators, signals, reports, and more

Industry Standard: RESTful API for AI/ML operations
SOLID: Single Responsibility - API endpoints only

CANONICAL ENTRYPOINT (Docker/Runtime):
- The python-worker Docker image starts *this* module: `python app/api_server.py`
- Register ALL routers/endpoints in THIS FILE via `app.include_router(...)`
- This is the only supported runtime entrypoint; do not add routers to retired alternate apps
"""
import collections
import logging
import json
import asyncio
import os
import warnings
from typing import List, Optional, Dict, Any
from datetime import datetime, date, timezone
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.database import db, init_database
from app.data_management.refresh_manager import DataRefreshManager
from app.data_management.refresh_strategy import RefreshMode, DataType
from app.data_validation.signal_readiness import SignalReadinessValidator
from app.services.stock_screener_service import StockScreenerService
from app.services.fundamental_scorer import FundamentalScorer
from app.services.indicator_service import IndicatorService
from app.services.strategy_service import StrategyService
from app.services.universal_scheduler import UniversalScheduler
from app.services.macro_engine import MacroOrchestrator
from app.strategies import DEFAULT_STRATEGY
from app.di import get_container

logger = logging.getLogger(__name__)

try:
    import pandas as pd

    warnings.filterwarnings("ignore", category=getattr(pd.errors, "Pandas4Warning", Warning))
except Exception:
    pass

# Initialize FastAPI app
app = FastAPI(
    title="Trading System Python Worker API",
    description="AI/ML Worker API for data fetching, indicators, signals, and reports",
    version="1.0.0"
)

# ── global error contract ────────────────────────────────────────────
# Who-throws / who-catches: low-level code raises native exceptions,
# routers translate domain errors into HTTPException(4xx) whose
# `detail` IS the user-facing message, and these handlers are the
# safety net. Three rules they enforce:
#   1. detail on 5xx is internal by definition (often str(e) — table
#      names, stack fragments) — never leak it; journal it and hand
#      the client a ref that joins to the app_errors row.
#   2. validation errors get one friendly shape.
#   3. anything unhandled becomes the same generic 500 + ref.
# Registering the STARLETTE base class also shapes the framework's
# own 404/405s, so 'Method Not Allowed' never reaches a UI raw.
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as _StarletteHTTP
from app.utils import errlog as _errlog

_GENERIC_5XX = ("Something went wrong on our side — "
                "we've logged it and will look into it.")


def _journal_5xx(request, status_code: int, raw: str) -> str:
    """Write the real error text to the runbook, return the user-facing
    ref. Never raises — the handler must not fail while handling."""
    try:
        from app.database import db as _db
        return _errlog.journal_error(
            _db, kind="api", message=_GENERIC_5XX,
            api_path=request.url.path, http_status=status_code,
            user_agent=request.headers.get("user-agent"),
            detail={"raw": str(raw)[:2000]}) or ""
    except Exception:
        return ""


# Starlette's own 404/405s carry boilerplate detail ("Not Found",
# "Method Not Allowed") — framework text, not author-written user
# copy. Routers raising HTTPException write real messages; only the
# boilerplate gets replaced.
_FRAMEWORK_4XX = {
    (401, "Not authenticated"): "Sign in to continue.",
    (404, "Not Found"): "That page or data wasn't found.",
    (405, "Method Not Allowed"):
        "That action isn't available right now.",
}


@app.exception_handler(_StarletteHTTP)
async def _http_exc_handler(request, exc):
    if exc.status_code >= 500:
        ref = _journal_5xx(request, exc.status_code, str(exc.detail))
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": _GENERIC_5XX, "ref": ref})
    detail = _FRAMEWORK_4XX.get(
        (exc.status_code, exc.detail), exc.detail)
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": detail},
        headers=getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def _validation_exc_handler(request, exc):
    return JSONResponse(
        status_code=422,
        content={"detail": "That request didn't look right — "
                           "please refresh and try again."})


@app.exception_handler(Exception)
async def _unhandled_exc_handler(request, exc):
    logger.exception("unhandled %s %s", request.method,
                     request.url.path)
    ref = _journal_5xx(request, 500, repr(exc))
    return JSONResponse(
        status_code=500,
        content={"detail": _GENERIC_5XX, "ref": ref})

# Import API routers
# ========================
# IMPORTANT: Router Prefix Management Guide
# ========================================
# 
# 1. ROUTER PREFIX RULES:
#    - NEVER add prefix to individual router files (router = APIRouter(prefix="/path"))
#    - ONLY add prefixes in this main server file using app.include_router()
#    - This prevents double-prefix issues like /api/v1/universal/api/v1/universal/signal
#
# 2. ROUTER IMPORT PATTERN:
#    - Import routers as: from app.api.filename import router as descriptive_name
#    - Use descriptive names like "portfolio_router", "universal_router"
#    - Keep imports in logical groups (main, portfolio, engines, admin, etc.)
#
# 3. PREFIX ASSIGNMENT:
#    - Each router gets exactly ONE prefix in app.include_router()
#    - Format: app.include_router(router_name, prefix="/api/vX/feature")
#    - Examples:
#      - app.include_router(portfolio_router, prefix="/api/v1/portfolio")
#      - app.include_router(universal_router, prefix="/api/v1/universal")
#
# 4. TESTING AFTER CHANGES:
#    - After any router change, test: curl http://localhost:8001/docs
#    - Check that all endpoints are visible and accessible
#    - Verify no 404 errors for expected endpoints
#
# 5. COMMON MISTAKES TO AVOID:
#    - ❌ router = APIRouter(prefix="/api/v1/universal")  # Don't do this!
#    - ✅ router = APIRouter(tags=["universal"])  # Do this instead!
#    - ❌ Duplicate prefixes in main server
#    - ✅ One prefix per router in main server only
#
# ========================================
# END OF GUIDE - Follow these rules strictly!
# ========================================

from app.api.main import router as main_router
from app.api.portfolio_api import router as portfolio_router
from app.api.portfolio_api_v2 import router as portfolio_v2_router
from app.api.universal_backtest_api import router as universal_router
from app.api.growth_quality_endpoints import router as growth_quality_router
from app.api.stocks_api import router as stocks_router
from app.api.stock_symbols import router as stock_symbols_router
from app.api.admin import router as admin_router
from app.api.validation_api import (
    router as validation_admin_router,
    feedback_router as feedback_router)
from app.api.bulk_operations_api import router as bulk_operations_router
from app.api.generic_engine_api import router as generic_engine_router
from app.api.swing_engine_api import router as swing_engine_router
from app.api.tqqq_engine_api import router as tqqq_engine_router
from app.api.unified_tqqq_api import router as unified_tqqq_router
from app.api.symbol_enrichment import router as symbol_enrichment_router
from app.api.market_endpoints import router as market_router
from app.api.data_scheduler_api import router as data_scheduler_router
from app.api.enhanced_fmp_api import router as enhanced_fmp_router
from app.api.stock_grades_api import router as stock_grades_router
from app.api.fundamentals_events_api import router as fundamentals_events_router
from app.api.fundamentals_api import router as fundamentals_router
# DEPRECATED: Rating Alerts API - Migrated to Universal Alerts
# from app.api.rating_alert_api import router as rating_alert_router
from app.api.universal_alert_api import router as universal_alert_router
from app.api.audit_endpoints import audit_router
from app.api.worker_run_api import router as worker_run_router
from app.api.portfolio_schedule_api import router as portfolio_schedule_router
from app.api.fundamentals_scheduler_api import router as fundamentals_scheduler_router
from app.api.db_stats_api import router as db_stats_router
from app.api.weekly_health_api import router as weekly_health_router
from app.api.factor_engine_api import router as factor_engine_router
from app.api.investment_scores_api import router as investment_scores_router
from app.api.company_profile_scores_api import router as company_profile_scores_router
from app.api.company_profile_scores_auto_api import router as company_profile_scores_auto_router
from app.api.macro_engine_api import router as macro_engine_router
from app.api.alerts_api import router as alerts_router
from app.api.screener_api import router as screener_router
from app.api.trades_api import router as trades_router
from app.api.board_api import router as board_router

# Include all routers with proper prefixes
# ========================================
# CRITICAL: Each router gets exactly ONE prefix here
# NO prefixes should be defined in individual router files
# ========================================
app.include_router(main_router, prefix="/api/v1")
app.include_router(portfolio_router, prefix="/api/v1/portfolio")
app.include_router(portfolio_v2_router, prefix="/api/v2/portfolio")
app.include_router(universal_router, prefix="/api/v1/universal")
app.include_router(growth_quality_router, prefix="/api/v1/growth-quality")
app.include_router(stocks_router, prefix="/api/v1/stocks")
app.include_router(stock_symbols_router, prefix="/api/v1/symbols")
app.include_router(admin_router, prefix="/admin")
app.include_router(validation_admin_router, prefix="/admin")
app.include_router(feedback_router, prefix="/api/v1/board")
app.include_router(factor_engine_router, prefix="/admin")
app.include_router(bulk_operations_router, prefix="/api/v1/bulk")
app.include_router(generic_engine_router, prefix="/api/v1/generic")
app.include_router(swing_engine_router, prefix="/api/v1/swing")
app.include_router(tqqq_engine_router, prefix="/api/v1/tqqq")
app.include_router(unified_tqqq_router, prefix="/api/v1/unified-tqqq")
app.include_router(symbol_enrichment_router, prefix="/api/v1/enrichment")
app.include_router(market_router, prefix="/api/v1")
app.include_router(data_scheduler_router, prefix="/api/v1/scheduler")
app.include_router(enhanced_fmp_router, prefix="/api/v1")
app.include_router(stock_grades_router, prefix="/api/v1")
app.include_router(fundamentals_events_router, prefix="/api/v1/fundamentals")
app.include_router(fundamentals_router, prefix="/api/v1/fundamentals")
# DEPRECATED: Rating Alerts API - Migrated to Universal Alerts
# app.include_router(rating_alert_router, prefix="/api/v1")
app.include_router(universal_alert_router, prefix="/api/v1/universal-alerts")
app.include_router(alerts_router, prefix="/api/v1/alerts")
app.include_router(screener_router, prefix="/api/v1/screener")
app.include_router(trades_router, prefix="/api/v1/trades")
app.include_router(board_router, prefix="/api/v1/board")
app.include_router(portfolio_schedule_router, prefix="/api/v1/portfolio-schedules")
app.include_router(fundamentals_scheduler_router, prefix="/api/v1/fundamentals-scheduler")
app.include_router(db_stats_router, prefix="/api/v1/db-stats")
app.include_router(weekly_health_router, prefix="/api/v1/weekly-health")
app.include_router(investment_scores_router, prefix="/api/v1")
app.include_router(company_profile_scores_router, prefix="/api/v1")
app.include_router(company_profile_scores_auto_router, prefix="/api/v1")
app.include_router(macro_engine_router, prefix="/api/v1")
app.include_router(audit_router)
app.include_router(worker_run_router)

# Add deprecation handler for rating-alerts endpoints
@app.get("/api/v1/rating-alerts", tags=["deprecated"])
@app.get("/api/v1/rating-alerts/", tags=["deprecated"])
async def deprecated_rating_alerts():
    """Rating Alerts API deprecation notice"""
    return {
        "detail": "Rating Alerts API has been deprecated",
        "deprecated": True,
        "successor": "/api/v1/universal-alerts",
        "migration_guide": "Use the migration tools in the Trading Dashboard or run migrate_rating_to_universal_alerts.py",
        "timeline": {
            "phase_1": "Deprecated (current)",
            "phase_2": "Migration helpers available", 
            "phase_3": "Endpoints removed (future)"
        },
        "endpoint_mapping": {
            "GET /api/v1/rating-alerts/alerts": "GET /api/v1/universal-alerts/alerts",
            "POST /api/v1/rating-alerts/alerts": "POST /api/v1/universal-alerts/alerts",
            "PUT /api/v1/rating-alerts/alerts/{id}": "PUT /api/v1/universal-alerts/alerts/{id}",
            "DELETE /api/v1/rating-alerts/alerts/{id}": "DELETE /api/v1/universal-alerts/alerts/{id}"
        },
        "alternatives": {
            "alert_management": "http://localhost:8502/Trading_Dashboard -> 🚨 Alert Management",
            "migration_tools": "python migrate_rating_to_universal_alerts.py",
            "documentation": "/Users/krishnag/tools/trading-system/RATING_ALERTS_DEPRECATION_PLAN.md"
        }
    }

# Catch-all handler for all rating-alerts endpoints
@app.api_route("/api/v1/rating-alerts/{path:path}", methods=["GET", "POST", "PUT", "DELETE"], tags=["deprecated"])
async def deprecated_rating_alerts_catchall(path: str):
    """Catch-all handler for all rating-alerts endpoints"""
    return {
        "detail": f"Rating Alerts API endpoint '{path}' has been deprecated",
        "deprecated": True,
        "successor": "/api/v1/universal-alerts",
        "migration_guide": "Use the migration tools in the Trading Dashboard or run migrate_rating_to_universal_alerts.py",
        "requested_endpoint": f"/api/v1/rating-alerts/{path}",
        "timeline": {
            "phase_1": "Deprecated (current)",
            "phase_2": "Migration helpers available", 
            "phase_3": "Endpoints removed (future)"
        },
        "endpoint_mapping": {
            "GET /api/v1/rating-alerts/alerts": "GET /api/v1/universal-alerts/alerts",
            "POST /api/v1/rating-alerts/alerts": "POST /api/v1/universal-alerts/alerts",
            "PUT /api/v1/rating-alerts/alerts/{id}": "PUT /api/v1/universal-alerts/alerts/{id}",
            "DELETE /api/v1/rating-alerts/alerts/{id}": "DELETE /api/v1/universal-alerts/alerts/{id}",
            "GET /api/v1/rating-alerts/ratings/{symbol}": "Use data collection plugins in universal alerts",
            "POST /api/v1/rating-alerts/subscriptions": "Create alerts with subscription filters in universal alerts"
        },
        "alternatives": {
            "alert_management": "http://localhost:8502/Trading_Dashboard -> 🚨 Alert Management",
            "migration_tools": "python migrate_rating_to_universal_alerts.py",
            "documentation": "/Users/krishnag/tools/trading-system/RATING_ALERTS_DEPRECATION_PLAN.md"
        }
    }

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Per-request timing — the answers to "why is it slow right now".
# X-Response-Ms rides every response (browser devtools shows it);
# only requests over the slow threshold log, so prod doesn't spam.
# Over-threshold rows also journal to request_perf_log — the durable
# ledger the /admin perf card aggregates on (docker logs die on
# restart; the table keeps the history that feeds a design fix).
# Deliberately NOT the verbose APILoggingMiddleware: that one reads
# every request body and logs each call at INFO — real overhead for
# the question we're actually asking.
@app.middleware("http")
async def _request_timer(request, call_next):
    import time as _t
    t0 = _t.monotonic()
    resp = await call_next(request)
    ms = (_t.monotonic() - t0) * 1000
    resp.headers["X-Response-Ms"] = f"{ms:.0f}"
    if ms > 1000:
        logger.warning(
            "slow request %s %s %.0fms",
            request.method, request.url.path, ms)
        _journal_slow_request(request, int(ms),
                              getattr(resp, "status_code", None))
    return resp


# Slow-request journal — buffered, single-writer drain. Naive
# fire-and-forget is a feedback loop under DB distress: slow DB →
# requests cross the threshold → each spawns a write that competes
# for the SAME exhausted pool → slower DB → more journal writes.
# Instead rows queue in memory and ONE task drains serially: a hung
# DB costs the app a single blocked thread, never a growing pile.
# Buffer full drops the NEWEST row (keep the incident's first reads);
# a dead writer is restarted by the next journal call since the
# deque survives it.
_SLOW_JOURNAL: collections.deque = collections.deque()
_SLOW_JOURNAL_WRITER: Optional[asyncio.Task] = None
_SLOW_JOURNAL_LAST_PRUNE = 0.0
slow_journal_dropped = 0       # rows lost to a full buffer or failed write


def _journal_slow_request(request, ms: int, status: int | None) -> None:
    """Enqueue a slow-request row — never blocks the response, never
    contends the pool itself. Route template is the groupable key;
    raw path keeps symbol-level detail."""
    global _SLOW_JOURNAL_WRITER, slow_journal_dropped
    row = (request.method, request.url.path[:300],
           getattr(request.scope.get("route"), "path", None),
           ms, status)
    if len(_SLOW_JOURNAL) >= 500:
        slow_journal_dropped += 1
        return
    _SLOW_JOURNAL.append(row)
    if _SLOW_JOURNAL_WRITER is None or _SLOW_JOURNAL_WRITER.done():
        _SLOW_JOURNAL_WRITER = _spawn(_drain_slow_journal())


async def _drain_slow_journal() -> None:
    global _SLOW_JOURNAL_LAST_PRUNE, slow_journal_dropped
    import time as _t
    while _SLOW_JOURNAL:
        m, p, r, ms, s = _SLOW_JOURNAL.popleft()
        try:
            await asyncio.to_thread(
                db.execute_update,
                "INSERT INTO request_perf_log (method, path, route,"
                " ms, status) VALUES (:m, :p, :r, :ms, :s)",
                {"m": m, "p": p, "r": r, "ms": ms, "s": s})
        except Exception:
            slow_journal_dropped += 1
        if _t.monotonic() - _SLOW_JOURNAL_LAST_PRUNE > 6 * 3600:
            _SLOW_JOURNAL_LAST_PRUNE = _t.monotonic()
            try:                # retention prune — at most every 6h,
                await asyncio.to_thread(  # not per write
                    db.execute_update,
                    "DELETE FROM request_perf_log"
                    " WHERE ts < now() - interval '14 days'")
            except Exception:
                pass

# Initialize services
refresh_manager = DataRefreshManager()
signal_readiness_validator = SignalReadinessValidator()
stock_screener_service = StockScreenerService()
fundamental_scorer = FundamentalScorer()
universal_alert_scheduler = UniversalScheduler()

# Strong refs for background tasks — asyncio.create_task results held
# nowhere can be garbage-collected mid-run: the task just disappears,
# no exception, no log. The scheduler dying silently while the API
# stayed healthy is exactly that failure shape.
_BACKGROUND_TASKS: set[asyncio.Task] = set()

def _spawn(coro) -> asyncio.Task:
    t = asyncio.create_task(coro)
    _BACKGROUND_TASKS.add(t)
    t.add_done_callback(_BACKGROUND_TASKS.discard)
    return t

# Initialize database on startup
@app.on_event("startup")
async def startup_event():
    """Initialize database on startup"""
    init_database()
    enable_universal_scheduler = os.getenv("ENABLE_UNIVERSAL_ALERT_SCHEDULER", "true").strip().lower() == "true"
    if enable_universal_scheduler:
        _spawn(universal_alert_scheduler.start_scheduler())
    else:
        logger.info("⏭️ Universal alert scheduler disabled via ENABLE_UNIVERSAL_ALERT_SCHEDULER")

    enable_macro_sched = os.getenv("ENABLE_MACRO_DAILY_SCHEDULER", "false").strip().lower() == "true"
    if enable_macro_sched:
        _spawn(_macro_daily_loop())
        logger.info("✅ Macro daily scheduler enabled via ENABLE_MACRO_DAILY_SCHEDULER")
    else:
        logger.info("⏭️ Macro daily scheduler disabled via ENABLE_MACRO_DAILY_SCHEDULER")

    enable_alert_scan = os.getenv("ENABLE_ALERT_SCAN_SCHEDULER", "true").strip().lower() == "true"
    if enable_alert_scan:
        _spawn(_alert_scan_loop())
        logger.info("✅ Alert scan scheduler enabled via ENABLE_ALERT_SCAN_SCHEDULER")
    else:
        logger.info("⏭️ Alert scan scheduler disabled via ENABLE_ALERT_SCAN_SCHEDULER")

    enable_analyst_tape = os.getenv("ENABLE_ANALYST_TAPE_SCHEDULER", "true").strip().lower() == "true"
    if enable_analyst_tape:
        _spawn(_analyst_tape_loop())
        logger.info("✅ Analyst tape scheduler enabled via ENABLE_ANALYST_TAPE_SCHEDULER")
    else:
        logger.info("⏭️ Analyst tape scheduler disabled via ENABLE_ANALYST_TAPE_SCHEDULER")

    if os.getenv("ENABLE_JOB_SCHEDULER", "true").strip().lower() == "true":
        _spawn(_scheduler_loop())
        logger.info("✅ Job scheduler enabled via ENABLE_JOB_SCHEDULER")
    logger.info("✅ Python Worker API started")


async def _scheduler_loop():
    """AutoSys-style dispatcher — reads job_definitions every minute
    and fires enabled+cron-due jobs through _run_job (same path as the
    buttons). All definitions default enabled=false: manual until you
    flip a schedule on."""
    from app.support import scheduler
    await asyncio.sleep(45)   # settle before first tick
    # to_thread has no timeout — a wedged call (e.g. a dead connection
    # grabbed during a postgres restart race) used to block this task
    # FOREVER: the scheduler silently never reached the tick loop while
    # the API looked healthy. Bound every startup step; a failure must
    # log and continue, never stall the dispatcher.
    try:
        n = await asyncio.wait_for(
            asyncio.to_thread(scheduler.sync_registry), timeout=120)
        logger.info("job registry synced: %s jobs", n)
    except Exception as e:
        logger.error(f"registry sync failed: {e}")
    try:
        from app.market_regime.index_book import ensure_index_book
        added = await asyncio.wait_for(
            asyncio.to_thread(ensure_index_book), timeout=180)
        if added:
            logger.info("indexes book: %s tracking units added", added)
    except Exception as e:
        logger.error(f"indexes book ensure failed: {e}")
    import socket as _socket
    leader_id = f"{_socket.gethostname()}:{os.getpid()}"
    while True:
        try:
            # leader election — any API replica can host the loop,
            # only the leader ticks (double-fires burn job locks and
            # produce duplicate ticks under a scaled API tier)
            from app.workers.job_producer import scheduler_lead
            if await asyncio.to_thread(scheduler_lead, leader_id):
                res = await scheduler.tick()
                if res.get("fired"):
                    logger.info("scheduler fired %s (skipped %s)",
                                res["fired"], res["skipped"])
        except Exception as e:
            logger.error(f"scheduler tick failed: {e}")
        await asyncio.sleep(60)


async def _alert_scan_loop():
    """Periodic alert scan — the collectors (grade changes, EPS revisions,
    catalysts, movers) only see data when a scan runs. Hourly during US
    market hours (12:00–22:00 UTC covers pre-market through close in both
    EST/EDT), sparse off-hours so overnight/weekend news still lands.
    run_scan_job self-guards against overlap with a manual scan."""
    from app.alerts import service as alert_service

    interval_min = int(os.getenv("ALERT_SCAN_INTERVAL_MINUTES", "60"))
    offhours_min = int(os.getenv("ALERT_SCAN_OFFHOURS_MINUTES", "360"))
    await asyncio.sleep(30)  # let startup settle before the first scan
    while True:
        try:
            res = await alert_service.run_scan_job()
            lr = res.get("last_result") or {}
            logger.info(
                "alert scan: status=%s new=%s dupes=%s reviews=%s errors=%s",
                res.get("status"), lr.get("new_alerts"),
                lr.get("duplicates_skipped"), lr.get("reviews_triggered"),
                lr.get("errors"))
        except Exception as e:
            logger.error(f"alert scan loop iteration failed: {e}")
        now = datetime.now(timezone.utc)
        market_window = now.weekday() < 5 and 12 <= now.hour < 22
        await asyncio.sleep((interval_min if market_window else offhours_min) * 60)


async def _analyst_tape_loop():
    """Frequent lightweight poll of FMP's analyst firehoses — 2 API calls
    total, so it doesn't need to ride the hourly full scan. Upgrades/
    downgrades land in the inbox within ~15 min of the wire during
    market hours; hourly off-hours (the ~8h firehose window means
    nothing is lost overnight)."""
    from app.screener.analyst_tape import run_analyst_tape

    interval_min = int(os.getenv("ANALYST_TAPE_INTERVAL_MINUTES", "15"))
    offhours_min = int(os.getenv("ANALYST_TAPE_OFFHOURS_MINUTES", "60"))
    await asyncio.sleep(60)  # let startup settle; first scan-tail run covers
    while True:
        try:
            res = await run_analyst_tape()
            logger.info(
                "analyst tape: status=%s feed=%s captured=%s alerts=%s",
                res.get("status"), res.get("feed_rows"),
                res.get("captured"), res.get("alerts"))
        except Exception as e:
            logger.error(f"analyst tape loop iteration failed: {e}")
        now = datetime.now(timezone.utc)
        market_window = now.weekday() < 5 and 11 <= now.hour < 22
        await asyncio.sleep((interval_min if market_window else offhours_min) * 60)


async def _macro_daily_loop():
    """Lightweight daily loop to recompute macro snapshot when new FRED data is detected.

    This is intentionally simple for MVP. It can be replaced later with the DB-driven scheduler_service.
    """

    # Run a few times/day to catch releases without needing precise calendars.
    interval_seconds = int(os.getenv("MACRO_DAILY_LOOP_INTERVAL_SECONDS", str(6 * 60 * 60)))
    orchestrator = MacroOrchestrator()
    while True:
        try:
            res = orchestrator.run_daily()
            logger.info(
                f"Macro loop: ok={res.ok} snapshot_written={res.snapshot_written} updated_series={len(res.updated_series)}"
            )
        except Exception as e:
            logger.error(f"Macro loop failed: {e}")
        await asyncio.sleep(max(300, interval_seconds))


def _alert_scan_health() -> dict:
    try:
        from app.alerts import service as alert_service
        return alert_service.scan_status()
    except Exception:
        return {}


# Health check
@app.get("/health")
async def health_check():
    """Health check endpoint"""
    try:
        # Check database connection — via to_thread + wait_for: the raw
        # call blocked the event loop on the pool's 30s wait, which both
        # stalls concurrent requests and turns a slow pool into a
        # healthcheck timeout. 10s ceiling: unhealthy fast beats
        # hanging at the curl limit.
        await asyncio.wait_for(
            asyncio.to_thread(db.execute_query, "SELECT 1"), timeout=10)
        return {
            "status": "healthy",
            "service": "python-worker",
            "timestamp": datetime.now().isoformat(),
            "universal_alert_scheduler": {
                "running": bool(getattr(universal_alert_scheduler, "is_running", False)),
                "started_at": getattr(universal_alert_scheduler, "started_at", None).isoformat() if getattr(universal_alert_scheduler, "started_at", None) else None,
                "last_event_processing_at": getattr(universal_alert_scheduler, "last_event_processing_at", None).isoformat() if getattr(universal_alert_scheduler, "last_event_processing_at", None) else None,
                "last_error": getattr(universal_alert_scheduler, "last_error", None),
                "last_job_run": getattr(universal_alert_scheduler, "last_job_run", {}) or {},
            },
            "alert_scan": _alert_scan_health(),
        }
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        raise HTTPException(status_code=503, detail=f"Service unhealthy: {str(e)}")


# Request models
class HistoricalDataRequest(BaseModel):
    symbol: str
    period: Optional[str] = "1y"
    include_fundamentals: bool = True
    include_options: bool = True
    calculate_indicators: bool = True


class RefreshDataRequest(BaseModel):
    symbol: str
    data_types: Optional[List[str]] = None  # None = all types
    force: bool = False


class SwingSignalRequest(BaseModel):
    symbol: str
    user_id: Optional[str] = None  # retained for API compatibility; portfolio inputs are explicit
    strategy_name: Optional[str] = "swing_trend"
    account_equity: Optional[float] = None
    current_portfolio_risk: float = 0.0
    open_trades: int = 0
    event_blocked: bool = False


# Data fetching endpoints
@app.post("/api/v1/fetch-historical-data")
async def fetch_historical_data(request: HistoricalDataRequest):
    """
    Fetch historical market data and calculate indicators on-demand
    
    Creates workflow execution record for audit trail
    
    Returns:
        Status and details of data fetched
    """
    try:
        logger.info(f"Fetching historical data for {request.symbol} (period: {request.period})")
        symbol = request.symbol.upper()

        data_types = [
            DataType.PRICE_HISTORICAL,
            DataType.FUNDAMENTALS,
            DataType.EARNINGS,
            DataType.INDUSTRY_PEERS
        ]

        # Refresh data
        refresh_result = refresh_manager.refresh_data(
            symbol=symbol,
            data_types=data_types,
            mode=RefreshMode.ON_DEMAND,
            force=True
        )

        # Indicators are auto-calculated after price data fetch
        indicators_status = None
        if request.calculate_indicators:
            indicators_result = refresh_manager.refresh_data(
                symbol=symbol,
                data_types=[DataType.INDICATORS],
                mode=RefreshMode.ON_DEMAND,
                force=True
            )
            indicators_result_obj = indicators_result.results.get('indicators')
            indicators_status = indicators_result_obj.status.value == 'success' if indicators_result_obj else False
        else:
            price_result = refresh_result.results.get('price_historical')
            indicators_status = price_result.status.value == 'success' if price_result else False

        # Get validation report if available
        validation_report = None
        try:
            validation_query = """
                SELECT report_json, overall_status, critical_issues, warnings, rows_dropped
                FROM data_validation_reports
                WHERE symbol = :symbol AND data_type = 'price_historical'
                ORDER BY validation_timestamp DESC
                LIMIT 1
            """
            validation_result = db.execute_query(validation_query, {"symbol": request.symbol.upper()})
            if validation_result:
                validation_report = json.loads(validation_result[0]['report_json'])
        except Exception as e:
            logger.debug(f"Could not fetch validation report (non-critical): {e}")
        
        # Check signal readiness
        signal_readiness = None
        try:
            readiness_result = signal_readiness_validator.check_readiness(
                symbol=request.symbol.upper(),
                signal_type="swing_trend"
            )
            signal_readiness = readiness_result.to_dict()
        except Exception as e:
            logger.debug(f"Could not check signal readiness (non-critical): {e}")
        
        # Build comprehensive result
        price_result = refresh_result.results.get('price_historical')
        fundamentals_result = refresh_result.results.get('fundamentals')
        earnings_result = refresh_result.results.get('earnings')
        industry_peers_result = refresh_result.results.get('industry_peers')
        
        # Get data source name from refresh manager
        data_source_name = refresh_manager.data_source.name
        
        # Get latest audit records to extract data source for each data type
        audit_query = """
            SELECT fetch_type, data_source, success, error_message
            FROM data_fetch_audit
            WHERE symbol = :symbol
            ORDER BY fetch_timestamp DESC
            LIMIT 10
        """
        audit_records = db.execute_query(audit_query, {"symbol": request.symbol.upper()})
        
        # Map data source by fetch type
        data_source_map = {}
        for record in audit_records:
            fetch_type = record.get('fetch_type')
            if fetch_type and fetch_type not in data_source_map:
                data_source_map[fetch_type] = record.get('data_source', data_source_name)
        
        result = {
            "success": refresh_result.total_failed == 0 and indicators_status,
            "symbol": request.symbol.upper(),
            "period": request.period,
            "data_source": data_source_name,  # Overall data source used
            "summary": {
                "total_requested": refresh_result.total_requested + (1 if request.calculate_indicators else 0),
                "total_successful": refresh_result.total_successful + (1 if indicators_status else 0),
                "total_failed": refresh_result.total_failed + (0 if indicators_status else 1),
                "total_skipped": refresh_result.total_skipped
            },
            "results": {
                "price_historical": {
                    "status": price_result.status.value if price_result else "failed",
                    "message": price_result.message if price_result else "Not requested",
                    "rows_affected": price_result.rows_affected if price_result else 0,
                    "error": price_result.error if price_result else None,
                    "data_source": data_source_map.get('price_historical', data_source_name),
                    "validation": validation_report
                },
                "fundamentals": {
                    "status": fundamentals_result.status.value if fundamentals_result else "not_requested",
                    "message": fundamentals_result.message if fundamentals_result else "Not requested",
                    "error": fundamentals_result.error if fundamentals_result else None,
                    "data_source": data_source_map.get('fundamentals', data_source_name)
                },
                "earnings": {
                    "status": earnings_result.status.value if earnings_result else "not_requested",
                    "message": earnings_result.message if earnings_result else "Not requested",
                    "rows_affected": earnings_result.rows_affected if earnings_result else 0,
                    "error": earnings_result.error if earnings_result else None,
                    "data_source": data_source_map.get('earnings', data_source_name)
                },
                "industry_peers": {
                    "status": industry_peers_result.status.value if industry_peers_result else "not_requested",
                    "message": industry_peers_result.message if industry_peers_result else "Not requested",
                    "error": industry_peers_result.error if industry_peers_result else None,
                    "data_source": data_source_map.get('industry_peers', data_source_name)
                },
                "indicators": {
                    "status": "success" if indicators_status else "failed",
                    "message": "Indicators calculated" if indicators_status else "Failed to calculate indicators",
                    "error": "Indicator calculation failed or not performed" if not indicators_status else None,
                    "data_source": "internal"  # Indicators are calculated internally, not from external source
                }
            },
            "signal_readiness": signal_readiness,
            "message": f"Refreshed {refresh_result.total_successful}/{refresh_result.total_requested} data types for {request.symbol.upper()} using {data_source_name}"
        }

        return result

    except Exception as e:
        logger.error(f"Error fetching historical data for {request.symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/refresh-data")
async def refresh_data(request: RefreshDataRequest):
    """
    Refresh data for a symbol
    
    Args:
        symbol: Stock symbol
        data_types: List of data types to refresh (None = all)
        force: Force refresh even if not needed
    """
    try:
        # Convert data type strings to DataType enum
        data_types = None
        if request.data_types:
            data_types = [DataType(dt) for dt in request.data_types]
        else:
            # All data types
            data_types = [
                DataType.PRICE_HISTORICAL,
                DataType.FUNDAMENTALS,
                DataType.NEWS,
                DataType.EARNINGS,
                DataType.INDUSTRY_PEERS
            ]
        
        result = refresh_manager.refresh_data(
            symbol=request.symbol.upper(),
            data_types=data_types,
            mode=RefreshMode.ON_DEMAND,
            force=request.force
        )
        
        return {
            "success": result.total_failed == 0,
            "symbol": request.symbol.upper(),
            "results": {k: {
                "status": v.status.value,
                "message": v.message,
                "error": v.error
            } for k, v in result.results.items()},
            "summary": {
                "total_requested": result.total_requested,
                "total_successful": result.total_successful,
                "total_failed": result.total_failed,
                "total_skipped": result.total_skipped
            }
        }
    except Exception as e:
        logger.error(f"Error refreshing data for {request.symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# Audit and validation endpoints
@app.get("/api/v1/data-fetch-audit/{symbol}")
async def get_data_fetch_audit(symbol: str, limit: int = 20):
    """Get data fetch audit history for a symbol"""
    try:
        query = """
            SELECT * FROM data_fetch_audit
            WHERE symbol = :symbol
            ORDER BY fetch_timestamp DESC
            LIMIT :limit
        """
        records = db.execute_query(query, {"symbol": symbol.upper(), "limit": limit})
        return {"symbol": symbol.upper(), "audit_records": records, "count": len(records)}
    except Exception as e:
        logger.error(f"Error fetching data fetch audit for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/data-validation-reports/{symbol}")
async def get_data_validation_reports(symbol: str, data_type: str = "price_historical", limit: int = 1):
    """Get latest data validation reports for a symbol"""
    try:
        query = """
            SELECT report_json FROM data_validation_reports
            WHERE symbol = :symbol AND data_type = :data_type
            ORDER BY validation_timestamp DESC
            LIMIT :limit
        """
        records = db.execute_query(query, {"symbol": symbol.upper(), "data_type": data_type, "limit": limit})
        
        reports = []
        for record in records:
            if record.get('report_json'):
                reports.append(json.loads(record['report_json']))
        
        return {"symbol": symbol.upper(), "data_type": data_type, "reports": reports, "count": len(reports)}
    except Exception as e:
        logger.error(f"Error fetching data validation reports for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/signal-readiness/{symbol}")
async def get_signal_readiness(symbol: str, signal_type: str = "any"):
    """Get signal readiness status for a symbol"""
    try:
        readiness = signal_readiness_validator.check_readiness(symbol.upper(), signal_type)
        return readiness.to_dict()
    except Exception as e:
        logger.error(f"Error checking signal readiness for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# Swing trading endpoints
@app.post("/api/v1/swing/signal")
async def generate_swing_signal(request: SwingSignalRequest):
    """
    Generate swing trading signal for a symbol
    
    Args:
        symbol: Stock symbol (e.g., TQQQ)
        user_id: Optional user ID for context
        strategy_name: Strategy name (default: swing_trend)
    
    Returns:
        Swing signal with entry/exit levels
    """
    try:
        symbol = request.symbol.upper()
        
        # Pre-flight check for signal readiness
        readiness = signal_readiness_validator.check_readiness(symbol, "swing_trend")
        if readiness.readiness_status == "not_ready":
            raise HTTPException(
                status_code=400,
                detail=f"Signal generation not possible for {symbol}: {'. '.join(readiness.readiness_reason)}"
            )
        elif readiness.readiness_status == "partial":
            logger.warning(f"⚠️ Generating signal for {symbol} with partial readiness: {'. '.join(readiness.readiness_reason)}")
        
        container = get_container()
        data_source = container.get('data_source')
        
        # Fetch historical data
        logger.info(f"Fetching historical data for {symbol} for swing signal")
        market_data = data_source.fetch_price_data(symbol, period="1y")
        
        if market_data is None or market_data.empty:
            raise HTTPException(
                status_code=404,
                detail=f"No market data available for {symbol}. Please refresh data first."
            )
        
        if len(market_data) < 50:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient data for {symbol}. Need at least 50 periods, have {len(market_data)}"
            )
        
        # Market context + persisted indicators/fundamentals
        from app.market_regime.compat import get_legacy_market_context
        from app.services.stock_insights_service import StockInsightsService
        from app.signal_engines.swing_regime_engine import SwingRegimeEngine
        
        market_context = get_legacy_market_context()
        insights = StockInsightsService()
        indicators = insights._fetch_indicators(symbol, market_data)
        fundamentals = insights._fetch_fundamentals(symbol)

        # Run SwingRegimeEngine (Layered model) for rich UI breakdown
        engine = SwingRegimeEngine()
        engine_result = engine.generate_signal(
            symbol=symbol,
            market_data=market_data,
            indicators=indicators,
            fundamentals=fundamentals,
            market_context=market_context,
        )
        result_dict = engine_result.to_dict()

        # Build Layer 1-5 payload for Streamlit
        regime = getattr(market_context.regime, "value", str(market_context.regime))
        direction_score = result_dict.get("metadata", {}).get("direction_score")
        try:
            prob_up = (float(direction_score) + 1.0) / 2.0 if direction_score is not None else None
        except Exception:
            prob_up = None
        prob_down = (1.0 - prob_up) if prob_up is not None else None

        confidence = float(result_dict.get("confidence", 0.0) or 0.0)

        # Allocation/vehicle suggestion for leveraged NASDAQ trading
        action = "HOLD"
        suggested_vehicle = "CASH"
        if prob_up is not None and prob_up > 0.65:
            action = "BUY"
            suggested_vehicle = "TQQQ"
        elif prob_down is not None and prob_down > 0.65:
            action = "BUY"
            suggested_vehicle = "SQQQ"

        allocation_pct = float(result_dict.get("position_size_pct", 0.0) or 0.0)

        layers = {
            "layer_1_regime": {
                "regime": regime,
                "regime_confidence": getattr(market_context, "regime_confidence", None),
                "nasdaq_trend": getattr(market_context, "nasdaq_trend", None),
                "vix": getattr(market_context, "vix", None),
                "yield_curve_spread": getattr(market_context, "yield_curve_spread", None),
                "breadth": getattr(market_context, "breadth", None),
            },
            "layer_2_direction": {
                "direction_score": direction_score,
                "prob_up": prob_up,
                "prob_down": prob_down,
                "confidence": confidence,
            },
            "layer_3_allocation": {
                "suggested_vehicle": suggested_vehicle,
                "allocation_pct": allocation_pct,
            },
            "layer_4_reality_adjustment": {
                "original_position_size": result_dict.get("metadata", {}).get("original_position_size"),
                "adjusted_position_size": result_dict.get("metadata", {}).get("adjusted_position_size"),
                "hold_duration_days": result_dict.get("metadata", {}).get("hold_duration_days"),
            },
            "layer_5_daily_output": {
                "date": datetime.now().date().isoformat(),
                "action": action,
                "symbol": suggested_vehicle,
                "allocation_pct": allocation_pct,
                "confidence": confidence,
                "reasoning": result_dict.get("reasoning", []),
            },
        }

        # Backward-compatible response (keep existing fields)
        return {
            "symbol": symbol,
            "signal": result_dict.get("signal", "HOLD"),
            "confidence": confidence,
            "reason": " | ".join(result_dict.get("reasoning", [])[:8]) if result_dict.get("reasoning") else "",
            "metadata": {
                **(result_dict.get("metadata", {}) or {}),
                "entry_price_range": result_dict.get("entry_price_range"),
                "stop_loss": result_dict.get("stop_loss"),
                "take_profit": result_dict.get("take_profit"),
                "position_size_pct": result_dict.get("position_size_pct"),
            },
            "strategy": request.strategy_name or "swing_regime",
            "readiness": readiness.to_dict(),
            "engine": {
                "engine_name": result_dict.get("engine_name"),
                "engine_version": result_dict.get("engine_version"),
                "engine_tier": result_dict.get("engine_tier"),
            },
            "layers": layers,
            "market_context": {
                "regime": regime,
                "regime_confidence": getattr(market_context, "regime_confidence", None),
                "vix": getattr(market_context, "vix", None),
                "nasdaq_trend": getattr(market_context, "nasdaq_trend", None),
                "breadth": getattr(market_context, "breadth", None),
                "yield_curve_spread": getattr(market_context, "yield_curve_spread", None),
                "timestamp": getattr(market_context, "timestamp", None).isoformat() if getattr(market_context, "timestamp", None) else None,
            },
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error generating swing signal for {request.symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/swing/risk/check")
async def check_swing_risk(request: SwingSignalRequest):
    """Run the canonical swing opportunity and deterministic risk engine."""
    try:
        from app.risk import PortfolioConstraints, RiskAssessment
        from app.swing_opportunity import build_swing_opportunity_graph

        final = await build_swing_opportunity_graph().ainvoke({
            "symbol": request.symbol.upper(),
            "risk_constraints": PortfolioConstraints(
                account_equity=request.account_equity,
                current_portfolio_risk=request.current_portfolio_risk,
                open_trades=request.open_trades,
            ).model_dump(),
        })
        if final.get("error"):
            raise HTTPException(status_code=422, detail=final["error"])
        return RiskAssessment.model_validate(final["risk"]).model_dump(mode="json")
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error checking swing risk for %s: %s", request.symbol, e, exc_info=True)
        raise HTTPException(status_code=500, detail="Swing risk assessment failed")


# Register screener endpoints
from app.api_screener import register_screener_endpoints
register_screener_endpoints(app)


# Live price endpoint
@app.get("/api/v1/live-price/{symbol}")
async def get_live_price(symbol: str):
    """Get live/current price for a symbol"""
    try:
        from app.data_sources import get_data_source
        
        data_source = get_data_source()
        current_price = data_source.fetch_current_price(symbol.upper())
        
        if current_price is None:
            raise HTTPException(
                status_code=404,
                detail=f"Could not fetch live price for {symbol}"
            )
        
        return {
            "symbol": symbol.upper(),
            "price": current_price,
            "timestamp": datetime.now().isoformat(),
            "source": data_source.__class__.__name__
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching live price for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# Calculate indicators endpoint
@app.post("/api/v1/calculate-indicators/{symbol}")
async def calculate_indicators(symbol: str, force: bool = False):
    """Calculate indicators for a symbol"""
    try:
        service = IndicatorService()
        success = service.calculate_indicators(symbol.upper())
        
        if not success:
            raise HTTPException(
                status_code=500,
                detail=f"Failed to calculate indicators for {symbol}"
            )
        
        return {
            "success": True,
            "symbol": symbol.upper(),
            "message": "Indicators calculated successfully"
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error calculating indicators for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# Strategy execution request model
class StrategyExecuteRequest(BaseModel):
    symbol: str
    strategy_name: Optional[str] = None
    user_id: Optional[str] = None


# Strategy execution endpoint
@app.post("/api/v1/strategy/execute")
async def execute_strategy(request: StrategyExecuteRequest):
    """Execute a trading strategy for a symbol"""
    try:
        symbol = request.symbol.upper()
        strategy_name = request.strategy_name
        user_id = request.user_id
        container = get_container()
        strategy_service = container.get('strategy_service')
        data_source = container.get('data_source')
        
        # Fetch indicators
        from app.utils.database_helper import DatabaseQueryHelper
        indicators_data = DatabaseQueryHelper.get_latest_indicators(symbol)
        
        if not indicators_data:
            raise HTTPException(
                status_code=404,
                detail=f"No indicators found for {symbol}. Calculate indicators first."
            )
        
        # Get current price from raw_market_data_daily (indicators don't have close)
        stock_data = DatabaseQueryHelper.get_stock_by_symbol(symbol, "raw_market_data_daily")
        current_price = stock_data.get('close', 0) if stock_data else 0
        
        # Convert to indicators dict format expected by strategy
        import pandas as pd
        indicators = {
            'price': pd.Series([current_price]),
            'ema20': pd.Series([indicators_data.get('ema20', 0)]),
            'ema50': pd.Series([indicators_data.get('ema50', 0)]),
            'sma200': pd.Series([indicators_data.get('sma200', 0)]),
            'rsi': pd.Series([indicators_data.get('rsi', 0)]),
            'macd': pd.Series([indicators_data.get('macd', 0)]),
            'macd_signal': pd.Series([indicators_data.get('macd_signal', 0)]),
            'macd_histogram': pd.Series([indicators_data.get('macd_histogram', 0)]),
            'atr': pd.Series([indicators_data.get('atr', 0)]),
            'volume': pd.Series([indicators_data.get('volume', 0)]),
            'long_term_trend': pd.Series([indicators_data.get('long_term_trend', 'neutral')]),
            'medium_term_trend': pd.Series([indicators_data.get('medium_term_trend', 'neutral')])
        }
        
        # Fetch market data
        market_data = data_source.fetch_price_data(symbol, period="1y")
        
        # Execute strategy
        strategy_result = strategy_service.execute_strategy(
            strategy_name=strategy_name or DEFAULT_STRATEGY,
            indicators=indicators,
            market_data=market_data,
            context={'symbol': symbol, 'user_id': user_id}
        )
        
        return {
            "symbol": symbol,
            "strategy": strategy_result.strategy_name,
            "signal": strategy_result.signal.upper(),
            "confidence": strategy_result.confidence,
            "reason": strategy_result.reason,
            "metadata": strategy_result.metadata
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error executing strategy for {request.symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# Data source configuration endpoint
@app.get("/api/v1/data-source/config")
async def get_data_source_config():
    """Get current data source configuration"""
    try:
        from app.data_sources import get_data_source, DEFAULT_DATA_SOURCE, DATA_SOURCES
        from app.config import settings
        
        # Check if Massive is available
        try:
            from app.data_sources.massive_source import MASSIVE_AVAILABLE
            massive_available = MASSIVE_AVAILABLE
        except ImportError:
            massive_available = False
        
        # Get primary and fallback sources from config (Industry Standard pattern)
        from app.data_sources import (
            PRIMARY_DATA_SOURCE, FALLBACK_DATA_SOURCE
        )
        
        # Get source names from config
        primary_source_name = PRIMARY_DATA_SOURCE
        fallback_source_name = FALLBACK_DATA_SOURCE if FALLBACK_DATA_SOURCE else None
        
        # Get current composite source (with fallback if configured)
        current_source = get_data_source(primary_source_name)  # This returns composite if fallback is configured
        source_name = current_source.name
        
        # If current source is composite, extract primary and fallback names
        if hasattr(current_source, 'primary_source') and hasattr(current_source, 'fallback_source'):
            # It's a composite source
            primary_source_name = current_source.primary_source.name
            fallback_source_name = current_source.fallback_source.name if current_source.fallback_source else None
        elif hasattr(current_source, 'primary_source'):
            # It's a fallback source (legacy)
            primary_source_name = current_source.primary_source.name
            if hasattr(current_source, 'fallback_source') and current_source._use_fallback:
                fallback_source_name = current_source.fallback_source.name
        else:
            # Single source
            primary_source_name = source_name
            fallback_source_name = None
        
        # Get available sources
        available_sources = list(DATA_SOURCES.keys())
        
        # Debug information to help diagnose configuration issues
        debug_info = {
            "config_default_provider": settings.default_data_provider,
            "massive_enabled_from_config": settings.massive_enabled,
            "massive_api_key_set": bool(settings.massive_api_key),
            "massive_api_key_length": len(settings.massive_api_key) if settings.massive_api_key else 0,
            "massive_available": massive_available,
            "data_sources_registry": list(DATA_SOURCES.keys()),
            "default_data_source": DEFAULT_DATA_SOURCE,
            "why_not_massive": "massive not in DATA_SOURCES" if "massive" not in DATA_SOURCES else "massive is available"
        }
        
        return {
            "current_source": source_name,
            "primary_source": primary_source_name,
            "fallback_source": fallback_source_name,
            "default_provider": settings.default_data_provider,  # Legacy
            "primary_provider": settings.primary_data_provider,  # New config
            "fallback_provider": settings.fallback_data_provider,  # New config
            "available_sources": available_sources,
            "massive_enabled": settings.massive_enabled,
            "massive_configured": bool(settings.massive_api_key),
            "yahoo_finance_enabled": settings.yahoo_finance_enabled,
            "debug": debug_info
        }
    except Exception as e:
        logger.error(f"Error getting data source config: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


class AgentRunRequest(BaseModel):
    agent: str
    scope: str = "market"
    symbol: Optional[str] = None
    portfolio_id: Optional[str] = None
    current_position: float = 0.0
    current_weight: Optional[float] = None
    target_weight: Optional[float] = None
    reconciliation_safe: bool = True
    horizon: str = "swing"
    mode: str = "analysis"
    persist: bool = False
    explain: bool = True
    account_equity: Optional[float] = None
    settled_cash: Optional[float] = None
    unsettled_cash: Optional[float] = None
    buying_power: Optional[float] = None
    portfolio_heat: Optional[float] = None
    event: Optional[Dict[str, Any]] = None
    event_reaction: Optional[Dict[str, Any]] = None


@app.get("/api/v1/market-data/quote/{symbol}")
async def get_canonical_live_quote(symbol: str):
    from app.market_data.service import get_market_data_service
    quote = await get_market_data_service().get_quote(symbol.upper())
    if quote is None:
        raise HTTPException(status_code=404, detail=f"No live quote available for {symbol.upper()}")
    return {
        "symbol": quote.symbol,
        "price": quote.price,
        "change": quote.change,
        "change_percent": quote.change_percent,
        "as_of": quote.as_of.isoformat() if quote.as_of else None,
        "fetched_at": quote.fetched_at.isoformat(),
        "provider": quote.provider,
        "freshness": "LIVE_CACHE_OR_PROVIDER",
        "cache_ttl_seconds": 60,
    }


@app.get("/api/v1/fundamental-momentum/{symbol}")
async def get_fundamental_momentum(symbol: str):
    from app.fundamental_intelligence import FundamentalMomentumStore
    assessment = FundamentalMomentumStore().latest(symbol.upper())
    return {
        "symbol": symbol.upper(),
        "available": assessment is not None,
        "assessment": assessment.model_dump(mode="json") if assessment else None,
    }


@app.get("/api/v1/fundamental-momentum-screen")
async def screen_fundamental_momentum(min_score: float = 55, label: Optional[str] = None, limit: int = 100):
    rows = db.execute_query(
        """
        SELECT DISTINCT ON (symbol) symbol, as_of_date, score, label,
               eps_revision_14d, eps_revision_30d, revenue_revision_30d,
               growth_acceleration, revision_breadth, net_revision_breadth,
               coverage, guidance_direction, reasons, source, rules_version
        FROM fundamental_momentum_assessments
        WHERE score IS NOT NULL AND score >= :min_score
          AND (CAST(:label AS text) IS NULL OR label = :label)
        ORDER BY symbol, as_of_date DESC
        LIMIT :limit
        """,
        {"min_score": min_score, "label": label, "limit": min(1000, max(1, limit))},
    )
    return {"count": len(rows), "results": rows}


@app.get("/api/v1/agents")
async def list_canonical_agents():
    return {"agents": [
        {"id": "market_regime", "name": "Market Regime", "scopes": ["market"], "status": "available"},
        {"id": "swing_review", "name": "Swing Review", "scopes": ["stock", "portfolio"], "status": "available"},
        {"id": "fundamental_intelligence", "name": "Fundamental Intelligence", "scopes": ["stock"], "status": "available"},
        {"id": "event_review", "name": "Event Review", "scopes": ["market", "stock"], "status": "available"},
        {"id": "risk_assessment", "name": "Risk Assessment", "scopes": ["stock"], "status": "available"},
        {"id": "portfolio_review", "name": "Portfolio Review", "scopes": ["portfolio"], "status": "manual_only"},
        {"id": "day_trading", "name": "Day Trading", "scopes": ["market", "stock"], "status": "unavailable_intraday_contract"},
        {"id": "live_execution", "name": "Live Execution", "scopes": ["portfolio", "stock"], "status": "disabled"},
    ]}


@app.post("/api/v1/agent-runs")
async def run_canonical_agent(request: AgentRunRequest):
    if request.mode == "live":
        raise HTTPException(status_code=403, detail="live agent execution is disabled")
    if request.agent in {"swing_review", "fundamental_intelligence", "risk_assessment"} and not request.symbol:
        raise HTTPException(status_code=400, detail="symbol is required for this agent")
    if request.agent == "portfolio_review" and not request.portfolio_id:
        raise HTTPException(status_code=400, detail="portfolio_id is required for portfolio review")
    try:
        if request.agent == "market_regime":
            from app.market_regime import build_market_regime_graph
            result = await build_market_regime_graph(use_llm=False).ainvoke({
                "market_event": request.event,
                "event_reaction": request.event_reaction,
            })
        elif request.agent in {"swing_review", "risk_assessment"}:
            from app.swing_opportunity import build_swing_opportunity_graph
            result = await build_swing_opportunity_graph(use_llm=False).ainvoke({
                "symbol": request.symbol.upper(),
                "current_position": request.current_position,
                "current_weight": request.current_weight,
                "target_weight": request.target_weight,
                "reconciliation_safe": request.reconciliation_safe,
                "market_event": request.event,
                "event_reaction": request.event_reaction,
            })
        elif request.agent == "fundamental_intelligence":
            from app.fundamental_intelligence import build_fundamental_intelligence_graph
            result = await build_fundamental_intelligence_graph().ainvoke({"symbol": request.symbol.upper()})
        elif request.agent == "portfolio_review":
            from app.portfolio_review import run_portfolio_review
            review = await run_portfolio_review(
                request.portfolio_id,
                account_equity=request.account_equity,
                settled_cash=request.settled_cash,
                unsettled_cash=request.unsettled_cash,
                buying_power=request.buying_power,
                portfolio_heat=request.portfolio_heat,
                persist=request.persist,
            )
            result = review.model_dump(mode="json")
        elif request.agent == "event_review":
            from app.market_events import resolve_current_market_event
            event = resolve_current_market_event()
            result = {"market_event": event.model_dump(mode="json") if event else None}
        else:
            raise HTTPException(status_code=400, detail=f"unsupported agent: {request.agent}")
        if isinstance(result, dict) and result.get("error"):
            raise HTTPException(status_code=422, detail=result["error"])
        if request.explain and isinstance(result, dict):
            from app.trading_explanation import TradingExplanationService
            result["explanation"] = TradingExplanationService(use_llm=True).explain(
                request.agent, result).model_dump(mode="json")
        return {"status": "completed", "agent": request.agent, "result": result}
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("agent run failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail="agent run failed")


if __name__ == "__main__":
    import uvicorn
    workers = int(os.getenv("UVICORN_WORKERS", "1"))
    if workers and int(workers) > 1:
        uvicorn.run("app.api_server:app", host="0.0.0.0", port=8001, workers=int(workers))
    else:
        uvicorn.run(app, host="0.0.0.0", port=8001)

