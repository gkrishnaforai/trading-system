"""Market-clock seam — the one place that answers "what session is it".

Every extended-hours consumer (session-tape slots, job gating, the
page's market-time label, digest scheduling) derives from this instead
of re-implementing ET clock math. US equities extended sessions:

    premarket   04:00–09:30 ET   gaps vs prior RTH close
    regular     09:30–16:00 ET   RTH tape evals
    afterhours  16:00–20:00 ET   drift vs today's RTH close
    closed      20:00–04:00 ET   (also weekends/holidays)

session_date is the trading day a timestamp belongs to: afterhours of
day D belongs to D; overnight/pre-4am and weekends roll forward to the
next trading day (the session the tape is *anticipating*).
"""
from __future__ import annotations

from datetime import date, datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

_ET = ZoneInfo("America/New_York")

PRE_OPEN = dtime(4, 0)
RTH_OPEN = dtime(9, 30)
RTH_CLOSE = dtime(16, 0)
AH_CLOSE = dtime(20, 0)


def _is_trading_day(d: date) -> bool:
    # weekday check only — exchange holidays land in the holiday
    # calendar elsewhere; a holiday still reads 'regular' hours but
    # produces no bars, which downstream treats as no-data
    return d.weekday() < 5


def session_phase(now_et: datetime) -> str:
    """premarket | regular | afterhours | closed."""
    if not _is_trading_day(now_et.date()):
        return "closed"
    t = now_et.time()
    if PRE_OPEN <= t < RTH_OPEN:
        return "premarket"
    if RTH_OPEN <= t < RTH_CLOSE:
        return "regular"
    if RTH_CLOSE <= t < AH_CLOSE:
        return "afterhours"
    return "closed"


def session_date_for(now_et: datetime) -> date:
    """Trading date this moment belongs to.

    Any weekday moment → that day: at 2am the anticipated session is
    today's (premarket opens in two hours), at 9pm it's the session
    that just ran. Non-trading days roll forward — a Saturday-night
    read is about Monday's session.
    """
    d = now_et.date()
    while not _is_trading_day(d):
        d += timedelta(days=1)
    return d


def now() -> dict:
    """The derived market-time inputs, in one shot."""
    n = datetime.now(_ET)
    return {"market_time": n.isoformat(timespec="seconds"),
            "session": session_phase(n),
            "session_date": session_date_for(n).isoformat()}


def _prev_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    while not _is_trading_day(d):
        d -= timedelta(days=1)
    return d


def journal_target(now_et: datetime,
                   session: str) -> tuple[date, str]:
    """(trading_date, slot) a session snapshot belongs to — resolved
    against the session's most recent OCCURRENCE, so an off-window
    manual kick lands on the session that actually ran:

    'pre'   now < 04:00 → yesterday's 'final'
            04:00–09:00 → today's h04..h08
            ≥ 09:00    → today's 'final'
    'post'  now < 16:00 → yesterday's 'final'
            16:00–20:00 → today's h16..h19
            ≥ 20:00    → today's 'final'
    'overnight' Globex runs 20:00–04:00 ET (Sun 18:00 → Fri 17:00 with
            daily halts) — slots h20..h03, and the session belongs to
            the trading day it ANTICIPATES: Tue 21:00 and Wed 02:00
            both journal under Wednesday. Now+4h lands inside the
            anticipated session's date, which session_date_for then
            rolls over weekends/holidays. Off-window kicks land
            'final' on the overnight that just ran.
    """
    h = now_et.hour
    d = session_date_for(now_et)
    if session == "pre":
        if h < 4:
            return _prev_trading_day(now_et.date()), "final"
        return d, ("final" if h >= 9 else f"h{h:02d}")
    if session == "overnight":
        if h >= 20 or h < 4:
            return session_date_for(now_et + timedelta(hours=4)), \
                f"h{h:02d}"
        return d, "final"
    # post
    if h < 16:
        return _prev_trading_day(now_et.date()), "final"
    return d, ("final" if h >= 20 else f"h{h:02d}")
