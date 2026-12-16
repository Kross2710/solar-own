"""Regression tests for SOLAR-P2-0002.

The savings engine grouped cons/buy by calendar month, so tier quotas reset on
the 1st regardless of evn.cycle_start_day. For sd != 1 users the reset is
misaligned with the real EVN billing cycle: the audit's B3 repro shows a -5.0%
error (2,985,609 vs 3,142,218 VND) on identical physical days. Grouping must
follow the billing cycle; sd=1 behaviour is unchanged (cycle == calendar month).
"""

from datetime import date, timedelta
from unittest import TestCase

from backend.services.money import (
    compute_money,
    evn_bill_block,
    evn_bill_history,
    monthly_savings,
)
from providers.evn import EvnTariff


def _daterange(a: date, b: date):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)


# B3 audit repro data: Oct 15 .. Dec 14 2026, ramp pattern anchored to the 15th
# (higher load in the first half of each 30-day window).
def _b3_rows():
    rows = []
    for d in _daterange(date(2026, 10, 15), date(2026, 12, 14)):
        pos = (d - date(2026, 10, 15)).days % 30
        cons = 35.0 if pos < 15 else 8.0
        buy = 12.0 if pos < 15 else 2.0
        rows.append({"day": d.isoformat(), "kwh": 20.0, "cons": cons, "buy": buy})
    return rows


B3_APP_CALENDAR_TOTAL = 2_985_609  # calendar-month grouping (sd=1)
B3_TRUE_CYCLE_TOTAL = 3_142_218    # billing-cycle grouping sd=15 (audit reference)


class MonthlySavingsCycleTests(TestCase):
    def setUp(self) -> None:
        self.tariff = EvnTariff()
        self.rows = _b3_rows()

    def test_default_grouping_unchanged(self) -> None:
        months_default, total_default = monthly_savings(self.rows, self.tariff)
        months_sd1, total_sd1 = monthly_savings(self.rows, self.tariff, 1)
        self.assertEqual(total_default, total_sd1)
        self.assertEqual(round(total_default), B3_APP_CALENDAR_TOTAL)
        self.assertEqual(sorted(months_default), ["2026-10", "2026-11", "2026-12"])

    def test_cycle_grouping_matches_billing_reference(self) -> None:
        months, total = monthly_savings(self.rows, self.tariff, 15)
        self.assertEqual(round(total), B3_TRUE_CYCLE_TOTAL)
        self.assertEqual(sorted(months), ["2026-10-15", "2026-11-15"])
        c1, c2 = months["2026-10-15"], months["2026-11-15"]
        self.assertEqual((c1["cons"], c1["buy"]), (680.0, 222.0))
        self.assertEqual((c2["cons"], c2["buy"]), (645.0, 210.0))
        self.assertEqual((c1["start"], c1["end"]), ("2026-10-15", "2026-11-15"))
        self.assertEqual((c2["start"], c2["end"]), ("2026-11-15", "2026-12-15"))

    def test_compute_money_total_follows_cycle_start_day(self) -> None:
        today = date(2026, 12, 15)
        cycle = compute_money(self.rows, self.tariff, 15, today)["total"]
        calendar = compute_money(self.rows, self.tariff, 1, today)["total"]
        # total.saved is no longer invariant to cycle_start_day (SOLAR-P2-0002).
        self.assertEqual(cycle["saved"], B3_TRUE_CYCLE_TOTAL)
        self.assertEqual(calendar["saved"], B3_APP_CALENDAR_TOTAL)
        self.assertEqual(cycle["months"], 2)
        self.assertEqual(calendar["months"], 3)


class PaybackCycleTests(TestCase):
    def setUp(self) -> None:
        self.tariff = EvnTariff()
        self.today = date(2026, 12, 10)  # inside cycle [Nov 15 -> Dec 15)
        # Grid-only before commissioning, solar from 2026-10-15 (a cycle boundary).
        self.rows = [
            {"day": d.isoformat(), "kwh": 20.0, "cons": 30.0, "buy": 30.0}
            for d in _daterange(date(2026, 6, 1), date(2026, 10, 14))
        ] + [
            {"day": d.isoformat(), "kwh": 20.0, "cons": 30.0, "buy": 10.0}
            for d in _daterange(date(2026, 10, 15), self.today)
        ]
        self.invest = 100_000_000

    def test_completed_cycle_drives_pace(self) -> None:
        payback = compute_money(
            self.rows, self.tariff, 15, self.today, invest_total=self.invest
        )["payback"]
        # [Oct 15 -> Nov 15) is the only complete post-commissioning cycle;
        # [Nov 15 -> Dec 15) is still running and must not be averaged in.
        self.assertEqual(payback["commissioned"], "2026-10-15")
        self.assertEqual(payback["data_months"], 2)  # Oct 15 + Nov 15 cycles
        expected = round(
            self.tariff.period_savings(
                930.0, 310.0, date(2026, 10, 15), date(2026, 11, 15)
            )
        )
        self.assertEqual(payback["avg_month"], expected)
        self.assertLess(payback["months_left"], 100)
        self.assertIsNotNone(payback["eta"])


class EvnBillCycleTests(TestCase):
    def setUp(self) -> None:
        self.tariff = EvnTariff()
        # Full coverage of cycle [Oct 15 -> Nov 15), buy every day.
        self.rows = [
            {"day": d.isoformat(), "kwh": 20.0, "cons": 30.0, "buy": 10.0}
            for d in _daterange(date(2026, 10, 15), date(2026, 11, 14))
        ]

    def test_bill_maps_to_billing_cycle_period(self) -> None:
        est = round(
            self.tariff.period_cost(310.0, date(2026, 10, 15), date(2026, 11, 15))
        )
        bills = [
            {
                "cycle": "2026-10",
                "kwh": 310,
                "amount": 900_000,
                "paid_date": "2026-11-05",
            }
        ]
        block = evn_bill_block(bills, self.rows, self.tariff, date(2026, 11, 20), 15)
        self.assertIsNotNone(block)
        self.assertEqual(block["cycle"], "2026-10")
        self.assertEqual(block["est_amount"], est)
        self.assertTrue(block["est_reliable"])
        self.assertEqual(block["diff_pct"], round((900_000 - est) / est * 100, 1))

    def test_open_cycle_bill_excluded(self) -> None:
        # Bill for cycle [Nov 15 -> Dec 15) is not closed yet on Nov 20 (sd=15),
        # even though its calendar month already started.
        bills = [
            {"cycle": "2026-11", "kwh": 300, "amount": 850_000, "paid_date": None}
        ]
        self.assertIsNone(
            evn_bill_block(bills, self.rows, self.tariff, date(2026, 11, 20), 15)
        )

    def test_history_excludes_open_cycle(self) -> None:
        bills = [
            {"cycle": "2026-09", "amount": 800_000},
            {"cycle": "2026-10", "amount": 900_000},
            {"cycle": "2026-11", "amount": 950_000},
        ]
        history = evn_bill_history(bills, date(2026, 11, 20), cycle_start_day=15)
        self.assertEqual([h["cycle"] for h in history], ["2026-09", "2026-10"])