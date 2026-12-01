"""Process-local TTL cache — the API runs single-worker uvicorn and
the scheduler ticks in-process (api_server), so a module dict is the
right scope: no Redis hop, no coherence problem.

Single-flight per key: concurrent misses share one compute instead of
stampeding — on a CPU-capped container two simultaneous board() evals
would double the stall for everyone.

Not for user-facing consistency-critical data — the TTL trades a few
seconds of staleness for not re-running a universe-wide eval per page
load."""
from __future__ import annotations

import threading
import time
from typing import Callable, TypeVar

T = TypeVar("T")

_store: dict[str, tuple[float, object]] = {}
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def _lock_for(key: str) -> threading.Lock:
    with _guard:
        return _locks.setdefault(key, threading.Lock())


def cached(key: str, ttl_s: float, fn: Callable[[], T]) -> T:
    """Return the cached value for key when fresh; else run fn under a
    per-key lock (double-checked) so only one caller pays the compute."""
    hit = _store.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]  # type: ignore[return-value]
    with _lock_for(key):
        hit = _store.get(key)
        if hit and hit[0] > time.monotonic():
            return hit[1]  # type: ignore[return-value]
        val = fn()
        _store[key] = (time.monotonic() + ttl_s, val)
        return val


def invalidate(prefix: str) -> None:
    """Drop all keys starting with prefix — call after a job refreshes
    the data a cached payload derives from (e.g. momentum → readiness)."""
    stale = [k for k in _store if k.startswith(prefix)]
    for k in stale:
        _store.pop(k, None)
