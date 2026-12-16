"""Regression tests for SOLAR-P3-0003.

A custom EVN schedule whose first entry is newer than the historical data
(audit B4: schedule from 2026-11-01, daily rows back to June) made
EvnTariff.at()/period_cost() raise ValueError("No tariff configured for this
date"), which escaped compute_money/evn_bill_block and turned /api/money into
an opaque HTTP 500 with the Money tab dead. Uncovered dates now price at the
earliest configured entry, and /api/money guards any residual failure with a
diagnostic code (the /api/day pattern). The default schedule (entry from
0001-01-01) always covers its dates, so default-config behaviour is unchanged.
"""

from datetime import date, timedelta
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.runtime import AppRuntime
from backend.services.money import compute_money, evn_bill_block, monthly_savings
from providers.base import Metrics, Provider
from providers.evn import EvnTariff

TODAY = date(2026, 12, 8)
# Audit B4 schedule: single entry effective 2026-11-01, nothing before it.
GAP_CONFIG = {"schedules": [
    {"effective_from": "2026-11-01",
     "tiers": [[100, 1901.0], [200, 2289.0], [400, 2894.0], [700, 3456.0], [None, 3844.0]]}
]}


def _daterange(a: date, b: date):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)


def _rows(a: date, b: date) -> list[dict]:
    return [{"day": d.isoformat(), "kwh": 20.0, "cons": 30.0, "buy": 10.0}
            for d in _daterange(a, b)]


class TariffGapTests(TestCase):
    def setUp(self) -> None:
        self.tariff = EvnTariff.from_config(GAP_CONFIG)

    def test_compute_money_does_not_raise(self) -> None:
        money = compute_money(_rows(date(2026, 6, 1), TODAY), self.tariff, 1, TODAY)
        # Jun..Dec = 7 monthly buckets, all priced (uncovered ones fall back).
        self.assertEqual(money["total"]["months"], 7)
        self.assertGreater(money["total"]["saved"], 0)

    def test_uncovered_month_prices_at_earliest_entry(self) -> None:
        months, _ = monthly_savings(_rows(date(2026, 6, 1), TODAY), self.tariff, 1)
        # June 2026 is uncovered -> the whole month prices at the 2026-11-01 entry.
        earliest = self.tariff.at("2026-11-01")
        expected = earliest.period_savings(900.0, 300.0, date(2026, 6, 1), date(2026, 7, 1))
        self.assertEqual(months["2026-06"]["saved"], expected)

    def test_covered_month_unchanged(self) -> None:
        months, _ = monthly_savings(_rows(date(2026, 6, 1), TODAY), self.tariff, 1)
        # December 1..8 is covered -> identical to direct period pricing.
        expected = self.tariff.period_savings(240.0, 80.0, date(2026, 12, 1), date(2027, 1, 1))
        self.assertEqual(months["2026-12"]["saved"], expected)

    def test_evn_bill_block_does_not_raise(self) -> None:
        bills = [{"cycle": "2026-09", "kwh": 300, "amount": 900_000, "paid_date": "2026-10-05"}]
        block = evn_bill_block(bills, _rows(date(2026, 9, 1), date(2026, 9, 30)), self.tariff, TODAY)
        self.assertIsNotNone(block)
        self.assertIsNotNone(block["est_amount"])

    def test_default_tariff_still_needs_no_fallback(self) -> None:
        rows = _rows(date(2020, 1, 1), date(2020, 2, 1))
        months, _ = monthly_savings(rows, EvnTariff(), 1)
        default = EvnTariff()
        self.assertEqual(months["2020-01"]["saved"],
                         default.period_savings(930.0, 310.0, date(2020, 1, 1), date(2020, 2, 1)))
        money = compute_money(rows, default, 1, date(2020, 2, 1))
        self.assertEqual(money["total"]["months"], 2)


class _FakeProvider(Provider):
    name = "mock"

    async def get_metrics(self) -> Metrics:
        return Metrics(source="mock", status="online", pv_power_w=0, load_power_w=0, battery_soc=50)


class _FakeStore:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows

    def record(self, metrics: dict) -> None:
        return None

    def daily_full(self, days: int, include_unused_solar: bool = False) -> list[dict]:
        return self.rows[-days:]

    def daily_count(self) -> int:
        return len(self.rows)

    def evn_bills_all(self) -> list[dict]:
        return []


class TariffGapRouteTests(TestCase):
    def _client(self, tariff: EvnTariff) -> TestClient:
        runtime = AppRuntime(
            root=Path("."),
            config={"source": "mock", "currency": "VND"},
            live_provider=_FakeProvider(),
            history_provider=_FakeProvider(),
            poll_interval=5,
            store=_FakeStore([{"day": "2026-09-01", "kwh": 20.0, "cons": 16.0, "buy": 1.0}]),  # type: ignore[arg-type]
            tariff=tariff,
        )
        return TestClient(create_app(runtime))

    def test_money_route_serves_gap_config(self) -> None:
        with self._client(EvnTariff.from_config(GAP_CONFIG)) as client:
            resp = client.get("/api/money")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("cycle", resp.json())

    def test_money_route_guards_unexpected_failure(self) -> None:
        with self._client(EvnTariff()) as client:
            with patch("backend.api.history.build_money", side_effect=RuntimeError("boom")):
                resp = client.get("/api/money")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"error": "build_failed"})