from unittest import TestCase

from tools.research.satellite_curtailment import estimate


class SatelliteCurtailmentTests(TestCase):
    def test_later_load_step_only_adds_its_own_interval(self):
        low = dict(pv=839, load=834, batt=5, soc=100, grid=0)
        high = dict(low, pv=3572, load=3572)
        morning = [(500, [low, low])] * 12
        later = [(500, [high, high])]
        before = estimate(morning, 10, 16)["covered_loss_kwh"]
        after = estimate(morning + later, 10, 16)["covered_loss_kwh"]
        self.assertAlmostEqual(after - before, (5000 - 3572) / 6000, places=2)

    def test_missing_radiation_produces_no_energy_estimate(self):
        p = dict(pv=900, load=900, batt=0, soc=100, grid=0)
        result = estimate([(None, [p, p])], 10, 16)
        self.assertIsNone(result["covered_loss_kwh"])
        self.assertEqual(result["missing_minutes"], 10)


class SatelliteHistoryTests(TestCase):
    def test_history_keeps_legacy_estimates_out_of_satellite_totals(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from providers.history import HistoryStore

        with TemporaryDirectory() as directory:
            path = Path(directory) / "history.db"
            legacy = HistoryStore(path)
            legacy.record_curtailment("2026-11-19", 22.4, "10:30")

            satellite_store = HistoryStore(path, satellite_curtailment=True)
            satellite_store.record_satellite_gain("2026-11-19", 11.96)
            self.assertEqual(satellite_store.curtailment_recent(), [])
            self.assertEqual(satellite_store.curtailment_days(), set())

            satellite_store.record_curtailment("2026-11-19", 38.8, "10:30")
            self.assertEqual(satellite_store.curtailment_recent()[0]["lost"], 38.8)
            self.assertEqual(legacy.curtailment_recent()[0]["lost"], 22.4)
            self.assertEqual(satellite_store.satellite_gains("2026-11-01", "2026-11-20"),
                             {"2026-11-19": 11.96})

            satellite_store.backfill_daily(
                {"2026-11-17": 20, "2026-11-18": 21, "2026-11-19": 22}, _today="2026-11-20"
            )
            legacy.record_curtailment("2026-11-17", 4.0, None)
            satellite_store.record_curtailment("2026-11-18", 0, None)
            self.assertEqual(
                [row["lost_kwh"] for row in satellite_store.daily_full(include_unused_solar=True)],
                [None, 0.0, 38.8],
            )
            self.assertNotIn("lost_kwh", satellite_store.daily_full()[0])


class SatelliteBackfillTests(TestCase):
    def test_failed_day_is_retried_after_later_days_are_saved(self):
        import asyncio
        from datetime import datetime, timedelta
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch

        from backend.services import curtailment
        from providers.base import VN_TZ
        from providers.history import HistoryStore

        today = datetime.now(VN_TZ).date()
        failed, later = ((today - timedelta(days=offset)).isoformat() for offset in (2, 1))
        curve = {"points": [
            dict(t=f"{minute // 60:02d}:{minute % 60:02d}",
                 pv=900, load=900, batt=0, soc=100, grid=0)
            for minute in range(365, 1081, 5)
        ]}
        radiation = {
            f"{day}T{minute // 60:02d}:{minute % 60:02d}": 500
            for day in (failed, later)
            for minute in range(370, 1081, 10)
        }
        fetch = AsyncMock(side_effect=[RuntimeError("SEMS unavailable"), curve, curve])
        with TemporaryDirectory() as directory:
            store = HistoryStore(Path(directory) / "history.db", satellite_curtailment=True)
            store.backfill_daily({failed: 20, later: 20}, _today=today.isoformat())
            for offset in (4, 3):
                store.record_satellite_gain((today - timedelta(days=offset)).isoformat(), 10)
            runtime = SimpleNamespace(
                config={"capacity_kw": 16}, latest={"lat": 10, "lon": 106},
                history_provider=SimpleNamespace(fetch_day_curve=fetch), store=store,
            )
            with (patch.object(curtailment.satellite, "fetch_radiation", return_value=radiation),
                  patch.object(curtailment, "REQUEST_PAUSE_SECONDS", 0)):
                self.assertEqual(asyncio.run(curtailment.backfill_satellite(runtime)), 1)
                self.assertEqual(store.curtailment_days(), {later})
                self.assertEqual(asyncio.run(curtailment.backfill_satellite(runtime)), 1)
                self.assertEqual(store.curtailment_days(), {failed, later})

    def test_falls_back_to_half_sine_when_satellite_data_missing(self):
        import asyncio
        from datetime import datetime, timedelta
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch

        from backend.services import curtailment
        from providers.base import VN_TZ
        from providers.history import HistoryStore

        today = datetime.now(VN_TZ).date()
        day = (today - timedelta(days=1)).isoformat()
        # Battery full in the afternoon; the inverter throttles PV down to the load.
        curve = {"points": [
            dict(t=f"{minute // 60:02d}:{minute % 60:02d}",
                 pv=5000 if 400 <= minute < 630 else (900 if 630 <= minute <= 900 else 0),
                 load=900, batt=0, soc=100 if 400 <= minute <= 900 else 30, grid=0)
            for minute in range(0, 1440, 5)
        ]}
        fetch = AsyncMock(return_value=curve)
        with TemporaryDirectory() as directory:
            store = HistoryStore(Path(directory) / "history.db", satellite_curtailment=True)
            store.backfill_daily({day: 20}, _today=today.isoformat())
            runtime = SimpleNamespace(
                config={"capacity_kw": 16}, latest={"lat": 10, "lon": 106},
                history_provider=SimpleNamespace(fetch_day_curve=fetch), store=store,
            )
            with (patch.object(curtailment.satellite, "fetch_radiation", return_value={}),
                  patch.object(curtailment, "REQUEST_PAUSE_SECONDS", 0)):
                asyncio.run(curtailment.backfill_satellite(runtime))
            self.assertEqual(store.curtailment_days(), {day})
            self.assertGreater(store.curtailment_recent()[0]["lost"], 0)
