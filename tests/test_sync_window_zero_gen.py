"""Regression tests for SOLAR-P3-0005.

A zero-generation day (host up, consumption recorded, kwh NULL because
fetch_daily_history only returns pv > 0 days) can never be backfilled, yet
sync_window_months kept escalating the re-read window to its cap for the
permanent hole: every 12 h sync re-read ~18 months (~80 day-curve windows x
0.8 s pause) forever (audit R2a-R2c). The window walk now skips provably
unfillable zero-generation days; fillable gaps (absent days, rows missing
cons) still escalate exactly as before.
"""

import math
import unittest
from datetime import date, timedelta

from backend.services.sync import MIN_WINDOW_MONTHS, sync_window_months

TODAY = date(2026, 12, 16)
FULL_MONTHS = 18


def rows(span: int = 600, holes: dict | None = None, absent: set | None = None) -> list[dict]:
    """Complete daily rows for the last `span` days, optionally with holes.

    holes: {age_days: "zero_gen" | "cons_missing"} — present rows with kwh/cons NULL.
    absent: {age_days} — days with no row at all (host was down).
    """
    holes = holes or {}
    absent = absent or set()
    out = []
    for i in range(span, 0, -1):
        iso = (TODAY - timedelta(days=i)).isoformat()
        if i in absent:
            continue
        if i in holes:
            if holes[i] == "zero_gen":
                out.append({"day": iso, "kwh": None, "cons": 6.0})
            else:
                out.append({"day": iso, "kwh": 5.0, "cons": None})
        else:
            out.append({"day": iso, "kwh": 5.0, "cons": 6.0})
    return out


class SyncWindowZeroGenTest(unittest.TestCase):
    def test_zero_gen_hole_does_not_escalate(self):
        m = sync_window_months(rows(holes={180: "zero_gen"}), TODAY, FULL_MONTHS)
        self.assertEqual(m, MIN_WINDOW_MONTHS)

    def test_zero_gen_progression_stays_at_min(self):
        for age in (60, 180, 250, 350, 450, 560):
            m = sync_window_months(rows(holes={age: "zero_gen"}), TODAY, FULL_MONTHS)
            self.assertEqual(m, MIN_WINDOW_MONTHS, f"hole at today-{age} escalated to {m}")

    def test_absent_day_gap_still_escalates(self):
        m = sync_window_months(rows(absent={100}), TODAY, FULL_MONTHS)
        self.assertEqual(m, max(MIN_WINDOW_MONTHS, min(FULL_MONTHS, math.ceil(100 / 31) + 1)))

    def test_missing_cons_row_still_escalates(self):
        m = sync_window_months(rows(holes={90: "cons_missing"}), TODAY, FULL_MONTHS)
        self.assertEqual(m, max(MIN_WINDOW_MONTHS, min(FULL_MONTHS, math.ceil(90 / 31) + 1)))

    def test_mixed_zero_gen_and_fillable_gap_sizes_by_fillable(self):
        m = sync_window_months(rows(holes={300: "zero_gen"}, absent={100}), TODAY, FULL_MONTHS)
        self.assertEqual(m, max(MIN_WINDOW_MONTHS, min(FULL_MONTHS, math.ceil(100 / 31) + 1)))

    def test_no_holes_returns_min(self):
        self.assertEqual(sync_window_months(rows(), TODAY, FULL_MONTHS), MIN_WINDOW_MONTHS)

    def test_empty_store_returns_full_months(self):
        self.assertEqual(sync_window_months([], TODAY, FULL_MONTHS), FULL_MONTHS)

    def test_fillable_gap_respects_cap(self):
        m = sync_window_months(rows(absent={560}), TODAY, FULL_MONTHS)
        self.assertEqual(m, FULL_MONTHS)


if __name__ == "__main__":
    unittest.main()
