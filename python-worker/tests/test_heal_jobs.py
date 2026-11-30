"""system/heal-jobs — the un-wedge lever. A 'running' mark older
than timeout+slack means the executor died mid-run: the mark is
stale, the kick gate reports already_running forever, and the fix
is release-the-lock + clear-the-mark. Wrongness here is dangerous
in both directions: healing a LIVE run double-executes; failing to
heal a dead one leaves jobs stuck. Pin the boundary."""
import asyncio
from datetime import datetime, timedelta, timezone
import app.api.board_api as ba
from app.workers import job_producer as jp


def _rig(monkeypatch, *, snap=None, jobs=None, token="tok1"):
    calls = {"released": [], "marked": [], "dispatched": [],
             "token_gets": []}
    monkeypatch.setattr(jp, "jobstate_snapshot",
                        lambda: snap or {})
    monkeypatch.setattr(
        jp, "lock_token",
        lambda n: calls["token_gets"].append(n) or token)
    monkeypatch.setattr(
        jp, "release_job_lock",
        lambda n, t: calls["released"].append((n, t)))
    monkeypatch.setattr(jp, "stream_pending_summary",
                        lambda: {"pending": 4, "consumers": {}})
    monkeypatch.setattr(
        ba, "_mark",
        lambda n, **kw: calls["marked"].append((n, kw)))
    monkeypatch.setattr(ba, "_jobs", jobs or {})

    async def fake_dispatch(name, params=None, triggered_by=""):
        calls["dispatched"].append((name, triggered_by))
        return "started"
    monkeypatch.setattr(ba, "dispatch_named_job", fake_dispatch)
    return calls


def _old(hours=2):
    return (datetime.now(timezone.utc)
            - timedelta(hours=hours)).isoformat()


def _fresh(seconds=10):
    return (datetime.now(timezone.utc)
            - timedelta(seconds=seconds)).isoformat()


def test_stale_running_mark_is_healed(monkeypatch):
    job = next(iter(ba.JOBS))
    calls = _rig(monkeypatch,
                 snap={job: {"running": True,
                             "started_at": _old(3),
                             "claim": "c-tok"}},
                 jobs={job: {"running": True, "started_at": _old(3)}})
    res = asyncio.run(ba.system_heal_jobs(None))
    assert job in res["healed"]
    # claim token from jobstate released via compare-del — no GET
    assert calls["released"] == [(job, "c-tok")]
    assert not calls["token_gets"]
    assert calls["marked"][0][0] == job
    assert "healed" in calls["marked"][0][1]["error"]


def test_live_run_within_timeout_untouched(monkeypatch):
    job = next(iter(ba.JOBS))
    calls = _rig(monkeypatch,
                 snap={job: {"running": True,
                             "started_at": _fresh()}})
    res = asyncio.run(ba.system_heal_jobs(None))
    assert res["healed"] == []
    assert job in res["still_running"]
    assert calls["released"] == []


def test_running_mark_without_timestamp_heals(monkeypatch):
    """No timestamp = the mark can't be proven fresh — conservative
    heal (a live run always has started_at)."""
    job = next(iter(ba.JOBS))
    calls = _rig(monkeypatch,
                 snap={job: {"running": True}})
    res = asyncio.run(ba.system_heal_jobs(None))
    assert job in res["healed"]
    # claim absent → falls back to reading the lock value
    assert calls["token_gets"] == [job]
    assert calls["released"] == [(job, "tok1")]


def test_job_param_narrows_scope(monkeypatch):
    jobs = list(ba.JOBS)[:2]
    calls = _rig(monkeypatch,
                 snap={jobs[0]: {"running": True, "started_at": _old(3)},
                       jobs[1]: {"running": True, "started_at": _old(3)}})
    res = asyncio.run(ba.system_heal_jobs({"job": jobs[0]}))
    assert res["healed"] == [jobs[0]]


def test_requeue_fires_through_normal_seam(monkeypatch):
    job = next(iter(ba.JOBS))
    calls = _rig(monkeypatch,
                 snap={job: {"running": True, "started_at": _old(3)}})
    res = asyncio.run(ba.system_heal_jobs({"requeue": True}))
    assert calls["dispatched"] == [(job, "heal")]
    assert res["requeued"] == [job]


def test_nothing_wedged_is_noop(monkeypatch):
    calls = _rig(monkeypatch, snap={}, jobs={})
    res = asyncio.run(ba.system_heal_jobs(None))
    assert res["healed"] == [] and res["stream_pending"] == 4
    assert calls["released"] == [] and calls["marked"] == []
