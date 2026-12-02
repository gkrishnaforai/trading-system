"""Worker resilience — watchdog deadline, poison bound, heartbeat."""
import json
import time
from unittest.mock import MagicMock

from app.workers.redis_stream_job_worker import RedisStreamWorker


def _worker():
    w = RedisStreamWorker.__new__(RedisStreamWorker)
    w.consumer = "t-w"
    w.job_deadline_seconds = 10
    w.watchdog_grace_seconds = 5
    w.max_deliveries = 3
    w.max_defers = 5
    w.scheduled_max_attempts = 2
    w.job_lock_ttl_seconds = 1800
    w._job_deadline_at = None
    w._inflight_msg_id = None
    w._reclaimed_pending = {}
    w._last_visibility_extend = 0.0
    w.visibility_extend_seconds = 25
    w._last_janitor_at = 0.0
    w.janitor_interval_seconds = 3600
    w.janitor_idle_ms = 3600000
    w._progress_at = time.monotonic()
    w._metric_dlq = 0
    w._metric_reclaimed = 0
    w.dlq_stream_key = "dlq"
    w.dlq_maxlen = 100
    w.stream_key = "s"
    w.stream_maxlen = 100
    w.group = "g"
    w.r = MagicMock()
    w._xadd_trim = MagicMock()
    return w


def test_deadline_set_and_cleared_around_dispatch():
    w = _worker()
    w._dispatch_message = MagicMock()
    w._process_message("1-1", {"job_type": "scheduled_job",
                             "payload": "{}"})
    assert w._job_deadline_at is None          # cleared in finally
    assert w._dispatch_message.called


def test_deadline_cleared_even_on_exception():
    w = _worker()
    w._dispatch_message = MagicMock(side_effect=RuntimeError("x"))
    try:
        w._process_message("1-1", {}, )
    except RuntimeError:
        pass
    assert w._job_deadline_at is None


def test_quarantine_dlqs_and_acks():
    w = _worker()
    w._quarantine("9-9", {"job_type": "scheduled_job",
                          "job_id": "j1", "payload": "{}"})
    w._xadd_trim.assert_called_once()
    args = w._xadd_trim.call_args[0]
    assert args[0] == "dlq" and "poison" in args[1]["error"]
    w.r.xack.assert_called_once_with("s", "g", "9-9")
    assert w._metric_dlq == 1


def test_deliveries_reads_pel():
    w = _worker()
    w.r.xpending_range.return_value = [
        {"deliveries_count": 4}]
    assert w._deliveries("1-1") == 4
    w.r.xpending_range.return_value = []
    assert w._deliveries("1-2") == 0
    w.r.xpending_range.side_effect = Exception("redis down")
    assert w._deliveries("1-3") == 0   # fail-open: don't quarantine blindly


def test_health_writes_ts_epoch():
    w = _worker()
    w.health_write_interval_seconds = 0
    w.health_key = "h"
    w._health_last_write_at = 0.0
    w._metric_reclaimed = w._metric_errors = 0
    w._metric_dlq = w._metric_claim_errors = 0
    w._maybe_write_health()
    mapping = w.r.hset.call_args[1]["mapping"]
    assert abs(time.time() - float(mapping["ts_epoch"])) < 5
    w.r.expire.assert_called_once_with("h", 3600)


def test_fencing_runs_when_claim_owns_lock():
    w = _worker()
    w.r.get.return_value = "tok1"
    assert w._claim_still_current("momentum", "tok1") is True


def test_fencing_skips_superseded_claim():
    w = _worker()
    w.r.get.return_value = "tok2"          # newer dispatch owns it
    assert w._claim_still_current("momentum", "tok1") is False


def test_fencing_reacquires_expired_lock():
    w = _worker()
    w.r.get.return_value = None
    w.r.set.return_value = True            # SET NX won the race
    assert w._claim_still_current("momentum", "tok1") is True
    w.r.set.return_value = False           # peer beat us to it
    assert w._claim_still_current("momentum", "tok1") is False


def test_visibility_extend_self_claims_justid():
    w = _worker()
    w._inflight_msg_id = "3-3"
    w._extend_inflight_visibility()
    kw = w.r.xautoclaim.call_args.kwargs
    assert kw["justid"] is True and kw["min_idle_time"] == 0
    assert kw["start_id"] == "3-3"


def test_visibility_skip_when_idle():
    w = _worker()
    w._extend_inflight_visibility()        # no in-flight → no-op
    w.r.xautoclaim.assert_not_called()


def test_reclaim_stashes_not_processes():
    w = _worker()
    w.pending_claim_interval_seconds = 0
    w.pending_claim_batch = 10
    w.pending_min_idle_ms = 1000
    w._pending_claim_start_id = "0-0"
    w._last_claim_at = 0.0
    w._last_claim_error_log_at = 0.0
    w.claim_error_log_interval_seconds = 30
    w._health_last_write_at = 0.0
    w.health_write_interval_seconds = 999
    w.r.xautoclaim.return_value = ("0-0", ["7-7"], [])
    w.r.incr.return_value = 1
    w.r.xrange.return_value = [("7-7", {"job_type": "x"})]
    w._maybe_reclaim_pending()
    assert "7-7" in w._reclaimed_pending
    w.r.xautoclaim.assert_called_once()
    assert w.r.xautoclaim.call_args.kwargs["justid"] is True


def test_reclaim_quarantines_on_own_counter():
    w = _worker()
    w.pending_claim_interval_seconds = 0
    w.pending_claim_batch = 10
    w.pending_min_idle_ms = 1000
    w._pending_claim_start_id = "0-0"
    w._last_claim_at = 0.0
    w._last_claim_error_log_at = 0.0
    w.claim_error_log_interval_seconds = 30
    w._health_last_write_at = 0.0
    w.health_write_interval_seconds = 999
    w.r.xautoclaim.return_value = ("0-0", ["7-7"], [])
    w.r.incr.return_value = 5              # ≥ max_deliveries(3)
    w.r.xrange.return_value = [("7-7", {"job_type": "x"})]
    w._maybe_reclaim_pending()
    assert "7-7" not in w._reclaimed_pending
    w._xadd_trim.assert_called_once()      # → DLQ
    w.r.xack.assert_called_once_with("s", "g", "7-7")


def test_defer_cap_quarantines_instead_of_reenqueue():
    w = _worker()
    w._is_job_done = MagicMock(return_value=False)
    w._try_acquire_job_lock = MagicMock(return_value=False)
    fields = {"job_type": "scheduled_job",
              "payload": json.dumps({"name": "x", "claim": "c"}),
              "job_id": "j1", "defer_count": "5"}   # at cap
    w._run_scheduled_job("1-1", fields, fields["payload"])
    w._xadd_trim.assert_called_once()
    assert w._xadd_trim.call_args[0][0] == "dlq"


def test_janitor_prunes_only_dead_empty_consumers():
    w = _worker()
    w.r.xinfo_consumers.return_value = [
        {"name": "t-w", "pending": 0, "idle": 9999999},   # self — keep
        {"name": "ghost", "pending": 0, "idle": 9999999},  # prune
        {"name": "busy", "pending": 3, "idle": 9999999},   # keep
        {"name": "fresh", "pending": 0, "idle": 100}]      # keep
    w._prune_ghost_consumers()
    w.r.xgroup_delconsumer.assert_called_once_with("s", "g", "ghost")


def test_scheduled_retry_reenqueues_below_cap(monkeypatch):
    import app.workers.redis_stream_job_worker as mod
    import asyncio as _aio
    w = _worker()
    w.r.get.return_value = "tok"           # fencing passes
    # make the registry job fail fast
    async def _boom(*a, **k):
        raise RuntimeError("provider down")
    import sys, types
    ba = types.ModuleType("app.api.board_api")
    ba._run_job = _boom
    ba._JOB_TIMEOUT = {"x": 60}
    monkeypatch.setitem(sys.modules, "app.api.board_api", ba)
    monkeypatch.setitem(sys.modules, "app.workers.job_producer",
                        types.SimpleNamespace(
                            release_job_lock=lambda *a: None,
                            _LOCK_PREFIX="ts:joblock:"))
    fields = {"job_type": "scheduled_job", "job_id": "j1",
              "payload": json.dumps(
                  {"name": "x", "claim": "tok", "attempt": 0})}
    w._run_scheduled_job("1-1", fields, fields["payload"])
    calls = w._xadd_trim.call_args_list
    assert len(calls) == 1
    dest, body = calls[0][0][0], calls[0][0][1]
    assert dest == "s"                     # retried on stream, not DLQ
    assert json.loads(body["payload"])["attempt"] == 1


def test_scheduled_retry_dlqs_at_cap(monkeypatch):
    import sys, types
    w = _worker()
    w.r.get.return_value = "tok"
    async def _boom(*a, **k):
        raise RuntimeError("provider down")
    ba = types.ModuleType("app.api.board_api")
    ba._run_job = _boom
    ba._JOB_TIMEOUT = {"x": 60}
    monkeypatch.setitem(sys.modules, "app.api.board_api", ba)
    monkeypatch.setitem(sys.modules, "app.workers.job_producer",
                        types.SimpleNamespace(
                            release_job_lock=lambda *a: None,
                            _LOCK_PREFIX="ts:joblock:"))
    fields = {"job_type": "scheduled_job", "job_id": "j1",
              "payload": json.dumps(
                  {"name": "x", "claim": "tok", "attempt": 1})}
    w._run_scheduled_job("1-1", fields, fields["payload"])
    dest = w._xadd_trim.call_args[0][0]
    assert dest == "dlq"                   # attempt 2 ≥ max(2) → DLQ


def test_clear_queued_marker_clears_own_claim(monkeypatch):
    import sys, types
    cleared = []
    monkeypatch.setitem(sys.modules, "app.workers.job_producer",
                        types.SimpleNamespace(
                            jobstate_get=lambda n: {
                                "status": "queued", "claim": "c1"},
                            clear_jobstate=lambda n: cleared.append(n)))
    w = _worker()
    w._clear_queued_marker("momentum", "c1")
    assert cleared == ["momentum"]


def test_clear_queued_marker_keeps_newer_claim(monkeypatch):
    import sys, types
    cleared = []
    monkeypatch.setitem(sys.modules, "app.workers.job_producer",
                        types.SimpleNamespace(
                            jobstate_get=lambda n: {
                                "status": "queued", "claim": "c2"},
                            clear_jobstate=lambda n: cleared.append(n)))
    w = _worker()
    w._clear_queued_marker("momentum", "c1")   # superseded → not ours
    assert cleared == []


def test_scheduled_tick_dedupes_on_fresh_queued_marker(monkeypatch):
    import asyncio
    from app.api import board_api as ba
    from app.workers import job_producer as jp
    monkeypatch.setattr(jp, "jobstate_get", lambda n: {
        "status": "queued", "claim": "c1", "queued_at": time.time()})
    monkeypatch.setattr(
        jp, "acquire_job_lock",
        lambda *a: (_ for _ in ()).throw(AssertionError("lock touched")))
    res = asyncio.run(ba.dispatch_named_job(
        "momentum", triggered_by="scheduled"))
    assert res == "already_running"


def test_scheduled_tick_proceeds_on_stale_marker(monkeypatch):
    import asyncio
    from app.api import board_api as ba
    from app.workers import job_producer as jp
    enqueued = []
    monkeypatch.setattr(jp, "jobstate_get", lambda n: {
        "status": "queued", "claim": "c1",
        "queued_at": time.time() - 3 * 3600})   # > 2h staleness bound
    monkeypatch.setattr(jp, "acquire_job_lock", lambda n, ttl: "tok")
    monkeypatch.setattr(jp, "stream_consumers", lambda k=None: 1)
    monkeypatch.setattr(jp, "enqueue_scheduled_job",
                        lambda *a, **k: enqueued.append(a) or "id")
    monkeypatch.setattr(jp, "mark_jobstate", lambda *a: None)
    res = asyncio.run(ba.dispatch_named_job(
        "momentum", triggered_by="scheduled"))
    assert res == "queued" and len(enqueued) == 1


def test_manual_dispatch_supersedes_fresh_queued_marker(monkeypatch):
    import asyncio
    from app.api import board_api as ba
    from app.workers import job_producer as jp
    enqueued = []
    monkeypatch.setattr(jp, "jobstate_get", lambda n: {
        "status": "queued", "claim": "c1", "queued_at": time.time()})
    monkeypatch.setattr(jp, "acquire_job_lock", lambda n, ttl: "tok")
    monkeypatch.setattr(jp, "stream_consumers", lambda k=None: 1)
    monkeypatch.setattr(jp, "enqueue_scheduled_job",
                        lambda *a, **k: enqueued.append(a) or "id")
    monkeypatch.setattr(jp, "mark_jobstate", lambda *a: None)
    res = asyncio.run(ba.dispatch_named_job(
        "momentum", triggered_by="manual"))
    assert res == "queued" and len(enqueued) == 1


def test_scheduler_lead_renew_acquire_deny(monkeypatch):
    from app.workers import job_producer as jp
    fake = MagicMock()
    monkeypatch.setattr(jp, "_get_client", lambda: fake)
    fake.get.return_value = None
    fake.set.return_value = True
    assert jp.scheduler_lead("api-1") is True          # free → acquired
    fake.get.return_value = "api-1"
    assert jp.scheduler_lead("api-1") is True          # owner → renew
    fake.get.return_value = "api-2"
    fake.set.return_value = None                        # NX loses
    assert jp.scheduler_lead("api-1") is False         # contender
