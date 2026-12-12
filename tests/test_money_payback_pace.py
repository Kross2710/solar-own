"""Regression tests for SOLAR-P1-0001.

Payback pace was diluted by pre-commissioning grid months (cons == buy, ~0 saved)
and the partial commissioning month, stretching months_left/ETA up to ~3x.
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


class PaybackPaceTests(TestCase):
    def setUp(self) -> None:
        self.tariff = EvnTariff()
        self.today = date(2026, 12, 8)
        self.invest = 100_000_000
        # Solar commissioned 2026-10-15; before that pure grid (cons == buy).
        self.rows = [
            {"day": d.isoformat(), "kwh": 20.0, "cons": 30.0, "buy": 30.0}
            for d in _daterange(date(2026, 6, 1), date(2026, 10, 14))
        ] + [
            {"day": d.isoformat(), "kwh": 20.0, "cons": 30.0, "buy": 10.0}
            for d in _daterange(date(2026, 10, 15), self.today)
        ]

    def test_avg_month_uses_post_commissioning_months_only(self):
        payback = compute_money(
            self.rows, self.tariff, 1, self.today, invest_total=self.invest
        )["payback"]
        # Oct (commissioning month, fully covered) + Nov are the pace months;
        # Jun-Sep are pre-commissioning grid data (~0 saved), Dec is partial.
        oct_saved = self.tariff.period_savings(
            930.0, 590.0, date(2026, 10, 1), date(2026, 11, 1)
        )
        nov_saved = self.tariff.period_savings(
            900.0, 300.0, date(2026, 11, 1), date(2026, 12, 1)
        )
        expected = round((oct_saved + nov_saved) / 2)
        self.assertEqual(payback["avg_month"], expected)
        # Pre-commissioning months are grid data, not solar data.
        self.assertEqual(payback["data_months"], 3)  # Oct, Nov, Dec
        self.assertTrue(payback["low_confidence"])
        self.assertEqual(payback["commissioned"], "2026-10-15")
        # The diluted headline was 163.1 months / ETA 2040; the reference pace
        # (~1.77tr VND/month) gives ~54 months.
        self.assertLess(payback["months_left"], 60)
        self.assertIsNotNone(payback["eta"])
        self.assertLessEqual(int(payback["eta"][:4]), 2032)

    def test_pre_commissioning_rows_no_longer_distort_estimate(self):
        with_pre = compute_money(
            self.rows, self.tariff, 1, self.today, invest_total=self.invest
        )["payback"]
        rows_without = [r for r in self.rows if str(r["day"]) >= "2026-10-15"]
        without = compute_money(
            rows_without, self.tariff, 1, self.today, invest_total=self.invest
        )["payback"]
        # Same store without the pre-commissioning rows must give a pace within
        # a few percent (tier nonlinearity on the commissioning month differs).
        self.assertLess(
            abs(with_pre["avg_month"] - without["avg_month"]),
            with_pre["avg_month"] * 0.05,
        )
        self.assertLess(with_pre["months_left"], 60)
        self.assertLess(without["months_left"], 60)

    def test_scenarios_exclude_pre_commissioning_months(self):
        payback = compute_money(
            self.rows, self.tariff, 1, self.today, invest_total=self.invest
        )["payback"]
        completed = next(
            s
            for s in payback["scenarios"]
            if s["method"] == "completed_months_at_current_tariff"
        )
        # Oct + Nov repriced at today's tariff; the four zero-saving
        # pre-commissioning months must not drag the scenario rate toward zero
        # (the diluted scenario was 604,670 VND/month).
        active = self.tariff.at(self.today)
        expected = round(
            (active.savings(930.0, 590.0) + active.savings(900.0, 300.0)) / 2
        )
        self.assertEqual(completed["monthly_savings"], expected)
        self.assertGreater(completed["monthly_savings"], 1_500_000)

    def test_no_post_commissioning_month_falls_back_to_cycle_projection(self):
        # Commissioned 2026-12-01: no complete post-commissioning month yet.
        rows = [
            {"day": d.isoformat(), "kwh": 20.0, "cons": 30.0, "buy": 10.0}
            for d in _daterange(date(2026, 12, 1), self.today)
        ]
        payback = compute_money(
            rows, self.tariff, 1, self.today, invest_total=self.invest
        )["payback"]
        self.assertEqual(payback["data_months"], 1)
        self.assertTrue(payback["low_confidence"])
        # Cycle projection keeps a positive pace instead of a diluted zero.
        self.assertGreater(payback["avg_month"], 0)
        self.assertIsNotNone(payback["eta"])

    def test_no_selfuse_ever_yields_no_projection(self):
        # Pure-grid data: no evidence of solar savings -> no ETA, not a huge one.
        rows = [
            {"day": d.isoformat(), "kwh": 0.0, "cons": 30.0, "buy": 30.0}
            for d in _daterange(date(2026, 6, 1), self.today)
        ]
        payback = compute_money(
            rows, self.tariff, 1, self.today, invest_total=self.invest
        )["payback"]
        self.assertEqual(payback["data_months"], 0)
        self.assertIsNone(payback["months_left"])
        self.assertIsNone(payback["eta"])