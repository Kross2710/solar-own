"""Regression tests for SOLAR-P3-0004.

compute_money reported prev_cycle.days = the CURRENT cycle's days_elapsed even
when the previous window was clamped shorter (prev_cut = prev_end - 1) on a
month-length transition — e.g. sd=31, today=2026-05-30: previous window
Mar 31..Apr 29 is 30 days but days_elapsed=31 was reported, so the UI label
"over the same N days" and the day-N-vs-day-N deltas overstated the window.
The trigger is any transition where the previous cycle is shorter than the
current elapsed days (not only sd>=29: sd=1 hits it on Mar 29 after February).
days must report the real comparison-window length; unclamped cases keep
days == days_elapsed exactly.
"""

from datetime import date, timedelta
from unittest import TestCase

from backend.services.money import compute_money
from providers.evn import EvnTariff


def _daterange(a: date, b: date):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)


class PrevCycleDaysTests(TestCase):
    def setUp(self) -> None:
        self.tariff = EvnTariff()

    def test_clamped_prev_window_sd31(self) -> None:
        # Audit B5 case: sd=31, today=2026-05-30. Current cycle Apr 30..May 31
        # (April clamps to 30), elapsed 31; previous cycle Mar 31..Apr 30 is
        # only 30 days, so the cut clamps to Apr 29.
        rows = [
            {"day": d.isoformat(), "kwh": 20.0, "cons": 30.0, "buy": 10.0}
            for d in _daterange(date(2026, 3, 1), date(2026, 5, 30))
        ]
        money = compute_money(rows, self.tariff, 31, date(2026, 5, 30))
        prev = money["prev_cycle"]
        self.assertEqual(prev["start"], "2026-03-31")
        # Real window Mar 31..Apr 29 = 30 days, not the current elapsed 31.
        self.assertEqual(prev["days"], 30)
        self.assertEqual(prev["buy_kwh"], 300.0)  # 30 days x 10 kWh

    def test_clamped_prev_window_sd1_february(self) -> None:
        # sd=1 also triggers it: today=2026-03-29, elapsed 29, but the
        # previous cycle Feb 1..Mar 1 is 28 days (2026 is not a leap year).
        rows = [
            {"day": d.isoformat(), "kwh": 20.0, "cons": 30.0, "buy": 10.0}
            for d in _daterange(date(2026, 1, 1), date(2026, 3, 29))
        ]
        money = compute_money(rows, self.tariff, 1, date(2026, 3, 29))
        prev = money["prev_cycle"]
        self.assertEqual(prev["start"], "2026-02-01")
        self.assertEqual(money["cycle"]["days_elapsed"], 29)
        # Real window Feb 1..Feb 28 = 28 days.
        self.assertEqual(prev["days"], 28)
        self.assertEqual(prev["buy_kwh"], 280.0)

    def test_unclamped_window_still_reports_elapsed(self) -> None:
        # Normal case: previous cycle longer than the elapsed window — days
        # must stay exactly days_elapsed (byte-identical to old behaviour).
        rows = [
            {"day": d.isoformat(), "kwh": 20.0, "cons": 30.0, "buy": 10.0}
            for d in _daterange(date(2026, 8, 1), date(2026, 9, 2))
        ]
        money = compute_money(rows, self.tariff, 1, date(2026, 9, 2))
        prev = money["prev_cycle"]
        self.assertEqual(prev["start"], "2026-08-01")
        self.assertEqual(prev["days"], money["cycle"]["days_elapsed"])
        self.assertEqual(prev["days"], 2)
        self.assertEqual(prev["buy_kwh"], 20.0)