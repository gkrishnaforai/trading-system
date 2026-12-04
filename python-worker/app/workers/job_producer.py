"""Best-effort job producer for the shared ``ts:jobs`` Redis stream.

Mirrors the Go ``RedisStreamJobQueue`` contract (same stream key, field names,
and payload shape) so either service can enqueue jobs the stream worker
consumes. Producer calls are intentionally best-effort: a Redis outage must
never fail a user-facing write path such as adding a holding.
"""

import json
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Dict, Optional

import redis

from app.config import settings
from app.observability.logging import get_logger

logger = get_logger("job_producer")

_JOB_TYPE_FAIR_VALUE_WARMUP = "fair_value_warmup"
JOB_TYPE_SCHEDULED = "scheduled_job"

_LOCK_PREFIX = "ts:joblock:"
_STATE_KEY = "ts:jobstate"

# value-checked release — only the lock owner may delete it, so a
# stale worker can't drop a fresh claim on the same job name
_RELEASE_LUA = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then "
    "return redis.call('del', KEYS[1]) else return 0 end"
)

_client: Optional[redis.Redis] = None


def _get_client() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.from_url(settings.redis_url, decode_responses=True)
    return _client


def _xadd(job_type: str, payload: dict,
          stream_key: Optional[str] = None) -> Optional[str]:
    stream_key = stream_key or os.getenv("JOB_STREAM_KEY", "ts:jobs")
    maxlen = int(os.getenv("JOB_STREAM_MAXLEN", "10000"))
    entry_id = _get_client().xadd(
        stream_key,
        {
            "job_id": str(uuid.uuid4()),
            "job_type": job_type,
            "payload": json.dumps(payload),
            "enqueued_at": datetime.now(timezone.utc).isoformat(),
        },
        maxlen=maxlen,
        approximate=True,
    )
    return entry_id


def enqueue_fair_value_warmup(
    symbol: str,
    portfolio_id: Optional[str] = None,
    force: bool = False,
) -> Optional[str]:
    """Enqueue a fair_value_warmup job so the resolver computes/persists the
    symbol's fair value in the background. Best-effort — never raises."""
    try:
        return _xadd(
            _JOB_TYPE_FAIR_VALUE_WARMUP,
            {
                "run_id": str(uuid.uuid4()),
                "portfolio_id": portfolio_id,
                "symbol": symbol.upper(),
                "force": force,
                "attempt": 1,
                "max_attempts": 3,
            },
        )
    except Exception as e:
        logger.warning(f"fair-value warm-up enqueue failed for {symbol}: {e}")
        return None


# ---- scheduled-job dispatch primitives -------------------------------------
# The fire seam in board_api.dispatch_named_job uses these; the stream
# worker releases the lock after execution. One lock per job name is
# the distributed dedupe — in-memory flags don't work across replicas.

def acquire_job_lock(name: str, ttl_s: int) -> Optional[str]:
    """SET NX EX claim on ts:joblock:<name> → token, or None when a
    run is already in flight (scheduled, manual, or another replica)."""
    try:
        token = uuid.uuid4().hex[:12]
        ok = _get_client().set(
            f"{_LOCK_PREFIX}{name}", token, nx=True, ex=max(ttl_s, 60))
        return token if ok else None
    except Exception as e:
        logger.warning(f"job lock acquire failed for {name}: {e}")
        return None  # Redis down → report busy; safer than double-run


def job_locked(name: str) -> bool:
    """Read-only probe — is a run of this job claimed anywhere?"""
    try:
        return bool(_get_client().exists(f"{_LOCK_PREFIX}{name}"))
    except Exception:
        return False


def release_job_lock(name: str, token: str) -> None:
    try:
        _get_client().eval(_RELEASE_LUA, 1, f"{_LOCK_PREFIX}{name}",
                           token)
    except Exception as e:
        logger.warning(f"job lock release failed for {name}: {e}")


def stream_consumers(stream_key: Optional[str] = None) -> int:
    """Live consumers in the job group — >0 means stream workers are
    attached and enqueued jobs will execute there. Cached briefly;
    the scheduler checks once per due job per tick."""
    global _consumers_cache
    key = stream_key or os.getenv("JOB_STREAM_KEY", "ts:jobs")
    now = time.time()
    cached = _consumers_cache
    if cached and cached[2] == key and now - cached[0] < 20:
        return cached[1]
    n = 0
    try:
        for g in _get_client().xinfo_groups(key):
            if g.get("name") == os.getenv(
                    "JOB_STREAM_GROUP", "python-workers"):
                n = int(g.get("consumers") or 0)
                break
    except Exception as e:
        logger.debug(f"stream consumer count failed: {e}")
    _consumers_cache = (now, n, key)
    return n


def enqueue_scheduled_job(name: str, claim: str,
                          params: Optional[dict] = None,
                          stream_key: Optional[str] = None) -> Optional[str]:
    """Enqueue a named JOBS-registry job for stream-worker execution.
    `claim` is the lock token the worker releases when done.
    `params` rides the payload to jobs that accept them (validate-*)
    — None means default scope, identical to before.
    `stream_key` routes to a non-default lane (batch workers read
    their own stream)."""
    try:
        return _xadd(
            JOB_TYPE_SCHEDULED,
            {"name": name, "claim": claim,
             "run_id": str(uuid.uuid4()),
             "params": json.dumps(params) if params else ""},
            stream_key=stream_key,
        )
    except Exception as e:
        logger.warning(f"scheduled-job enqueue failed for {name}: {e}")
        return None


_SCHED_LEADER_KEY = "ts:scheduler:leader"


def scheduler_lead(identity: str, ttl: int = 90) -> bool:
    """Single-dispatcher election — API replicas each hold a
    _scheduler_loop; only the leader fires ticks. Renew-if-owner /
    acquire-if-free; fail-open so a Redis hiccup skips a beat rather
    than deadlocking the schedule."""
    try:
        r = _get_client()
        cur = r.get(_SCHED_LEADER_KEY)
        if cur == identity:
            r.expire(_SCHED_LEADER_KEY, ttl)
            return True
        return bool(r.set(_SCHED_LEADER_KEY, identity, nx=True, ex=ttl))
    except Exception:
        return True


def mark_jobstate(job: str, state: dict) -> None:
    """Cluster-visible running state — _mark dual-writes here so the
    status endpoint reflects stream-executed jobs, not just the local
    process's _jobs. Best-effort: Redis loss must not fail a job."""
    try:
        _get_client().hset(_STATE_KEY, job, json.dumps(
            state, default=str))
    except Exception as e:
        logger.debug(f"jobstate write failed for {job}: {e}")


def clear_jobstate(job: str) -> None:
    try:
        _get_client().hdel(_STATE_KEY, job)
    except Exception as e:
        logger.debug(f"jobstate clear failed for {job}: {e}")


def jobstate_get(job: str) -> dict:
    """Single-entry read of ts:jobstate — per-dispatch dedupe checks
    need one marker, not the whole snapshot."""
    try:
        raw = _get_client().hget(_STATE_KEY, job)
        return json.loads(raw) if raw else {}
    except Exception:
        return {}


def lock_token(name: str) -> Optional[str]:
    """Current holder of ts:joblock:<name>, if any — read-side of
    the heal path (release still goes through the Lua compare-del,
    so a fresh claim can never be evicted by a stale read)."""
    try:
        return _get_client().get(f"{_LOCK_PREFIX}{name}")
    except Exception:
        return None


def stream_pending_summary(stream_key: Optional[str] = None) -> dict:
    """XPENDING summary for the job group on a lane — visibility into
    un-ACKed entries the workers' XAUTOCLAIM net is chewing on.
    Read-only; healing pendings stays the consumers' job."""
    try:
        key = stream_key or os.getenv("JOB_STREAM_KEY", "ts:jobs")
        return _get_client().xpending(
            key,
            os.getenv("JOB_STREAM_GROUP", "python-workers")) or {}
    except Exception as e:
        logger.debug(f"stream pending read failed: {e}")
        return {}


def _oldest_undelivered_age_s(stream: str, group: str) -> Optional[int]:
    """Seconds since the oldest never-delivered entry was enqueued —
    the real wait-time metric. Depth (XLEN) counts volume; THIS is
    the number that says whether a lane is actually behind."""
    try:
        r = _get_client()
        groups = r.xinfo_groups(stream) or []
        g = next((x for x in groups if x.get("name") == group), None)
        if not g:
            return None
        last = str(g.get("last-delivered-id") or "0-0")
        rows = r.xrange(stream, min=f"({last}", count=1)
        if not rows:
            return 0
        ms = int(str(rows[0][0]).split("-")[0])
        return max(0, int(time.time() * 1000 - ms) // 1000)
    except Exception:
        return None


def lanes_summary() -> dict:
    """Per-lane health across the fleet's streams — depth, un-ACKed
    pendings, live consumers and oldest undelivered age. The admin
    surface's answer to 'which lane is behind, and by how long.'"""
    group = os.getenv("JOB_STREAM_GROUP", "python-workers")
    lanes = [
        os.getenv("JOB_HI_STREAM_KEY", "ts:jobs:hi"),
        os.getenv("JOB_STREAM_KEY", "ts:jobs"),
        os.getenv("JOB_BATCH_STREAM_KEY", "ts:jobs:batch"),
        os.getenv("JOB_AGENT_STREAM_KEY", "ts:jobs:agents"),
    ]
    out = {}
    for s in dict.fromkeys(lanes):
        try:
            r = _get_client()
            pend = r.xpending(s, group) or {}
            out[s] = {
                "depth": r.xlen(s),
                "pending": pend.get("pending"),
                "consumers": len(
                    r.xinfo_consumers(s, group) or []),
                "oldest_undelivered_age_s":
                    _oldest_undelivered_age_s(s, group),
            }
        except Exception as e:
            out[s] = {"error": str(e)[:120]}
    return out


_WORKER_CFG_KEY = "ts:worker:config"


def get_worker_config() -> dict:
    """Live lane overrides — {consumer_or_default: [ordered streams]}.
    Workers re-read this each loop, so an admin reshuffle lands
    without a redeploy."""
    try:
        raw = _get_client().hgetall(_WORKER_CFG_KEY) or {}
        out = {}
        for k, v in raw.items():
            try:
                out[k] = json.loads(v)
            except Exception:
                pass
        return out
    except Exception:
        return {}


def set_worker_config(consumer: str,
                      streams: Optional[list]) -> dict:
    """Set or clear a consumer's lane override. streams=None clears.
    Validated: ordered ts:* stream names only, ≤8 lanes — a bad lane
    set would strand jobs where no consumer reads them."""
    if not consumer:
        raise ValueError("consumer required")
    r = _get_client()
    if streams is None:
        r.hdel(_WORKER_CFG_KEY, consumer)
        return {"consumer": consumer, "cleared": True}
    if (not isinstance(streams, list) or not streams
            or len(streams) > 8
            or not all(isinstance(s, str) and s.startswith("ts:")
                       for s in streams)):
        raise ValueError(
            "streams must be 1-8 'ts:*' stream names, in drain order")
    r.hset(_WORKER_CFG_KEY, consumer, json.dumps(streams))
    return {"consumer": consumer, "streams": streams}


def jobstate_snapshot() -> Dict[str, dict]:
    """All live job states keyed by name — merged over _jobs by the
    status endpoint."""
    try:
        raw = _get_client().hgetall(_STATE_KEY) or {}
        out = {}
        for k, v in raw.items():
            try:
                out[k] = json.loads(v)
            except Exception:
                out[k] = {"status": v}
        return out
    except Exception:
        return {}


_consumers_cache: Optional[tuple] = None
