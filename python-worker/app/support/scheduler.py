"""Job scheduler — the dispatcher half of the registry.

Reads `job_definitions` (the catalog — name, purpose, cron, deps,
enabled), fires due jobs through the same _run_job path the buttons
use, and records everything into job_runs.

AutoSys semantics, deliberately minimal:
  - 5-field cron in each job's timezone (default UTC;
    dow 0/7 = Sunday)
  - depends_on        predecessors must have an ERROR-FREE job_runs
                      row within dep_max_age_h, else the job waits
  - box 'all'         fires _run_all (dependency order lives in code)
  - dedup             a job can't fire twice inside the same minute
  - enabled=false     manual-only — scheduling is opt-in per job
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)


def _field_match(field: str, val: int, lo: int, hi: int) -> bool:
    for part in field.split(","):
        if part == "*":
            return True
        if "/" in part:
            rng, step = part.split("/", 1)
            step = int(step)
            a, b = (lo, hi) if rng == "*" else map(int, rng.split("-", 1))
            if a <= val <= b and (val - a) % step == 0:
                return True
        elif "-" in part:
            a, b = map(int, part.split("-", 1))
            if a <= val <= b:
                return True
        else:
            try:
                if int(part) == val:
                    return True
            except ValueError:
                pass
    return False


def cron_match(expr: str, dt: datetime) -> bool:
    """Minimal 5-field cron matcher — enough for the registry's
    schedules without taking a dependency on croniter."""
    try:
        f = expr.split()
        if len(f) != 5:
            return False
        dow = (dt.weekday() + 1) % 7          # cron: 0/7 = Sunday
        vals = [(f[0], dt.minute, 0, 59), (f[1], dt.hour, 0, 23),
                (f[2], dt.day, 1, 31), (f[3], dt.month, 1, 12),
                (f[4], dow, 0, 7)]
        return all(_field_match(*v) for v in vals)
    except Exception:
        return False


def _job_tz(name: str | None = None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except Exception:
        return ZoneInfo("UTC")


def _missed_slot(expr: str, last_run, now: datetime,
                 max_days: int = 8, tz_name: str = "UTC",
                 max_missed: int = 3) -> bool:
    """Catch-up — was the job due between its last run and now?
    Scans backward minute-by-minute (anacron semantics). Never-run
    jobs don't catch up — they'd fire on the next scheduled slot.

    max_missed bounds the stampede: a job that missed 1-3 slots lost
    *work* worth replaying (the nightly run at 22:00 while the box was
    down); a job that missed 200 slots lost *ticks* — replaying one
    stale run buys nothing its next natural slot doesn't, and 40 such
    jobs firing inside minutes is the outage-recovery thundering herd.
    Early-exit at max_missed+1 also caps the scan cost itself."""
    from datetime import timedelta
    if last_run is None:
        return False
    tz = _job_tz(tz_name)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    t = now.replace(second=0, microsecond=0)
    floor = max(last_run.replace(tzinfo=timezone.utc),
                t - timedelta(days=max_days))
    missed = 0
    while t > floor:
        t -= timedelta(minutes=1)
        if cron_match(expr, t.astimezone(tz)):
            missed += 1
            if missed > max_missed:
                return False
    return missed > 0


_MAX_CONCURRENT = 4      # fired jobs are I/O-heavy; cap the box,
                         # overflow queues into next-tick catch-up


async def tick(now: datetime | None = None) -> dict[str, Any]:
    """One dispatcher cycle (~1/min): fire enabled+due jobs whose
    dependencies have clean recent runs. 'Due' = scheduled now OR a
    slot was missed since the last run (catch-up — the system being
    off at 22:00 doesn't lose the night's work).

    At most _MAX_CONCURRENT jobs run at once — priority order
    (lowest first) picks who goes now; the rest are skipped with
    'queued' and the catch-up leg refires them on a later tick."""
    import asyncio
    from app.database import db
    from app.api.board_api import (
        JOBS, _jobs, _run_all, dispatch_named_job)

    now = (now or datetime.now(timezone.utc))
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    # in-flight count is read once — jobs fired this tick haven't
    # marked running yet, so track our own fires alongside
    in_flight = sum(1 for s in _jobs.values() if s.get("running"))
    rows = db.execute_query(
        "SELECT * FROM job_definitions WHERE enabled AND cron IS NOT NULL"
        " ORDER BY priority")          # lower fires first when due
    fired, skipped = [], []
    for r in rows:
        name = r["name"]
        job_tz = _job_tz(r.get("timezone"))
        local_now = now.astimezone(job_tz)
        # same-minute dedup + last run — pulled up front because the
        # catch-up check needs it too
        last = db.execute_query(
            "SELECT max(ran_at) m FROM job_runs WHERE name=:n",
            {"n": name})[0]["m"]
        due_now = cron_match(r["cron"], local_now)
        due_catchup = (not due_now and r["kind"] != "box"
                       and _missed_slot(r["cron"], last, now,
                                        tz_name=(r.get("timezone")
                                                 or "UTC")))
        if not (due_now or due_catchup):
            continue
        if last and last.replace(tzinfo=timezone.utc) >= \
                now.replace(second=0, microsecond=0):
            skipped.append(f"{name} already fired")
            continue
        state = _jobs.get(name) or {}
        if state.get("running"):
            skipped.append(f"{name} running")
            continue
        # distributed dedupe — a stream worker may be executing this
        # name in another process; the lock is the cross-process truth
        try:
            from app.workers import job_producer as jp
            if await asyncio.to_thread(jp.job_locked, name):
                skipped.append(f"{name} running (worker)")
                continue
        except Exception:
            pass
        # cooldown
        if last and (now - last.replace(tzinfo=timezone.utc)
                     ).total_seconds() < (r["cooldown_min"] or 15) * 60:
            skipped.append(f"{name} cooldown")
            continue
        # dependency gate — every predecessor needs clean OUTPUT, not
        # a clean ATTEMPT: gate on the dep's latest clean run (error IS
        # NULL). A chronically-failing dep used to silence the whole
        # chain forever (flywheel timed out nightly for a month →
        # fund-flags/conviction/daily-sheet never fired). Now: never-
        # produced still blocks, but a dep with older clean output
        # fires the dependent marked stale — staleness beats silence;
        # the dependent's own journal timestamps record the data age
        deps = r.get("depends_on") or []
        unmet, stale_deps = [], []
        for d in deps:
            dr = db.execute_query(
                "SELECT ran_at FROM job_runs WHERE name=:n"
                " AND error IS NULL ORDER BY ran_at DESC LIMIT 1",
                {"n": d})
            if not dr:
                unmet.append(d)
            elif (now - dr[0]["ran_at"].replace(tzinfo=timezone.utc)
                  ).total_seconds() > (r["dep_max_age_h"] or 24) * 3600:
                stale_deps.append(d)
        if unmet:
            skipped.append(f"{name} waiting on {unmet}")
            continue
        if in_flight >= _MAX_CONCURRENT:
            skipped.append(f"{name} queued (busy)")
            continue
        # 'box' = sequential chain — intra-run data deps keep it
        # in-process (see dispatch_named_job). Named jobs go through
        # the fire seam: stream when workers are attached, else local.
        asyncio.create_task(
            _run_all() if r["kind"] == "box"
            else dispatch_named_job(name, triggered_by="scheduled"))
        in_flight += 1
        tag = "(catchup)" if due_catchup else ""
        tag += f" [stale-deps:{','.join(stale_deps)}]" if stale_deps else ""
        fired.append(f"{name}{tag}")
    return {"fired": fired, "skipped": skipped,
            "at": now.isoformat(timespec="seconds")}


def sync_registry() -> int:
    """Keep the catalog in sync with the code — every JOBS entry gets
    a row (label/purpose preserved on conflict)."""
    from app.database import db
    from app.api.board_api import JOBS
    n = 0
    for name, (label, fn) in JOBS.items():
        doc = (getattr(fn, "__doc__", "") or "").strip()
        purpose = doc.split("\n")[0].strip() if doc else None
        db.execute_update(
            "INSERT INTO job_definitions (name, label, purpose)"
            " VALUES (:n,:l,:p)"
            " ON CONFLICT (name) DO UPDATE SET label=:l,"
            " purpose=COALESCE(job_definitions.purpose, :p)",
            {"n": name, "l": label, "p": purpose})
        n += 1
    db.execute_update(
        "INSERT INTO job_definitions (name, label, kind)"
        " VALUES ('all','REFRESH EVERYTHING','box')"
        " ON CONFLICT (name) DO UPDATE SET label='REFRESH EVERYTHING',"
        " kind='box'")
    try:
        from app.agents import engine as _agent_engine
        n += _agent_engine.sync_crew_jobs()
    except Exception as exc:
        logger.warning("crew job sync skipped: %s", exc)
    return n


def set_schedule(name: str, cron: str | None, enabled: bool,
                 tz_name: str | None = None) -> dict:
    """UI/ops write path — the only mutation the dispatcher honors."""
    from app.database import db
    if cron is not None and cron.strip():
        fields = cron.strip().split()
        if len(fields) != 5:
            return {"ok": False, "error": "need 5 cron fields"}
    if tz_name is not None:
        try:
            ZoneInfo(tz_name)
        except Exception:
            return {"ok": False, "error": "unknown timezone"}
    db.execute_update(
        "UPDATE job_definitions SET cron=:c, enabled=:e,"
        " timezone=COALESCE(:tz, timezone),"
        " updated_at=now() WHERE name=:n",
        {"c": (cron or "").strip() or None, "e": enabled,
         "tz": tz_name, "n": name})
    return {"ok": True, "name": name, "cron": cron,
            "enabled": enabled, "timezone": tz_name}


def next_fire(expr: str, now: datetime,
              max_days: int = 8, tz_name: str = "UTC") -> Optional[datetime]:
    """First UTC minute after `now` matching `expr` in `tz_name`.
    None if the cron is unparseable or nothing fires within max_days."""
    from datetime import timedelta
    if not expr or not str(expr).strip():
        return None
    tz = _job_tz(tz_name)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    t = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    end = t + timedelta(days=max_days)
    while t < end:
        if cron_match(expr, t.astimezone(tz)):
            return t
        t += timedelta(minutes=1)
    return None


def catalog() -> list[dict[str, Any]]:
    """Registry view for the page — definition + last run + next
    scheduled fire, one row."""
    from app.database import db
    rows = db.execute_query(
        "SELECT d.name, d.label, d.purpose, d.kind, d.cron, d.enabled,"
        " d.timezone, d.depends_on, d.priority, r.ran_at AS last_run,"
        " r.error AS last_error, r.duration_s"
        " FROM job_definitions d"
        " LEFT JOIN LATERAL (SELECT ran_at, error, duration_s"
        "   FROM job_runs j WHERE j.name=d.name"
        "   ORDER BY ran_at DESC LIMIT 1) r ON true"
        " ORDER BY d.name")
    now = datetime.now(timezone.utc)
    for r in rows:
        nxt = next_fire(r.get("cron"), now,
                        tz_name=str(r.get("timezone") or "UTC")) \
            if r.get("enabled") and r.get("cron") else None
        r["next_run"] = nxt.isoformat() if nxt else None
    return rows
