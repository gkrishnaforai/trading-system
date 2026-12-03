"""market_clock — the ET session seam. Pure clock math: phase
boundaries, trading-date roll-forward, journal-target resolution for
off-window kicks."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from app import market_clock as mc

_ET = ZoneInfo("America/New_York")

# 2025-11-17 is a Monday; 11-14 Friday; 11-15/16 the weekend
def _at(h, d=date(2025, 11, 17)):
    return datetime(d.year, d.month, d.day, h, tzinfo=_ET)


def test_phase_boundaries():
    cases = [(3, "closed"), (4, "premarket"), (9, "premarket"),
             (10, "regular"), (15, "regular"), (17, "afterhours"),
             (19, "afterhours"), (21, "closed")]
    for h, exp in cases:
        assert mc.session_phase(_at(h)) == exp, h


def test_weekend_is_closed_and_rolls_to_monday():
    sat = _at(12, date(2025, 11, 15))
    assert mc.session_phase(sat) == "closed"
    assert mc.session_date_for(sat) == date(2025, 11, 17)


def test_session_date_belongs_to_the_running_session():
    assert mc.session_date_for(_at(17)) == date(2025, 11, 17)
    # overnight before 4am anticipates TODAY's session
    assert mc.session_date_for(_at(2)) == date(2025, 11, 17)


def test_journal_target_off_window_lands_on_last_occurrence():
    # a 'post' kick in the morning belongs to Friday's session
    assert mc.journal_target(_at(9), "post") == \
        (date(2025, 11, 14), "final")
    # a 'pre' kick after the open still lands today's 'final'
    assert mc.journal_target(_at(14), "pre") == \
        (date(2025, 11, 17), "final")
    # in-window slots are hourly
    assert mc.journal_target(_at(7), "pre")[1] == "h07"
    assert mc.journal_target(_at(18), "post")[1] == "h18"
    # post-close fire lands 'final' even though phase is 'closed'
    assert mc.journal_target(_at(20), "post") == \
        (date(2025, 11, 17), "final")


def test_journal_target_overnight_anticipates_next_session():
    # Tue 21:00 → the overnight session anticipating Wednesday
    assert mc.journal_target(_at(21), "overnight") == \
        (date(2025, 11, 18), "h21")
    # Wed 02:00 → same overnight session, still Wednesday
    assert mc.journal_target(_at(2, date(2025, 11, 19)),
                             "overnight") == \
        (date(2025, 11, 19), "h02")
    # Fri 22:00 → Monday's anticipated session
    assert mc.journal_target(_at(22, date(2025, 11, 14)),
                             "overnight") == \
        (date(2025, 11, 17), "h22")
    # Sun 21:00 (Globex reopen) → Monday
    assert mc.journal_target(_at(21, date(2025, 11, 16)),
                             "overnight") == \
        (date(2025, 11, 17), "h21")
    # off-window kick lands 'final' on the overnight that just ran
    assert mc.journal_target(_at(10), "overnight") == \
        (date(2025, 11, 17), "final")
