"""Regression tests for SOLAR-P2-0001.

build_money hardcoded a 400-day daily_full window for every savings/payback
computation, but the payload labels total.saved as "Total savings / Across N
recorded months" and payback.recovered/pct as cumulative. Stores older than
~400 days were undercounted (audit reference: 29,584,861 reported vs
55,286,334 all-time on a 745-day store = 46.5% undercount) and the displayed
total plateaued as the window slid (+7,236 VND for 39 extra days of data).

The store shape and numbers mirror the audit's B2 repro
(domain_b_repros_fixed.py / .out): 745 daily rows, kwh=20, cons=30, buy=10,
today=2027-01-16, default EvnTariff, billing cycle starting day 1.
"""

import sqlite3
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.runtime import AppRuntime
from backend.services.money import build_money
from providers.base import Metrics, Provider
from providers.evn import EvnTariff
from providers.history import HistoryStore

AUDIT_ALLTIME_SAVED = 55_286_334  # compute_money(store.daily_full(1000), ...) reference
AUDIT_ALLTIME_MONTHS = 25
AUDIT_CAPPED_SAVED = 29_584_861   # old 400-day window reported this instead
AUDIT_PLATEAU_DELTA = 7_236       # what +39 days of data added under the old cap


def _daterange(a: date, b: date):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)


class _UnusedProvider(Provider):
    """build_money never touches the provider; it only needs to exist."""

    name = "unused"

    async def get_metrics(self) -> Metrics:
        return Metrics(source="cloud", status="online")

    async def fetch_daily_history(self, months: int = 18) -> dict:
        return {}

    async def fetch_daily_energy(self, months: int = 18) -> dict:
        return {}

    async def fetch_day_curve(self, day: str) -> dict:
        return {"points": []}


class AllTimeTotalTests(TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.store = HistoryStore(Path(self._tmp.name) / "hist.db")
        self._insert(date(2025, 1, 1), date(2027, 1, 15))  # 745 days

    def tearDown(self):
        self._tmp.cleanup()

    def _runtime(self, config: dict | None = None) -> AppRuntime:
        return AppRuntime(
            root=Path("."),
            config=config if config is not None else {"currency": "VND"},
            live_provider=_UnusedProvider(),
            history_provider=_UnusedProvider(),
            poll_interval=5,
            store=self.store,
            tariff=EvnTariff(),
        )

    def _insert(self, start: date, end: date):
        con = sqlite3.connect(self.store.path)
        con.executemany(
            "INSERT OR REPLACE INTO daily(day,kwh,cons,buy) VALUES(?,?,?,?)",
            [(d.isoformat(), 20.0, 30.0, 10.0) for d in _daterange(start, end)],
        )
        con.commit()
        con.close()

    def test_total_matches_alltime_reference(self):
        money = build_money(self._runtime(), date(2027, 1, 16))
        self.assertEqual(money["total"]["saved"], AUDIT_ALLTIME_SAVED)
        self.assertEqual(money["total"]["months"], AUDIT_ALLTIME_MONTHS)
        self.assertNotEqual(money["total"]["saved"], AUDIT_CAPPED_SAVED)

    def test_payback_recovered_is_alltime(self):
        runtime = self._runtime(config={"currency": "VND", "investment": {"total_vnd": 100_000_000}})
        payback = build_money(runtime, date(2027, 1, 16))["payback"]
        self.assertEqual(payback["recovered"], AUDIT_ALLTIME_SAVED)
        self.assertEqual(payback["remaining"], 100_000_000 - AUDIT_ALLTIME_SAVED)

    def test_total_grows_instead_of_plateauing(self):
        before = build_money(self._runtime(), date(2027, 1, 16))["total"]["saved"]
        self._insert(date(2027, 1, 16), date(2027, 2, 23))  # +39 days of data
        after = build_money(self._runtime(), date(2027, 2, 24))["total"]["saved"]
        delta = after - before
        # Old cap added only 7,236 VND for 39 days; true 39-day savings are ~3.03tr.
        self.assertGreater(delta, 1_000_000)
        self.assertLess(delta, 10_000_000)