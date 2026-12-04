import concurrent.futures
import json
import os
import signal
import socket
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import redis

from app.config import settings
from app.database import init_database, db
from app.observability.context import set_ingestion_run_id
from app.observability import audit
from app.observability.logging import get_logger
from app.data_management.refresh_manager import DataRefreshManager
from app.data_management.refresh_strategy import RefreshMode, DataType
from app.services.stock_grades.service import get_stock_grades_service
from app.services.optimized_fmp_loader import optimized_fmp_loader
from app.services.investment_health_service import investment_health_service


logger = get_logger("redis_stream_job_worker")


@dataclass
class DataLoadJobPayload:
    run_id: str
    portfolio_id: Optional[str]
    symbol: str
    data_types: List[str]
    force: bool
    attempt: int = 1
    max_attempts: int = 3


@dataclass
class PortfolioAnalysisJobPayload:
    run_id: str
    portfolio_id: Optional[str]
    symbol: str
    asset_type: str
    target_date: str
    profile: str = ""
    attempt: int = 1
    max_attempts: int = 3


@dataclass
class PortfolioRebalanceJobPayload:
    run_id: str
    portfolio_id: Optional[str]
    target_date: str
    profile: str
    attempt: int = 1
    max_attempts: int = 3


@dataclass
class TradingDecisionV3JobPayload:
    run_id: str
    portfolio_id: Optional[str]
    symbol: str
    as_of_date: str = ""
    attempt: int = 1
    max_attempts: int = 3


@dataclass
class FairValueWarmupJobPayload:
    run_id: str
    portfolio_id: Optional[str]
    symbol: str
    force: bool = False
    attempt: int = 1
    max_attempts: int = 3


# Data types whose refresh can move valuation inputs (fundamentals, estimates,
# statements, consensus). Price/news types are excluded — fair value is
# price-independent, so price refreshes must not trigger recomputation.
_FV_INPUT_DATA_TYPES = {
    "fundamentals",
    "earnings",
    "income_statements",
    "balance_sheets",
    "cash_flow_statements",
    "financial_ratios",
    "financial_growth",
    "income_statement_growth",
    "balance_sheet_growth",
    "cash_flow_growth",
    "consensus_data",
    "analyst_ratings",
    "price_targets",
    "financial_scores",
    "company_profile",
}


class RedisStreamWorker:
    def __init__(
        self,
        redis_url: str,
        stream_key: str = "ts:jobs",
        group: str = "python-workers",
        consumer: Optional[str] = None,
        block_ms: int = 5000,
        max_retries: int = 3,
        idle_retry_seconds: int = 2,
    ):
        self.redis_url = redis_url
        self.stream_key = stream_key
        self.group = group
        # Ordered lane list — own stream first, then spill lanes this
        # worker is allowed to drain when idle. JOB_STREAMS wins; a
        # ts:worker:config override (admin) hot-reloads each loop.
        env_streams = os.getenv("JOB_STREAMS", "")
        self.streams: List[str] = (
            [s.strip() for s in env_streams.split(",") if s.strip()]
            or [stream_key])
        # eligibility is structural — a worker simply never subscribes
        # to streams it may not run (batch/agents stay exclusive).
        self.concurrency = int(os.getenv("JOB_CONCURRENCY", "4"))
        self._executor: Optional[
            concurrent.futures.ThreadPoolExecutor] = None
        self._futures: Dict[str, "concurrent.futures.Future"] = {}
        self._tls = threading.local()
        self._lanes_checked_at = 0.0
        # stable identity = container hostname (docker sets HOSTNAME);
        # restarts reuse the same consumer name instead of stacking
        # uuid ghosts in the group. Explicit env still wins.
        self.consumer = (
            consumer
            or os.getenv("JOB_STREAM_CONSUMER")
            or socket.gethostname()
            or f"worker-{uuid.uuid4()}")
        self._stopping = threading.Event()
        # in-flight: msg_id → {stream, deadline_at} — one entry per
        # running job (concurrency), the watchdog checks them all.
        self._inflight: Dict[str, Dict[str, Any]] = {}
        # reclaimed: msg_id → {stream, fields} — claimed-to-self
        # entries the consume loop feeds to the pool in order.
        self._reclaimed_pending: Dict[str, Dict[str, Any]] = {}
        self._last_visibility_extend = 0.0
        self.visibility_extend_seconds = int(
            os.getenv("JOB_VISIBILITY_EXTEND_SECONDS", "25"))
        self._last_janitor_at = 0.0
        self.janitor_interval_seconds = int(
            os.getenv("JOB_JANITOR_INTERVAL_SECONDS", "3600"))
        self.janitor_idle_ms = int(
            os.getenv("JOB_JANITOR_IDLE_MS", str(3600 * 1000)))
        self.scheduled_max_attempts = int(
            os.getenv("JOB_SCHEDULED_MAX_ATTEMPTS", "3"))
        self.max_defers = int(
            os.getenv("JOB_MAX_DEFERS", "50"))
        self.block_ms = block_ms
        self.max_retries = max_retries
        self.idle_retry_seconds = idle_retry_seconds

        self.remaining_pref = "ts:run:remaining:"
        self.has_fail_pref = "ts:run:has_failures:"

        self.dlq_stream_key = os.getenv("JOB_DLQ_STREAM_KEY", "ts:jobs:dlq")

        self.stream_maxlen = int(os.getenv("JOB_STREAM_MAXLEN", "10000"))
        self.dlq_maxlen = int(os.getenv("JOB_DLQ_MAXLEN", "2000"))

        self.pending_min_idle_ms = int(os.getenv("JOB_PENDING_MIN_IDLE_MS", "60000"))
        self.pending_claim_batch = int(os.getenv("JOB_PENDING_CLAIM_BATCH", "10"))
        self.pending_claim_interval_seconds = int(os.getenv("JOB_PENDING_CLAIM_INTERVAL_SECONDS", "5"))
        self._last_claim_at = 0.0
        self._pending_claim_start: Dict[str, str] = {}

        self.fmp_rate_limit_calls = int(os.getenv("JOB_RATE_LIMIT_FMP_CALLS", "0"))
        self.fmp_rate_limit_window_seconds = float(os.getenv("JOB_RATE_LIMIT_FMP_WINDOW_SECONDS", "0"))

        self.job_done_ttl_seconds = int(os.getenv("JOB_DONE_TTL_SECONDS", str(7 * 24 * 3600)))
        self.job_lock_ttl_seconds = int(os.getenv("JOB_LOCK_TTL_SECONDS", str(30 * 60)))
        # per-consumer health — a shared hash lets a healthy peer's
        # writes mask a wedged worker (autoheal goes blind). Each
        # container's healthcheck reads only its own key.
        self.health_key_base = os.getenv(
            "JOB_WORKER_HEALTH_KEY", "ts:jobs:worker:health")
        self.health_key = f"{self.health_key_base}:{self.consumer}"
        self._health_last_write_at = 0.0
        self.health_write_interval_seconds = int(os.getenv("JOB_WORKER_HEALTH_WRITE_INTERVAL_SECONDS", "10"))
        self._metric_reclaimed = 0
        self._metric_errors = 0
        self._metric_dlq = 0
        self._metric_claim_errors = 0
        self._last_claim_error_log_at = 0.0
        self.claim_error_log_interval_seconds = int(os.getenv("JOB_CLAIM_ERROR_LOG_INTERVAL_SECONDS", "30"))

        self._loop_error_count = 0
        self._last_loop_error_log_at = 0.0
        self.loop_error_log_interval_seconds = int(os.getenv("JOB_LOOP_ERROR_LOG_INTERVAL_SECONDS", "15"))

        # liveness watchdog — the kubelet-probe equivalent. A job
        # that overruns its deadline means this process is poison:
        # wait_for CANNOT kill a to_thread zombie (the regex wedge)
        # and asyncio.run then blocks forever in
        # shutdown_default_executor. os._exit is the only remedy —
        # docker's restart policy resurrects us and XAUTOCLAIM hands
        # our pending messages to a live worker.
        self._progress_at = time.monotonic()
        self.watchdog_grace_seconds = int(
            os.getenv("JOB_WATCHDOG_GRACE_SECONDS", "60"))
        self.watchdog_stall_seconds = int(
            os.getenv("JOB_WATCHDOG_STALL_SECONDS", "300"))
        # blanket deadline for non-scheduled payloads (no registry
        # timeout); scheduled jobs tighten to _JOB_TIMEOUT per name
        self.job_deadline_seconds = int(
            os.getenv("JOB_WATCHDOG_JOB_DEADLINE_SECONDS", "1800"))
        self.max_deliveries = int(
            os.getenv("JOB_MAX_DELIVERIES", "5"))
        self._watchdog_started = False

        self.r = redis.Redis.from_url(
            redis_url,
            decode_responses=True,
            retry_on_timeout=True,
            health_check_interval=30,
        )
        self.refresh_manager = DataRefreshManager()

    def _cur_stream(self) -> str:
        """The stream of the message currently being processed on this
        thread (set by _process_message), or the primary stream for
        group-level chores. threading.local keeps pool threads' lanes
        independent."""
        return getattr(self._tls, "stream", None) or self.stream_key

    def _dlq_for(self, stream: str) -> str:
        return (self.dlq_stream_key if stream == self.stream_key
                else f"{stream}:dlq")

    def _refresh_streams(self):
        """Hot lane config — an admin override in ts:worker:config
        (fields: this consumer name, else 'default') reorders the drain
        list without a redeploy. Read once per loop; a bad value is
        ignored, never widened past ts:* streams."""
        now = time.time()
        if now - self._lanes_checked_at < 5:
            return
        self._lanes_checked_at = now
        try:
            raw = (self.r.hget("ts:worker:config", self.consumer)
                   or self.r.hget("ts:worker:config", "default"))
            if not raw:
                return
            lanes = json.loads(raw)
            if (isinstance(lanes, list) and lanes and all(
                    isinstance(s, str) and s.startswith("ts:")
                    for s in lanes)):
                if lanes != self.streams:
                    logger.info("lane override applied: %s", lanes)
                    self.streams = lanes
        except Exception:
            pass

    def _recreate_redis_client(self):
        self.r = redis.Redis.from_url(
            self.redis_url,
            decode_responses=True,
            retry_on_timeout=True,
            health_check_interval=30,
        )

    def _wait_for_redis(self):
        backoff_s = 1.0
        while True:
            try:
                if self.r.ping():
                    return
            except Exception as e:
                now = time.time()
                if now - self._last_loop_error_log_at >= self.loop_error_log_interval_seconds:
                    self._last_loop_error_log_at = now
                    logger.warning(f"Redis not ready yet (url={self.redis_url}): {e}")
                try:
                    self._recreate_redis_client()
                except Exception:
                    pass

            time.sleep(backoff_s)
            backoff_s = min(30.0, backoff_s * 1.5)

    def ensure_group(self):
        for s in self.streams:
            try:
                self.r.xgroup_create(
                    name=s, groupname=self.group, id="0-0",
                    mkstream=True)
            except redis.ResponseError as e:
                if "BUSYGROUP" not in str(e):
                    raise

    def _xadd_trim(self, stream: str, fields: Dict[str, Any], maxlen: int):
        if maxlen > 0:
            return self.r.xadd(stream, fields, maxlen=maxlen, approximate=True)
        return self.r.xadd(stream, fields)

    def _rate_limit(self, provider: str):
        if provider != "fmp":
            return
        if self.fmp_rate_limit_calls <= 0 or self.fmp_rate_limit_window_seconds <= 0:
            return

        window = int(self.fmp_rate_limit_window_seconds)
        now = int(time.time())
        window_start = now - (now % window)
        key = f"ts:rl:{provider}:{window_start}"

        try:
            count = self.r.incr(key)
            if count == 1:
                self.r.expire(key, window)
            if count > self.fmp_rate_limit_calls:
                ttl = self.r.ttl(key)
                sleep_s = max(1.0, float(ttl) if ttl and ttl > 0 else float(window))
                time.sleep(sleep_s)
        except Exception:
            # Fail open: rate limiting should not break ingestion.
            return

    def _is_cancel_requested(self, run_id: str) -> bool:
        try:
            rows = db.execute_query(
                """
                SELECT COALESCE(metadata->>'cancel_requested_at','') AS canceled
                FROM data_ingestion_runs
                WHERE run_id = CAST(:run_id AS uuid)
                LIMIT 1
                """,
                {"run_id": run_id},
            )
            if not rows:
                return False
            return bool((rows[0].get("canceled") or "").strip())
        except Exception:
            return False

    def _parse_payload(self, raw: str) -> DataLoadJobPayload:
        d = json.loads(raw)
        return DataLoadJobPayload(
            run_id=d["run_id"],
            portfolio_id=d.get("portfolio_id"),
            symbol=d["symbol"],
            data_types=list(d.get("data_types") or []),
            force=bool(d.get("force")),
            attempt=int(d.get("attempt") or 1),
            max_attempts=int(d.get("max_attempts") or 3),
        )

    def _parse_analysis_payload(self, raw: str) -> PortfolioAnalysisJobPayload:
        d = json.loads(raw)
        return PortfolioAnalysisJobPayload(
            run_id=d["run_id"],
            portfolio_id=d.get("portfolio_id"),
            symbol=d["symbol"],
            asset_type=str(d.get("asset_type") or "stock"),
            target_date=str(d.get("target_date") or ""),
            profile=str(d.get("profile") or ""),
            attempt=int(d.get("attempt") or 1),
            max_attempts=int(d.get("max_attempts") or 3),
        )

    def _parse_rebalance_payload(self, raw: str) -> PortfolioRebalanceJobPayload:
        d = json.loads(raw)
        return PortfolioRebalanceJobPayload(
            run_id=d["run_id"],
            portfolio_id=d.get("portfolio_id"),
            target_date=str(d.get("target_date") or ""),
            profile=str(d.get("profile") or ""),
            attempt=int(d.get("attempt") or 1),
            max_attempts=int(d.get("max_attempts") or 3),
        )

    def _parse_trading_decision_v3_payload(self, raw: str) -> TradingDecisionV3JobPayload:
        d = json.loads(raw)
        return TradingDecisionV3JobPayload(
            run_id=d["run_id"],
            portfolio_id=d.get("portfolio_id"),
            symbol=d["symbol"],
            as_of_date=str(d.get("as_of_date") or ""),
            attempt=int(d.get("attempt") or 1),
            max_attempts=int(d.get("max_attempts") or 3),
        )

    def _parse_fair_value_warmup_payload(self, raw: str) -> FairValueWarmupJobPayload:
        d = json.loads(raw)
        return FairValueWarmupJobPayload(
            run_id=d["run_id"],
            portfolio_id=d.get("portfolio_id"),
            symbol=d["symbol"],
            force=bool(d.get("force")),
            attempt=int(d.get("attempt") or 1),
            max_attempts=int(d.get("max_attempts") or 3),
        )

    def _map_data_types(self, data_types: List[str]) -> List[DataType]:
        mapping = {dt.value: dt for dt in DataType}
        mapping["market_news"] = DataType.NEWS
        out: List[DataType] = []
        for dt in data_types:
            if dt in mapping:
                out.append(mapping[dt])
        return out

    def _is_grades_type(self, dt: str) -> bool:
        return dt in {"stock_grades", "analyst_ratings", "consensus_data", "price_targets"}

    def _run_refresh(self, payload: DataLoadJobPayload) -> Dict[str, Any]:
        sym = payload.symbol.strip().upper()
        dt = list(payload.data_types or [])

        main_types = [x for x in dt if not self._is_grades_type(x)]
        grades_requested = any(self._is_grades_type(x) for x in dt)

        results: Dict[str, Any] = {"symbol": sym, "data_types": dt, "main": None, "grades": None}

        if main_types:
            self._rate_limit("fmp")
            mapped = self._map_data_types(main_types)
            if mapped:
                refresh_mode_env = (os.getenv("JOB_REFRESH_MODE") or "on_demand").strip().lower()
                refresh_mode = RefreshMode.ON_DEMAND if refresh_mode_env == "on_demand" else RefreshMode.PERIODIC
                r = self.refresh_manager.refresh_data(
                    symbol=sym,
                    data_types=mapped,
                    mode=refresh_mode,
                    force=payload.force,
                )
                results["main"] = self._to_jsonable(r.to_dict())

        if grades_requested:
            self._rate_limit("fmp")

            requested_grades_types = [x for x in dt if self._is_grades_type(x)]

            grades_result: Dict[str, Any] = {
                "symbol": sym,
                "requested": requested_grades_types,
                "results": {},
                "errors": [],
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }

            # Backward compatible: keep calling the async grades service when any grades-type is requested.
            # NOTE: this service historically covered grades + consensus, but not necessarily price_targets.
            try:
                grades_service = get_stock_grades_service()
                import asyncio

                async def _do():
                    from app.services.data_sources.base import DataSourceType

                    return await grades_service.refresh_symbol_data(
                        sym,
                        DataSourceType.FMP,
                        include_consensus=True,
                    )

                service_resp = asyncio.run(_do())
                grades_result["service"] = service_resp
            except Exception as e:
                grades_result["errors"].append(f"stock_grades_service_failed: {e}")

            # Explicitly fetch/store each requested analyst data type so runs are not silently missing.
            try:
                if "analyst_ratings" in requested_grades_types:
                    ratings = optimized_fmp_loader.get_analyst_ratings(sym, force=payload.force)
                    grades_result["results"]["analyst_ratings"] = {"status": "success", "rows": len(ratings or [])}
            except Exception as e:
                grades_result["results"]["analyst_ratings"] = {"status": "failed", "error": str(e)}
                grades_result["errors"].append(f"analyst_ratings_failed: {e}")

            try:
                if "consensus_data" in requested_grades_types:
                    consensus = optimized_fmp_loader.get_consensus_data(sym, force=payload.force)
                    grades_result["results"]["consensus_data"] = {"status": "success", "rows": len(consensus or [])}
            except Exception as e:
                grades_result["results"]["consensus_data"] = {"status": "failed", "error": str(e)}
                grades_result["errors"].append(f"consensus_data_failed: {e}")

            try:
                if "price_targets" in requested_grades_types:
                    pts = optimized_fmp_loader.get_price_targets(sym, force=payload.force)
                    grades_result["results"]["price_targets"] = {"status": "success", "rows": len(pts or [])}
            except Exception as e:
                grades_result["results"]["price_targets"] = {"status": "failed", "error": str(e)}
                grades_result["errors"].append(f"price_targets_failed: {e}")

            try:
                if "stock_grades" in requested_grades_types:
                    grades = optimized_fmp_loader.get_stock_grades(sym, force=payload.force)
                    grades_result["results"]["stock_grades"] = {"status": "success", "rows": len(grades or [])}
            except Exception as e:
                grades_result["results"]["stock_grades"] = {"status": "failed", "error": str(e)}
                grades_result["errors"].append(f"stock_grades_failed: {e}")

            results["grades"] = grades_result

        # Event-driven fair-value recompute: if this refresh landed
        # fundamentals-feeding data, resolve the symbol's fair value after the
        # refresh completes. The resolver's inputs-watermark check makes this
        # a cheap no-op when inputs did not actually change; price-only
        # refreshes never reach this point (price is not a fair-value input).
        fv_types = [x for x in dt if str(x).strip().lower() in _FV_INPUT_DATA_TYPES]
        if fv_types:
            try:
                from app.fair_value_v2.resolver import FairValueV2Resolver
                fv_result, fv_meta = FairValueV2Resolver().resolve(sym)
                results["fair_value"] = {
                    "triggered_by": sorted(fv_types),
                    "fair_value": fv_result.fair_value,
                    "regime": fv_result.regime,
                    "reused": bool(fv_meta.get("reused")),
                    "reason": fv_meta.get("reason"),
                    "run_id": fv_meta.get("run_id"),
                }
            except Exception as e:
                results["fair_value"] = {"error": str(e), "triggered_by": sorted(fv_types)}

        # Same trigger: fresh fundamentals ⇒ derived signals (expectation-gap
        # flywheel + earnings calendar) are stale. compute_flywheel cascades
        # into refresh_earnings_calendar, so the Saturday
        # weekly_fundamentals_enhanced load picks up new quarterly prints.
        if fv_types:
            try:
                from app.providers.financial_modeling_prep.client import EnhancedFMPClient
                from app.signals.expectation_gap import compute_flywheel
                fly = compute_flywheel(EnhancedFMPClient.from_settings(), sym)
                results["flywheel"] = {
                    "triggered_by": sorted(fv_types),
                    "gap_score": fly.get("gap_score"),
                    "next_earnings": str((fly.get("earnings") or {}).get("next_earnings_date") or "") or None,
                }
            except Exception as e:
                results["flywheel"] = {"error": str(e), "triggered_by": sorted(fv_types)}

        return results

    def _run_portfolio_analysis(self, payload: PortfolioAnalysisJobPayload) -> Dict[str, Any]:
        sym = payload.symbol.strip().upper()
        asset_type = (payload.asset_type or "stock").strip() or "stock"
        target_date = (payload.target_date or "").strip()
        if not target_date:
            target_date = time.strftime("%Y-%m-%d", time.gmtime())

        profile = (getattr(payload, "profile", None) or "").strip().lower()
        if profile == "weekly_health":
            score = investment_health_service.compute_for_symbol(
                portfolio_id=str(payload.portfolio_id or "").strip(),
                symbol=sym,
                as_of_date_str=target_date,
            )
            investment_health_service.upsert_score(
                portfolio_id=str(payload.portfolio_id or "").strip(),
                score=score,
            )
            changes = investment_health_service.compute_changes(
                portfolio_id=str(payload.portfolio_id or "").strip(),
                as_of_date_str=target_date,
            )
            return {
                "symbol": sym,
                "profile": profile,
                "as_of_date": target_date,
                "score": score.__dict__,
                "changes_preview": changes[:20],
            }

        # Generate universal signal (python-worker internal call)
        import asyncio
        from app.api.universal_backtest_api import SignalRequest, get_universal_signal

        async def _do():
            req = SignalRequest(symbol=sym, date=target_date, asset_type=asset_type)
            return await get_universal_signal(req)

        resp = asyncio.run(_do())
        if not isinstance(resp, dict) or not resp.get("success"):
            raise RuntimeError(f"universal_signal_failed: {resp}")

        data = resp.get("data") or {}
        signal_block = data.get("signal") or {}
        signal_value = str(signal_block.get("signal") or "HOLD").strip().upper() or "HOLD"
        confidence = float(signal_block.get("confidence") or 0.0)
        reasoning = list(signal_block.get("reasoning") or [])
        metadata = dict(signal_block.get("metadata") or {})
        metadata["asset_type"] = asset_type
        metadata["target_date"] = target_date

        # Persist signal to stock_signals so operator/admin tooling can inspect recent signals
        from app.signal_engines.base import SignalResult, SignalType, EngineTier
        from app.repositories.signal_repository import SignalRepository

        try:
            st = SignalType(signal_value)
        except Exception:
            st = SignalType.HOLD

        result = SignalResult(
            engine_name="universal",
            engine_version="1.0.0",
            engine_tier=EngineTier.BASIC,
            symbol=sym,
            signal=st,
            confidence=confidence,
            position_size_pct=0.0,
            timeframe="swing",
            entry_price_range=None,
            stop_loss=None,
            take_profit=[],
            reasoning=reasoning,
            metadata=metadata,
        )
        SignalRepository.save_signal_result(result)

        # Emit universal event for downstream alerts/notifications (same pipeline as ratings alerts)
        try:
            from datetime import datetime
            from app.services.universal_alert_service_enhanced import UniversalEvent, EntityType
            from app.services.universal_alert_service_enhanced import universal_alert_service

            source_id = f"signal_generated:{sym}:{signal_value}:{target_date}:universal"
            event_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"portfolio_analysis:{payload.run_id}:{source_id}"))
            event = UniversalEvent(
                event_id=event_id,
                event_type="signal_generated",
                entity_type=EntityType.STOCK,
                entity_id=sym,
                event_data={
                    "symbol": sym,
                    "signal": signal_value,
                    "confidence": confidence,
                    "engine": "universal",
                    "asset_type": asset_type,
                    "target_date": target_date,
                    "run_id": payload.run_id,
                },
                previous_data=None,
                event_timestamp=datetime.utcnow(),
                data_source="portfolio_analysis",
                source_id=source_id,
                confidence_score=min(1.0, max(0.0, confidence)),
                correlation_id=payload.run_id,
                tags=["portfolio_analysis"],
            )
            import asyncio

            async def _emit():
                return await universal_alert_service.event_repo.save_event(event)

            asyncio.run(_emit())
        except Exception:
            pass

        return {
            "symbol": sym,
            "asset_type": asset_type,
            "target_date": target_date,
            "profile": getattr(payload, "profile", ""),
            "signal": signal_value,
            "confidence": confidence,
        }

    def _run_portfolio_rebalance(self, payload: PortfolioRebalanceJobPayload) -> Dict[str, Any]:
        # Forward-compatible stub.
        # Future: compute rebalance proposal, persist it, emit a rebalance_recommended event.
        target_date = (payload.target_date or "").strip()
        if not target_date:
            target_date = time.strftime("%Y-%m-%d", time.gmtime())

        try:
            audit.log_event(
                level="info",
                provider="worker",
                operation="portfolio_rebalance_executed",
                symbol=None,
                context={
                    "portfolio_id": payload.portfolio_id,
                    "target_date": target_date,
                    "profile": payload.profile,
                },
            )
        except Exception:
            pass

        return {
            "portfolio_id": payload.portfolio_id,
            "target_date": target_date,
            "profile": payload.profile,
            "status": "ok",
        }

    def _run_trading_decision_v3(self, payload: TradingDecisionV3JobPayload) -> Dict[str, Any]:
        sym = payload.symbol.strip().upper()
        as_of_date = (payload.as_of_date or "").strip() or None

        from app.services.trading_decision_v3_service import TradingDecisionV3Service

        service = TradingDecisionV3Service()
        decisions = service.run_and_persist([sym], as_of_date=as_of_date)
        d = decisions[0] if decisions else None
        if d is None:
            raise RuntimeError("no_decision_generated")

        return {
            "symbol": d.symbol,
            "as_of_date": d.as_of_date,
            "state": d.state,
            "phase": d.phase,
            "extension": d.extension,
            "action": d.action,
            "confidence": d.confidence,
            "price": d.price,
            "opportunity_score": (d.features or {}).get("opportunity_score"),
            "volume_context": (d.features or {}).get("volume_context"),
            "reasons": d.reasons,
        }

    def _run_fair_value_warmup(self, payload: FairValueWarmupJobPayload) -> Dict[str, Any]:
        sym = payload.symbol.strip().upper()
        # Prime first — a fresh book add typically has no daily_bars
        # (spot_at_run=None → no upside/decision), no fundamentals
        # snapshots, and no earnings index. All best-effort: a missing
        # leg degrades the run, it shouldn't kill it.
        try:
            from app.market_data import bars as bars_mod
            bars_mod.live(sym, period="2y")
        except Exception as exc:
            logger.debug("warmup bars %s: %s", sym, exc)
        try:
            from app.signals import earnings_calendar
            earnings_calendar.refresh_earnings_calendar(sym)
        except Exception as exc:
            logger.debug("warmup earnings calendar %s: %s", sym, exc)
        try:
            from app.data_management.refresh_manager import (
                DataRefreshManager, RefreshMode)
            DataRefreshManager().refresh_fundamentals_bundle(
                sym, mode=RefreshMode.ON_DEMAND)
        except Exception as exc:
            logger.debug("warmup fundamentals %s: %s", sym, exc)
        from app.fair_value_v2.resolver import FairValueV2Resolver
        result, meta = FairValueV2Resolver().resolve(sym, force=payload.force)
        return {
            "symbol": sym,
            "fair_value": result.fair_value,
            "scenario_fair_values": result.scenario_fair_values or {},
            "regime": result.regime,
            "reused": bool(meta.get("reused")),
            "reason": meta.get("reason"),
            "run_id": meta.get("run_id"),
            "run_as_of": meta.get("run_as_of"),
        }

    def _maybe_reclaim_pending(self):
        now = time.time()
        if now - self._last_claim_at < self.pending_claim_interval_seconds:
            return
        self._last_claim_at = now
        for s in self.streams:
            self._tls.stream = s
            self._reclaim_stream_pending(s)
        self._tls.stream = None

    def _reclaim_stream_pending(self, stream: str):
        try:
            # JUSTID — claims ownership without incrementing
            # deliveries_count. Reclaim loops run every few seconds;
            # counting each sweep toward the poison bound would
            # quarantine healthy long-waiting messages. Our own
            # ts:job:reclaims counter is the durable poison record.
            # Returns (next_start_id, [msg_id, ...], deleted_ids).
            res = self.r.xautoclaim(
                name=stream,
                groupname=self.group,
                consumername=self.consumer,
                min_idle_time=self.pending_min_idle_ms,
                start_id=self._pending_claim_start.get(stream, "0-0"),
                count=self.pending_claim_batch,
                justid=True,
            )
        except Exception as e:
            self._metric_claim_errors += 1
            now2 = time.time()
            if now2-self._last_claim_error_log_at >= self.claim_error_log_interval_seconds:
                self._last_claim_error_log_at = now2
                logger.warning(f"XAUTOCLAIM failed (stream={stream} group={self.group} consumer={self.consumer}): {e}")
            return

        if not res or len(res) < 2:
            return

        try:
            next_start = res[0]
            if next_start:
                self._pending_claim_start[stream] = next_start
        except Exception:
            pass

        messages = res[1] or []
        for msg_id in messages:
            if (msg_id in self._reclaimed_pending
                    or msg_id in self._inflight):
                continue
            self._metric_reclaimed += 1
            # poison bound — a message claimed max_deliveries times
            # is a kill-switch input: each consumer it reaches dies on
            # it. Reclaims are counted in our own durable counter
            # (JUSTID claims don't bump deliveries_count, so true
            # re-deliveries after process death still accrue) and
            # quarantine to the DLQ instead of letting it crash-loop
            # the whole group.
            reclaims = self._bump_reclaim_count(msg_id)
            if reclaims >= self.max_deliveries:
                fields = self._fields_for(msg_id) or {}
                self._quarantine(msg_id, fields)
                continue
            fields = self._fields_for(msg_id)
            if fields is None:
                # trimmed while pending — nothing left to run; ack
                # it out of the PEL so it stops resurfacing
                try:
                    self.r.xack(stream, self.group, msg_id)
                except Exception:
                    pass
                continue
            # claimed to self.consumer — the consume loop picks it up
            # from _reclaimed_pending and feeds the pool in order.
            self._reclaimed_pending[msg_id] = {"stream": stream,
                                               "fields": fields}

        if messages:
            logger.info(f"Reclaimed {len(messages)} pending message(s) (stream={stream} group={self.group} consumer={self.consumer})")
            self._maybe_write_health()

    def _bump_reclaim_count(self, msg_id: str) -> int:
        """Durable poison counter — survives consumer restarts. Kept
        in our own key (not deliveries_count) because visibility
        extends use JUSTID claims which deliberately don't bump it."""
        key = f"ts:job:reclaims:{msg_id}"
        try:
            n = self.r.incr(key)
            self.r.expire(key, 24 * 3600)
            return int(n or 0)
        except Exception:
            return 0

    def _fields_for(self, msg_id: str) -> Optional[Dict[str, Any]]:
        try:
            rows = self.r.xrange(self._cur_stream(), min=msg_id,
                                 max=msg_id, count=1)
            return rows[0][1] if rows else None
        except Exception:
            return None

    def _extend_inflight_visibility(self):
        """SQS ChangeMessageVisibility equivalent — self-claim each
        in-flight message with JUSTID (resets idle, no delivery bump)
        so a healthy long-running job is never reclaimed mid-flight.
        Runs ahead of pending_min_idle_ms, which only exists for true
        orphans."""
        now = time.time()
        if now - self._last_visibility_extend \
                < self.visibility_extend_seconds:
            return
        self._last_visibility_extend = now
        for mid, rec in list(self._inflight.items()):
            try:
                self.r.xautoclaim(
                    name=rec["stream"], groupname=self.group,
                    consumername=self.consumer, min_idle_time=0,
                    start_id=mid, count=1, justid=True)
            except Exception:
                pass

    def _prune_ghost_consumers(self):
        """Janitor — consumer names outlive their containers (each
        restart minted a uuid before we moved to hostnames). A dead
        consumer's name sits in the group forever; drop entries that
        have been idle past the threshold AND hold nothing pending.
        Pending-bearing ghosts keep their name so their messages stay
        attributable — XAUTOCLAIM rescues the work either way."""
        now = time.time()
        if now - self._last_janitor_at < self.janitor_interval_seconds:
            return
        self._last_janitor_at = now
        for s in self.streams:
            try:
                for c in self.r.xinfo_consumers(s, self.group):
                    if (c.get("name") != self.consumer
                            and int(c.get("pending") or 0) == 0
                            and int(c.get("idle") or 0) > self.janitor_idle_ms):
                        self.r.xgroup_delconsumer(
                            s, self.group, c["name"])
                        logger.info("Pruned ghost consumer %s on %s",
                                    c["name"], s)
            except Exception:
                pass

    def _deliveries(self, msg_id: str) -> int:
        """Durable per-message delivery count from the PEL — survives
        consumer restarts, unlike an in-process counter."""
        try:
            pend = self.r.xpending_range(
                self._cur_stream(), self.group, min=msg_id, max=msg_id,
                count=1)
            if pend:
                return int(pend[0].get("deliveries_count") or 0)
        except Exception:
            pass
        return 0

    def _quarantine(self, msg_id: str, fields: Dict[str, Any]):
        """DLQ + ack a poison message so it can never crash-loop the
        consumer group again."""
        self._metric_dlq += 1
        try:
            self._xadd_trim(
                self._dlq_for(self._cur_stream()),
                {"job_id": fields.get("job_id"),
                 "source_msg_id": msg_id,
                 "job_type": fields.get("job_type"),
                 "payload": fields.get("payload"),
                 "error": f"poison: {self.max_deliveries} deliveries",
                 "failed_at": time.strftime(
                     "%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                self.dlq_maxlen)
        finally:
            self.r.xack(self._cur_stream(), self.group, msg_id)
        logger.error(
            f"Quarantined poison message {msg_id} "
            f"(type={fields.get('job_type')}) after "
            f"{self.max_deliveries} deliveries → DLQ")

    def _job_done_key(self, job_id: str) -> str:
        return f"ts:job:done:{job_id}"

    def _job_lock_key(self, job_id: str) -> str:
        return f"ts:job:lock:{job_id}"

    def _job_finalized_key(self, job_id: str) -> str:
        return f"ts:job:finalized:{job_id}"

    def _try_acquire_job_lock(self, job_id: str) -> bool:
        try:
            return bool(self.r.set(self._job_lock_key(job_id), self.consumer, nx=True, ex=self.job_lock_ttl_seconds))
        except Exception:
            return True

    def _release_job_lock(self, job_id: str):
        try:
            self.r.delete(self._job_lock_key(job_id))
        except Exception:
            return

    def _mark_job_done(self, job_id: str):
        try:
            self.r.set(self._job_done_key(job_id), "1", ex=self.job_done_ttl_seconds)
        except Exception:
            return

    def _is_job_done(self, job_id: str) -> bool:
        try:
            return self.r.get(self._job_done_key(job_id)) == "1"
        except Exception:
            return False

    def _finalize_once(self, run_id: str, job_id: str) -> int:
        key = self._job_finalized_key(job_id)
        try:
            if self.r.set(key, "1", nx=True, ex=24 * 3600):
                remaining = self._decrement_remaining(run_id)
                self._finish_run_if_done(run_id, remaining)
                return remaining
            return -1
        except Exception:
            return -1

    def _maybe_write_health(self):
        now = time.time()
        if now - self._health_last_write_at < self.health_write_interval_seconds:
            return
        self._health_last_write_at = now
        try:
            self.r.hset(
                self.health_key,
                mapping={
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "ts_epoch": str(now),   # healthcheck reads this
                    "consumer": self.consumer,
                    "stream": ",".join(self.streams),
                    "group": self.group,
                    "reclaimed": str(self._metric_reclaimed),
                    "errors": str(self._metric_errors),
                    "dlq": str(self._metric_dlq),
                    "claim_errors": str(self._metric_claim_errors),
                },
            )
            self.r.expire(self.health_key, 3600)
        except Exception:
            return

    def _send_to_dlq(self, payload: DataLoadJobPayload, job_id: Optional[str], error: str, msg_id: str):
        self._xadd_trim(
            self._dlq_for(self._cur_stream()),
            {
                "job_id": job_id or "",
                "source_msg_id": msg_id,
                "job_type": "portfolio_data_load",
                "payload": json.dumps(payload.__dict__),
                "error": (error or "")[:500],
                "failed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            self.dlq_maxlen,
        )

    def _send_rebalance_to_dlq(self, payload: PortfolioRebalanceJobPayload, job_id: Optional[str], error: str, msg_id: str):
        self._xadd_trim(
            self._dlq_for(self._cur_stream()),
            {
                "job_id": job_id or "",
                "source_msg_id": msg_id,
                "job_type": "portfolio_rebalance",
                "payload": json.dumps(payload.__dict__),
                "error": (error or "")[:500],
                "failed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            self.dlq_maxlen,
        )

    def _send_analysis_to_dlq(self, payload: PortfolioAnalysisJobPayload, job_id: Optional[str], error: str, msg_id: str):
        self._xadd_trim(
            self._dlq_for(self._cur_stream()),
            {
                "job_id": job_id or "",
                "source_msg_id": msg_id,
                "job_type": "portfolio_analysis",
                "payload": json.dumps(payload.__dict__),
                "error": (error or "")[:500],
                "failed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            self.dlq_maxlen,
        )

    def _send_trading_decision_v3_to_dlq(self, payload: TradingDecisionV3JobPayload, job_id: Optional[str], error: str, msg_id: str):
        self._xadd_trim(
            self._dlq_for(self._cur_stream()),
            {
                "job_id": job_id or "",
                "source_msg_id": msg_id,
                "job_type": "trading_decision_v3",
                "payload": json.dumps(payload.__dict__),
                "error": (error or "")[:500],
                "failed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            self.dlq_maxlen,
        )

    def _send_fair_value_warmup_to_dlq(self, payload: FairValueWarmupJobPayload, job_id: Optional[str], error: str, msg_id: str):
        self._xadd_trim(
            self._dlq_for(self._cur_stream()),
            {
                "job_id": job_id or "",
                "source_msg_id": msg_id,
                "job_type": "fair_value_warmup",
                "payload": json.dumps(payload.__dict__),
                "error": (error or "")[:500],
                "failed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            self.dlq_maxlen,
        )

    def _run_scheduled_job(self, msg_id: str, fields: Dict[str, Any],
                           raw_payload: str):
        """A named JOBS-registry job (job_type=scheduled_job).

        Dedupe mirrors the typed payloads: the producer's name lock
        (ts:joblock:<name>, released here via the `claim` token) gates
        fire-side; the job_id lock/done keys gate consumer-side so a
        reclaimed message can't double-run while a peer executes."""
        try:
            payload = json.loads(raw_payload)
        except Exception:
            payload = {}
        name = str(payload.get("name") or "")
        claim = str(payload.get("claim") or "")
        job_id = str(fields.get("job_id") or "")
        try:
            if job_id and self._is_job_done(job_id):
                self._clear_queued_marker(name, claim)
                return
            if job_id and not self._try_acquire_job_lock(job_id):
                # peer consumer holds it — ack + re-enqueue, same as
                # the main path's lock_not_acquired deferral. Defer
                # count is capped: each re-enqueue mints a NEW entry,
                # so deliveries_count can't bound this loop.
                defer_n = int(fields.get("defer_count") or 0)
                if defer_n >= self.max_defers:
                    self._clear_queued_marker(name, claim)
                    self._quarantine(msg_id, fields)
                    return
                self._xadd_trim(
                    self._cur_stream(),
                    {**fields,
                     "defer_count": str(defer_n + 1),
                     "deferred_reason": "lock_not_acquired",
                     "deferred_from_msg_id": msg_id},
                    self.stream_maxlen)
                return
            if name and not self._claim_still_current(name, claim):
                # fencing — a newer dispatch superseded this tick's
                # claim (queue backlog + lock-TTL expiry replays every
                # stale tick; the latest one wins, the rest skip)
                logger.info(
                    "stale scheduled dispatch for %s skipped "
                    "(claim superseded)", name)
                self._clear_queued_marker(name, claim)
                return
            if name:
                import asyncio
                from app.api.board_api import _run_job, _JOB_TIMEOUT
                # tighten the blanket deadline to this job's real
                # timeout — past it, the watchdog kills the process
                rec = self._inflight.get(msg_id)
                if rec is not None:
                    rec["deadline_at"] = (
                        time.monotonic()
                        + _JOB_TIMEOUT.get(name, 10 * 60)
                        + self.watchdog_grace_seconds)
                p = payload.get("params")
                params = json.loads(p) if isinstance(p, str) and p \
                    else (p if isinstance(p, dict) else None)
                asyncio.run(_run_job(name, params))
            if job_id:
                self._mark_job_done(job_id)
                self._release_job_lock(job_id)
        except Exception as e:
            logger.error(f"scheduled job {name} failed: {e}")
            if job_id:
                self._release_job_lock(job_id)
            attempt = int(payload.get("attempt") or 0) + 1
            if attempt < self.scheduled_max_attempts:
                # bounded retry — transient provider errors shouldn't
                # have to wait a full cadence for the next tick
                try:
                    payload["attempt"] = attempt
                    self._xadd_trim(
                        self._cur_stream(),
                        {"job_id": str(uuid.uuid4()),
                         "job_type": "scheduled_job",
                         "payload": json.dumps(payload),
                         "enqueued_at": time.strftime(
                             "%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                         "retry_of_msg_id": msg_id},
                        self.stream_maxlen)
                except Exception:
                    pass
            else:
                self._clear_queued_marker(name, claim)
                try:
                    self._xadd_trim(
                        self._dlq_for(self._cur_stream()),
                        {
                            "job_id": job_id,
                            "source_msg_id": msg_id,
                            "job_type": "scheduled_job",
                            "payload": raw_payload,
                            "error": str(e)[:500],
                            "failed_at": time.strftime(
                                "%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        },
                        self.dlq_maxlen)
                except Exception:
                    pass
        finally:
            if name and claim:
                try:
                    from app.workers.job_producer import release_job_lock
                    release_job_lock(name, claim)
                except Exception:
                    pass
            self.r.xack(self._cur_stream(), self.group, msg_id)

    def _clear_queued_marker(self, name: str, claim: str) -> None:
        """Terminal-path hygiene — the 'queued' jobstate marker lets
        scheduled-tick dispatch dedupe at the source, but a message
        that dies unprocessed (dup-done / quarantine / superseded /
        retry-cap DLQ) must not leave its marker pinned or the job
        is deduped until the marker's staleness bound lapses. Claim-
        matched: a newer dispatch's marker is never ours to clear —
        on a fencing skip the marker usually already belongs to the
        superseding claim, so this is a no-op then."""
        if not name or not claim:
            return
        try:
            from app.workers.job_producer import clear_jobstate, \
                jobstate_get
            st = jobstate_get(name)
            if st.get("status") == "queued" and \
                    st.get("claim") == claim:
                clear_jobstate(name)
        except Exception:
            pass

    def _claim_still_current(self, name: str, claim: str) -> bool:
        """Fencing — this message may run only while its claim token
        still owns the producer name-lock, or when the lock has simply
        expired with no successor (re-acquire it; exactly one of N
        racing stale copies wins the SET NX). A different token means
        a newer dispatch superseded this tick → skip."""
        from app.workers.job_producer import _LOCK_PREFIX
        try:
            cur = self.r.get(f"{_LOCK_PREFIX}{name}")
            if cur is not None:
                return cur == claim
            ttl = self.job_lock_ttl_seconds
            return bool(self.r.set(f"{_LOCK_PREFIX}{name}", claim,
                                   nx=True, ex=max(ttl, 60)))
        except Exception:
            return True  # Redis hiccup — run rather than drop work

    def _process_message(self, stream: str, msg_id: str,
                         fields: Dict[str, Any], reclaimed: bool = False):
        # watchdog deadline for the whole dispatch — cleared on exit;
        # _run_scheduled_job tightens it to the name's _JOB_TIMEOUT.
        # the _inflight entry lets the watchdog thread extend this
        # entry's PEL visibility so a healthy long job is never
        # reclaimed mid-flight.
        self._tls.stream = stream
        self._inflight[msg_id] = {
            "stream": stream,
            "deadline_at": (time.monotonic()
                            + self.job_deadline_seconds
                            + self.watchdog_grace_seconds)}
        self._reclaimed_pending.pop(msg_id, None)
        try:
            self._dispatch_message(msg_id, fields, reclaimed)
        finally:
            self._inflight.pop(msg_id, None)
            self._tls.stream = None

    def _dispatch_message(self, msg_id: str, fields: Dict[str, Any], reclaimed: bool = False):
        job_type = fields.get("job_type")
        raw_payload = fields.get("payload")
        if job_type not in {"portfolio_data_load", "portfolio_analysis", "portfolio_rebalance", "trading_decision_v3", "fair_value_warmup", "scheduled_job"} or not raw_payload:
            self.r.xack(self._cur_stream(), self.group, msg_id)
            return

        if job_type == "scheduled_job":
            self._run_scheduled_job(msg_id, fields, raw_payload)
            return

        is_analysis = job_type == "portfolio_analysis"
        is_rebalance = job_type == "portfolio_rebalance"
        is_td_v3 = job_type == "trading_decision_v3"
        is_fv = job_type == "fair_value_warmup"
        if is_analysis:
            payload: Any = self._parse_analysis_payload(raw_payload)
        elif is_rebalance:
            payload = self._parse_rebalance_payload(raw_payload)
        elif is_td_v3:
            payload = self._parse_trading_decision_v3_payload(raw_payload)
        elif is_fv:
            payload = self._parse_fair_value_warmup_payload(raw_payload)
        else:
            payload = self._parse_payload(raw_payload)

        run_uuid = uuid.UUID(payload.run_id)
        set_ingestion_run_id(run_uuid)

        job_id = str(fields.get("job_id") or "").strip()
        if job_id:
            if self._is_job_done(job_id):
                self.r.xack(self._cur_stream(), self.group, msg_id)
                return
            if not self._try_acquire_job_lock(job_id):
                # Another worker is likely processing the same logical job_id.
                # Keeping this entry pending leads to repeated re-delivery (PEL churn).
                # Industry standard behavior: ACK and defer by re-enqueueing —
                # capped, since each defer mints a new entry and
                # deliveries_count can't bound the loop.
                defer_n = int(fields.get("defer_count") or 0)
                if defer_n >= self.max_defers:
                    self._quarantine(msg_id, fields)
                    return
                try:
                    self.r.xack(self._cur_stream(), self.group, msg_id)
                except Exception:
                    pass
                try:
                    self._xadd_trim(
                        self._cur_stream(),
                        {
                            "job_id": job_id,
                            "job_type": job_type,
                            "payload": raw_payload,
                            "defer_count": str(defer_n + 1),
                            "enqueued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "deferred_reason": "lock_not_acquired",
                            "deferred_from_msg_id": msg_id,
                        },
                        self.stream_maxlen,
                    )
                except Exception:
                    pass
                return

        if self._is_cancel_requested(payload.run_id):
            audit.log_event(
                level="info",
                provider="worker",
                operation="job_canceled",
                symbol=getattr(payload, "symbol", None),
                context={"job_id": fields.get("job_id"), "reclaimed": reclaimed},
            )
            self.r.xack(self._cur_stream(), self.group, msg_id)
            remaining = self._decrement_remaining(payload.run_id)
            self._finish_run_if_done(payload.run_id, remaining)
            return

        audit.log_event(
            level="info",
            provider="worker",
            operation="job_started",
            symbol=getattr(payload, "symbol", None),
            context={
                "job_type": job_type,
                "data_types": getattr(payload, "data_types", None),
                "asset_type": getattr(payload, "asset_type", None),
                "target_date": getattr(payload, "target_date", None),
                "attempt": payload.attempt,
                "job_id": fields.get("job_id"),
                "reclaimed": reclaimed,
            },
        )

        start = time.time()
        try:
            if is_analysis:
                result = self._run_portfolio_analysis(payload)
            elif is_rebalance:
                result = self._run_portfolio_rebalance(payload)
            elif is_td_v3:
                result = self._run_trading_decision_v3(payload)
            elif is_fv:
                result = self._run_fair_value_warmup(payload)
            else:
                result = self._run_refresh(payload)
            dur_ms = int((time.time() - start) * 1000)
            audit.log_event(
                level="info",
                provider="worker",
                operation="job_finished",
                symbol=getattr(payload, "symbol", None),
                duration_ms=dur_ms,
                context=self._to_jsonable({"job_type": job_type, "data_types": getattr(payload, "data_types", None), "job_id": fields.get("job_id"), "reclaimed": reclaimed, "result": result}),
            )
            self.r.xack(self._cur_stream(), self.group, msg_id)
            if job_id:
                self._mark_job_done(job_id)
                self._release_job_lock(job_id)
                self._finalize_once(payload.run_id, job_id)
            else:
                remaining = self._decrement_remaining(payload.run_id)
                self._finish_run_if_done(payload.run_id, remaining)
            self._maybe_write_health()
        except Exception as e:
            dur_ms = int((time.time() - start) * 1000)
            audit.log_event(
                level="error",
                provider="worker",
                operation="job_failed",
                symbol=getattr(payload, "symbol", None),
                duration_ms=dur_ms,
                exception=e,
                context={
                    "job_type": job_type,
                    "data_types": getattr(payload, "data_types", None),
                    "asset_type": getattr(payload, "asset_type", None),
                    "target_date": getattr(payload, "target_date", None),
                    "attempt": payload.attempt,
                    "job_id": fields.get("job_id"),
                    "reclaimed": reclaimed,
                },
            )
            self._metric_errors += 1
            self._set_run_failed(payload.run_id)
            self.r.xack(self._cur_stream(), self.group, msg_id)

            if job_id:
                self._release_job_lock(job_id)

            # Retry or DLQ
            if payload.attempt >= payload.max_attempts:
                try:
                    if is_analysis:
                        self._send_analysis_to_dlq(payload, fields.get("job_id"), str(e), msg_id)
                    elif is_rebalance:
                        self._send_rebalance_to_dlq(payload, fields.get("job_id"), str(e), msg_id)
                    elif is_td_v3:
                        self._send_trading_decision_v3_to_dlq(payload, fields.get("job_id"), str(e), msg_id)
                    elif is_fv:
                        self._send_fair_value_warmup_to_dlq(payload, fields.get("job_id"), str(e), msg_id)
                    else:
                        self._send_to_dlq(payload, fields.get("job_id"), str(e), msg_id)
                    self._metric_dlq += 1
                except Exception:
                    pass
            else:
                if is_analysis:
                    self._requeue_analysis_with_backoff(payload, job_id or str(uuid.uuid4()), str(e))
                elif is_rebalance:
                    self._requeue_rebalance_with_backoff(payload, job_id or str(uuid.uuid4()), str(e))
                elif is_td_v3:
                    self._requeue_trading_decision_v3_with_backoff(payload, job_id or str(uuid.uuid4()), str(e))
                elif is_fv:
                    self._requeue_fair_value_warmup_with_backoff(payload, job_id or str(uuid.uuid4()), str(e))
                else:
                    self._requeue_with_backoff(payload, job_id or str(uuid.uuid4()), str(e))

            if job_id:
                self._finalize_once(payload.run_id, job_id)
            else:
                remaining = self._decrement_remaining(payload.run_id)
                self._finish_run_if_done(payload.run_id, remaining)
            self._maybe_write_health()

    def _to_jsonable(self, obj: Any) -> Any:
        if obj is None or isinstance(obj, (str, int, float, bool)):
            return obj
        if isinstance(obj, (list, tuple, set)):
            return [self._to_jsonable(x) for x in obj]
        if isinstance(obj, dict):
            out: Dict[str, Any] = {}
            for k, v in obj.items():
                try:
                    key = str(k)
                except Exception:
                    key = "<non_string_key>"
                out[key] = self._to_jsonable(v)
            return out
        to_dict = getattr(obj, "to_dict", None)
        if callable(to_dict):
            try:
                return self._to_jsonable(to_dict())
            except Exception:
                pass
        if hasattr(obj, "__dict__"):
            try:
                return self._to_jsonable(vars(obj))
            except Exception:
                pass
        try:
            return str(obj)
        except Exception:
            return "<unserializable>"

    def _decrement_remaining(self, run_id: str) -> int:
        key = self.remaining_pref + run_id
        try:
            n = self.r.decr(key)
            return int(n)
        except Exception:
            return -1

    def _set_run_failed(self, run_id: str):
        try:
            self.r.set(self.has_fail_pref + run_id, 1, ex=24 * 3600)
        except Exception:
            pass

    def _run_has_failures(self, run_id: str) -> bool:
        try:
            v = self.r.get(self.has_fail_pref + run_id)
            return v == "1"
        except Exception:
            return False

    def _finish_run_if_done(self, run_id: str, remaining: int):
        if remaining != 0:
            return
        status = "failed" if self._run_has_failures(run_id) else "success"
        try:
            audit.finish_run(uuid.UUID(run_id), status=status, metadata={"finished_by": "redis_stream_worker"})
        except Exception:
            # Fallback: best-effort direct update
            try:
                db.execute_update(
                    """
                    UPDATE data_ingestion_runs
                    SET finished_at = NOW(), status = :status
                    WHERE run_id = CAST(:run_id AS uuid)
                    """,
                    {"run_id": run_id, "status": status},
                )
            except Exception:
                pass

    def _requeue_with_backoff(self, payload: DataLoadJobPayload, job_id: str, last_error: str):
        if payload.attempt >= payload.max_attempts:
            return
        payload.attempt += 1
        raw = json.dumps(payload.__dict__)
        backoff = min(60, 2 ** (payload.attempt - 1))
        time.sleep(backoff)
        self._xadd_trim(
            self._cur_stream(),
            {
                "job_id": job_id,
                "job_type": "portfolio_data_load",
                "payload": raw,
                "enqueued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "requeued_from_error": last_error[:500],
            },
            self.stream_maxlen,
        )

    def _requeue_rebalance_with_backoff(self, payload: PortfolioRebalanceJobPayload, job_id: str, last_error: str):
        if payload.attempt >= payload.max_attempts:
            return
        payload.attempt += 1
        raw = json.dumps(payload.__dict__)
        backoff = min(60, 2 ** (payload.attempt - 1))
        time.sleep(backoff)
        self._xadd_trim(
            self._cur_stream(),
            {
                "job_id": job_id,
                "job_type": "portfolio_rebalance",
                "payload": raw,
                "enqueued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "requeued_from_error": last_error[:500],
            },
            self.stream_maxlen,
        )

    def _requeue_analysis_with_backoff(self, payload: PortfolioAnalysisJobPayload, job_id: str, last_error: str):
        if payload.attempt >= payload.max_attempts:
            return
        payload.attempt += 1
        raw = json.dumps(payload.__dict__)
        backoff = min(60, 2 ** (payload.attempt - 1))
        time.sleep(backoff)
        self._xadd_trim(
            self._cur_stream(),
            {
                "job_id": job_id,
                "job_type": "portfolio_analysis",
                "payload": raw,
                "enqueued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "requeued_from_error": last_error[:500],
            },
            self.stream_maxlen,
        )

    def _requeue_trading_decision_v3_with_backoff(self, payload: TradingDecisionV3JobPayload, job_id: str, last_error: str):
        if payload.attempt >= payload.max_attempts:
            return
        payload.attempt += 1
        raw = json.dumps(payload.__dict__)
        backoff = min(60, 2 ** (payload.attempt - 1))
        time.sleep(backoff)
        self._xadd_trim(
            self._cur_stream(),
            {
                "job_id": job_id,
                "job_type": "trading_decision_v3",
                "payload": raw,
                "enqueued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "requeued_from_error": last_error[:500],
            },
            self.stream_maxlen,
        )

    def _requeue_fair_value_warmup_with_backoff(self, payload: FairValueWarmupJobPayload, job_id: str, last_error: str):
        if payload.attempt >= payload.max_attempts:
            return
        payload.attempt += 1
        raw = json.dumps(payload.__dict__)
        backoff = min(60, 2 ** (payload.attempt - 1))
        time.sleep(backoff)
        self._xadd_trim(
            self._cur_stream(),
            {
                "job_id": job_id,
                "job_type": "fair_value_warmup",
                "payload": raw,
                "enqueued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "requeued_from_error": last_error[:500],
            },
            self.stream_maxlen,
        )

    def _watchdog_loop(self):
        """Daemon thread — exits the process when the worker can't
        prove liveness. Two triggers:
          1. in-flight job past _job_deadline_at (set per message;
             covers blocked-loop AND zombie-to_thread cases)
          2. consume loop itself stalled (no job running, yet no
             iteration progress — e.g. a hung blocking call)
        The only safe recovery is process death → docker restart →
        XAUTOCLAIM reassigns our pending messages."""
        while not self._stopping.is_set():
            time.sleep(10)
            now = time.monotonic()
            overdue = [(mid, rec) for mid, rec in
                       list(self._inflight.items())
                       if now > rec["deadline_at"]]
            if overdue:
                mid, rec = overdue[0]
                logger.error(
                    "JOB_WATCHDOG: in-flight job %s on %s exceeded its "
                    "deadline — exiting for restart "
                    "(consumer=%s)", mid, rec["stream"], self.consumer)
                os._exit(2)
            if not self._inflight:
                stall = now - self._progress_at
                if stall > self.watchdog_stall_seconds:
                    logger.error(
                        "JOB_WATCHDOG: consume loop stalled %.0fs — "
                        "exiting for restart (consumer=%s)",
                        stall, self.consumer)
                    os._exit(2)
            # liveness chores — off the consume loop so a long-running
            # job can't starve them:
            #  • extend our in-flight entry's visibility (beat the
            #    60s orphan threshold — otherwise peers reclaim a
            #    healthy job and the defer loop churns for hours)
            #  • sweep for orphaned pending entries (dead peers)
            #  • heartbeat for the container healthcheck
            #  • ghost-consumer pruning
            try:
                self._extend_inflight_visibility()
                self._maybe_reclaim_pending()
                self._maybe_write_health()
                self._prune_ghost_consumers()
            except Exception:
                pass

    def _start_watchdog(self):
        if self._watchdog_started:
            return
        self._watchdog_started = True
        threading.Thread(target=self._watchdog_loop,
                         name="job-watchdog", daemon=True).start()

    def _install_signal_handlers(self):
        """Warm shutdown — TERM/INT stop the loop; the in-flight job
        finishes (bounded by docker's stop grace), then we exit
        cleanly instead of being SIGKILLed mid-message. The stream's
        PEL still covers the ungraceful cases."""
        def _stop(signum, frame):
            logger.info("signal %s — draining and exiting",
                        signal.Signals(signum).name)
            self._stopping.set()
        signal.signal(signal.SIGTERM, _stop)
        signal.signal(signal.SIGINT, _stop)

    def _reap_futures(self):
        """Collect finished pool tasks — exceptions are job errors,
        not loop errors (the job's own catch already journaled)."""
        for mid in [m for m, f in self._futures.items() if f.done()]:
            f = self._futures.pop(mid)
            try:
                f.result()
            except Exception as e:
                self._metric_errors += 1
                logger.error("job task %s crashed: %s", mid, e)

    def run_forever(self):
        logger.info(
            f"Starting RedisStreamWorker consumer={self.consumer} "
            f"group={self.group} streams={self.streams} "
            f"concurrency={self.concurrency}")
        self._install_signal_handlers()
        self._start_watchdog()
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=self.concurrency,
            thread_name_prefix="job")
        # Ensure Redis is reachable before creating consumer group.
        # If Redis was restarted, the consumer group can disappear even if the stream key exists.
        self._wait_for_redis()
        while True:
            try:
                self.ensure_group()
                break
            except Exception as e:
                now = time.time()
                if now - self._last_loop_error_log_at >= self.loop_error_log_interval_seconds:
                    self._last_loop_error_log_at = now
                    logger.warning(f"Failed to ensure consumer group (stream={self.stream_key} group={self.group}): {e}")
                time.sleep(self.idle_retry_seconds)

        while not self._stopping.is_set():
            try:
                self._progress_at = time.monotonic()
                self._reap_futures()
                self._refresh_streams()
                # reclaimed work first — the watchdog thread claims
                # orphaned pending entries to this consumer and stashes
                # them here; feed the pool in lane order as slots open
                for mid, rec in list(self._reclaimed_pending.items()):
                    if self._stopping.is_set():
                        break
                    if (len(self._futures) >= self.concurrency
                            or mid in self._futures
                            or mid in self._inflight):
                        continue
                    self._futures[mid] = self._executor.submit(
                        self._process_message, rec["stream"], mid,
                        rec["fields"], True)
                if self._stopping.is_set():
                    break
                free = self.concurrency - len(self._futures)
                if free <= 0:
                    # pool saturated — park on the first completion
                    # instead of claiming work we can't start
                    concurrent.futures.wait(
                        set(self._futures.values()),
                        timeout=max(self.block_ms / 1000, 1),
                        return_when=concurrent.futures.FIRST_COMPLETED)
                    continue
                resp = self.r.xreadgroup(
                    groupname=self.group,
                    consumername=self.consumer,
                    streams={s: ">" for s in self.streams},
                    count=free,
                    block=self.block_ms,
                )
                if not resp:
                    continue

                # lane-preference order — own stream's entries claim
                # pool slots ahead of spill lanes' when slots are scarce
                order = {s: i for i, s in enumerate(self.streams)}
                resp.sort(key=lambda sm: order.get(sm[0], 99))
                for stream, messages in resp:
                    if self._stopping.is_set():
                        break
                    for msg_id, fields in messages:
                        self._futures[msg_id] = self._executor.submit(
                            self._process_message, stream, msg_id,
                            fields, False)

            except Exception as loop_err:
                self._loop_error_count += 1
                now = time.time()
                if now - self._last_loop_error_log_at >= self.loop_error_log_interval_seconds:
                    self._last_loop_error_log_at = now
                    logger.error(f"Worker loop error (count={self._loop_error_count}): {loop_err}")

                # Auto-recover from missing consumer group (common after Redis restarts).
                try:
                    msg = str(loop_err)
                    if "NOGROUP" in msg:
                        self.ensure_group()
                except Exception:
                    pass
                # Redis DNS resolution or transient connection failures can happen during container/network restarts.
                # Re-create the redis client to force a fresh DNS lookup and new TCP connection.
                try:
                    msg = str(loop_err)
                    if any(
                        s in msg
                        for s in [
                            "Name or service not known",
                            "Temporary failure in name resolution",
                            "Connection closed by server",
                            "Connection refused",
                            "ConnectionError",
                            # half-open sockets after a redis/docker
                            # restart fail every read as TimeoutError —
                            # without this the client is never rebuilt
                            # and the loop wedges permanently
                            "Timeout", "timed out",
                        ]
                    ):
                        self._recreate_redis_client()
                except Exception:
                    pass
                time.sleep(self.idle_retry_seconds)
        logger.info("worker %s stopped cleanly (consumer=%s)",
                    ",".join(self.streams), self.consumer)


def main():
    init_database()

    redis_url = os.getenv("REDIS_URL") or settings.redis_url
    stream_key = os.getenv("JOB_STREAM_KEY", "ts:jobs")
    group = os.getenv("JOB_STREAM_GROUP", "python-workers")
    consumer = os.getenv("JOB_STREAM_CONSUMER")

    w = RedisStreamWorker(redis_url=redis_url, stream_key=stream_key, group=group, consumer=consumer)
    w.run_forever()


if __name__ == "__main__":
    main()
