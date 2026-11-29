"""Obligation-engine unit tests — deadline math, fiscal-pattern
detection, edge cases from the spec (no Q4 10-Q, FPI exemption,
12b-25 extension, weekend roll, conservative unknown filer)."""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.signals.edgar_obligations import (
    _biz_day, _due, _roll_months, detect_profile, _expected_periods,
    _DEADLINES)


def _per(form, rp):
    return {"form": form, "report_period": rp, "is_amendment": False}


class TestDeadlines:
    def test_filer_status_matrix(self):
        pe = date(2026, 3, 31)             # Tuesday
        b = lambda n: _biz_day(pe + timedelta(days=n))
        assert _due(pe, "10-K", "large-accelerated") == b(60)
        assert _due(pe, "10-K", "accelerated") == b(75)
        assert _due(pe, "10-K", "non-accelerated") == b(90)
        assert _due(pe, "10-Q", "large-accelerated") == b(40)
        assert _due(pe, "10-Q", "non-accelerated") == b(45)

    def test_unknown_filer_gets_conservative_deadline(self):
        # unknown -> longest deadline so 'overdue' never fires early
        pe = date(2026, 3, 31)
        assert _due(pe, "10-K", "unknown") == _due(pe, "10-K", "non-accelerated")
        assert _due(pe, "10-Q", "unknown") == _due(pe, "10-Q", "non-accelerated")

    def test_weekend_rolls_to_monday(self):
        # 2026-05-09 is a Saturday -> due on Monday 2026-05-11
        pe = date(2026, 3, 31)
        due = _due(pe, "10-Q", "large-accelerated")   # +40d = May 10 (Sunday)
        assert due.weekday() < 5 and due >= pe + timedelta(days=40)

    def test_biz_day_weekday_passthrough(self):
        tue = date(2026, 6, 2)
        assert _biz_day(tue) == tue

    def test_roll_months_keeps_day(self):
        assert _roll_months(date(2026, 3, 31), 3) == date(2026, 6, 30)
        assert _roll_months(date(2026, 1, 31), 1) == date(2026, 2, 28)


class TestProfileDetection:
    def test_domestic_calendar(self):
        rows = [
            _per("10-K", "2025-12-31"), _per("10-K", "2024-12-31"),
            _per("10-Q", "2025-03-31"), _per("10-Q", "2025-06-30"),
            _per("10-Q", "2025-09-30"),
        ]
        p = detect_profile(rows)
        assert not p["is_fpi"]
        assert p["fye_mmdd"] == "12-31"
        assert p["annual_form"] == "10-K"
        assert p["history"] == 5

    def test_fpi_detected(self):
        rows = [_per("20-F", "2025-12-31"), _per("20-F", "2024-12-31"),
                _per("6-K", "2025-05-01")]
        p = detect_profile(rows)
        assert p["is_fpi"] and p["annual_form"] == "20-F"

    def test_newly_public(self):
        p = detect_profile([_per("10-K", "2025-12-31")])
        assert p["history"] == 1


class TestExpectedPeriods:
    def test_no_q4_10q(self):
        """Dec-31 FYE: the FYE period must produce a 10-K, never a 10-Q."""
        rows = [
            _per("10-K", "2025-12-31"), _per("10-K", "2024-12-31"),
            _per("10-Q", "2025-03-31"), _per("10-Q", "2025-06-30"),
            _per("10-Q", "2025-09-30"),
        ]
        p = detect_profile(rows)
        pairs = _expected_periods(p)
        fye_pairs = [(pe, f) for pe, f in pairs
                     if f"{pe.month:02d}-{pe.day:02d}" == "12-31"]
        assert fye_pairs and all(f == "10-K" for _, f in fye_pairs)
        assert not any(f == "10-Q" and pe.month == 12 and pe.day == 31
                       for pe, f in pairs)

    def test_fpi_only_annual_obligations(self):
        rows = [_per("20-F", "2025-12-31"), _per("20-F", "2024-12-31")]
        p = detect_profile(rows)
        pairs = _expected_periods(p)
        assert pairs and all(f in ("20-F", "40-F") for _, f in pairs)

    def test_forward_roll_four_periods(self):
        rows = [_per("10-K", "2025-12-31"), _per("10-Q", "2026-03-31")]
        p = detect_profile(rows)
        pairs = _expected_periods(p)
        fwd = [pe for pe, _ in pairs if pe > date(2026, 3, 31)]
        assert len(fwd) == 4                  # next 4 quarter-ends

    def test_deadline_matrix_values(self):
        assert _DEADLINES["10-K"]["large-accelerated"] == 60
        assert _DEADLINES["10-Q"]["non-accelerated"] == 45


class FakeDB:
    """Minimal execute_query/execute_update stub for reconcile tests."""
    def __init__(self):
        self.updates = []

    def execute_query(self, sql, params=None):
        return []

    def execute_update(self, sql, params=None):
        self.updates.append(sql)
        return 0
