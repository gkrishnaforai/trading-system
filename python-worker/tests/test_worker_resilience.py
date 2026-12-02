"""Worker resilience — watchdog deadline, poison bound, heartbeat."""
import time
from unittest.mock import MagicMock

from app.workers.redis_stream_job_worker import RedisStreamWorker


def _worker():
    w = RedisStreamWorker.__new__(RedisStreamWorker)
    w.consumer = "t-w"
    w.job_deadline_seconds = 10
    w.watchdog_grace_seconds = 5
    w.max_deliveries = 3
    w._job_deadline_at = None
    w._progress_at = time.monotonic()
    w._metric_dlq = 0
    w.dlq_stream_key = "dlq"
    w.dlq_maxlen = 100
    w.stream_key = "s"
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
