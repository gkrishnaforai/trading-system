"""Calendar page cache — what the /calendar route needs, warmed once
a morning.

The page blocks on three reads:

  macro-events        deterministic resolver over the next 45d
  earnings-calendar   repository rows for the page's date window
  earnings-watch      reporters + captures (updates intraday — the
                      watchers run 7-8am + 3-6pm ET — so this key is
                      intentionally NOT the 24h warm; it rides a
                      30-minute read-through TTL instead)
  guidance            latest outlook/quality per symbol (admin only)

Cadence vs TTL: the warm fires daily at 02:00 ET (cron seeded in
migration 288 — lands after the overnight UTC batch ends ~00:45 ET
and before pre-market traffic). TTL is 25h, not 24h: a job running
late never leaves users on a cold path — the previous day's payload
still serves until the new warm lands. First-hit-miss fills the key
at the same TTL anyway (read-through), so a failed warm degrades to
per-user latency, not staleness.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.utils import rcache

WARM_TTL_S = 25 * 3600        # cadence + 1h buffer, not bare 24h
EWATCH_TTL_S = 30 * 60        # captures update intraday — match the
                              # watcher's own 30-min cadence


def page_window(today: date | None = None) -> tuple[str, str]:
    """The (start, end) the calendar page requests when no day is
    picked: today-7d .. today+14d."""
    t = today or date.today()
    return (t - timedelta(days=7)).isoformat(), \
           (t + timedelta(days=14)).isoformat()


def warm() -> dict[str, Any]:
    """Fill every hot key the /calendar route reads. Runs in the
    job lane; best-effort per key so one bad source doesn't sink
    the rest."""
    from app.market_events.calendar import upcoming_macro_events

    out: dict[str, Any] = {}

    # macro events — the 45d default the endpoint serves
    try:
        ev = {"events": upcoming_macro_events(45)}
        out["macro"] = rcache.set_json(
            rcache.cal_key("macro", 45), ev, WARM_TTL_S)
    except Exception as e:
        out["macro_error"] = str(e)

    # earnings calendar — the page's default date window. Same path
    # as the endpoint: repository staticmethod, not the service (its
    # constructor chain pulls in yfinance).
    try:
        from app.repositories.earnings_calendar_repository import (
            EarningsCalendarRepository)
        start, end = page_window()
        rows = EarningsCalendarRepository.fetch_earnings_by_date_range(
            date.fromisoformat(start), date.fromisoformat(end))
        payload = {"success": True, "start_date": start,
                   "end_date": end, "count": len(rows), "data": rows}
        out["ecal"] = rcache.set_json(
            rcache.cal_key("ecal", start, end), payload, WARM_TTL_S)
        out["ecal_count"] = len(rows)
    except Exception as e:
        out["ecal_error"] = str(e)

    # guidance badges — one DISTINCT ON over symbol_guidance
    try:
        from app.database import db
        rows = db.execute_query(
            "SELECT DISTINCT ON (symbol) symbol, outlook, quality"
            " FROM symbol_guidance ORDER BY symbol, as_of DESC")
        out["guidance"] = rcache.set_json(
            rcache.cal_key("guidance"), {"items": rows}, WARM_TTL_S)
    except Exception as e:
        out["guidance_error"] = str(e)

    return out
