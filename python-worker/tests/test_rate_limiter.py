"""RateLimiter concurrency — the in-lock spin that burned a core."""
import threading
import time

from app.utils.rate_limiter import RateLimiter
import app.utils.rate_limiter as rl_mod


def test_acquire_sleeps_at_slot_boundary(monkeypatch):
    """With the token window nearly expired, a waiter must wait
    OUTSIDE the lock via time.sleep — the old code `continue`d inside
    the lock when wait_time <= 0.01, i.e. a grab/recompute/release
    spin thousands of times/sec per waiting thread (the prod
    ~100%-CPU convoy under 7 concurrent flywheel jobs)."""
    rl = RateLimiter(max_calls=1, time_window=0.005)
    assert rl.acquire()                       # consume the slot
    slept = []
    monkeypatch.setattr(rl_mod.time, "sleep", slept.append)
    assert rl.acquire(timeout=2)              # waits ~5ms for the slot
    assert slept, "waiter spun in-lock instead of sleeping"
    assert slept[0] <= 0.01


def test_acquire_returns_false_on_timeout():
    rl = RateLimiter(max_calls=1, time_window=60)
    assert rl.acquire()
    assert rl.acquire(timeout=0.01) is False


def test_concurrent_waiters_all_proceed():
    """10 threads over a 4/s window — every acquire completes, no
    starvation, total elapsed bounded by the token drain rate."""
    rl = RateLimiter(max_calls=4, time_window=0.1)
    done = []
    t0 = time.monotonic()

    def worker():
        for _ in range(3):
            assert rl.acquire(timeout=5)
        done.append(1)

    ts = [threading.Thread(target=worker) for _ in range(10)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=15)
    assert len(done) == 10
    # 30 acquires at 4/0.1s → ≥ ~0.6s of real draining, not an
    # instant lock-convoy burst
    assert time.monotonic() - t0 >= 0.5
