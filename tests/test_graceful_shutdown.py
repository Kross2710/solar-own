"""SOLAR-P3-0006: a restart landing mid-training must not block process exit.

Mirrors the auditor's isolated repro (real create_app + real lifespan + real
build_accuracy, stubbed slow fit, no network): CPU-bound training runs on an
abandonable daemon thread, so asyncio.run's cleanup -- which joins the DEFAULT
executor on Python 3.12+ -- no longer waits for it past timeout_graceful_shutdown.
"""

import asyncio
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from backend.app import create_app
from backend.runtime import create_runtime
from backend.services import forecast as forecast_service
from providers import forecast as fc_mod

# Stand-in for the numpy + sklearn bake-off training.
FIT_SECONDS = 4.0
# Normal startup + probe sleeps stay well under this; joining a mid-flight fit
# (the old default-executor behaviour) would push the exit past it.
EXIT_BOUND_SECONDS = 3.0


class StubForecaster:
    """The SolarForecaster surface used by refresh_forecast / build_forecast."""

    def __init__(self) -> None:
        self.ready = False
        self.available = True
        self.quality: dict = {}
        self.model_name = "stub"
        self.updated_at = None

    def fit(self, train_rows: list, today_iso: str) -> bool:
        time.sleep(FIT_SECONDS)  # stands in for the CPU-bound training
        self.ready = True
        self.quality = {
            "model": "stub",
            "mae": 1.0,
            "mape": 5.0,
            "r2": 0.9,
            "n_train": len(train_rows),
        }
        return True

    def predict_days(self, weather: dict, days: list) -> list:
        return []

    def today_yield_locked(self, today_iso: str, weather: dict):
        return None


class RuntimeCase(TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = create_runtime(
            config={"source": "mock", "poll_interval_seconds": 1},
            root=Path(self.tmp.name),
        )
        # Seed 25 days so refresh_forecast passes MIN_TRAINING_DAYS.
        today = date.today()
        rows = {
            (today - timedelta(days=i)).isoformat(): 10.0 + i * 0.1 for i in range(1, 26)
        }
        self.runtime.store.backfill_daily(rows)
        self.runtime.forecaster = StubForecaster()

    def tearDown(self) -> None:
        self.tmp.cleanup()


class ShutdownDuringTrainingTests(RuntimeCase):
    def test_exit_does_not_wait_for_in_flight_training(self) -> None:
        async def _empty_weather(*args, **kwargs) -> dict:
            return {}

        app = create_app(self.runtime)
        with patch.object(fc_mod, "fetch_archive_weather", _empty_weather), \
                patch.object(fc_mod, "fetch_daily_weather", _empty_weather):
            async def main() -> None:
                async with app.router.lifespan_context(app):
                    for _ in range(50):
                        if self.runtime.latest is not None:
                            break
                        await asyncio.sleep(0.2)
                    # Forecaster not ready yet: this spawns the init task that starts
                    # training and returns immediately (the audited trigger path).
                    result = await forecast_service.build_accuracy(self.runtime)
                    self.assertEqual(result, {"ready": False, "reason": "forecast_not_ready"})
                    task = self.runtime.accuracy_init_task
                    self.assertIsNotNone(task)
                    self.assertFalse(task.done())
                    await asyncio.sleep(0.5)  # let the training thread get inside fit()
                # Lifespan shutdown cancels the init task itself (it is in the cancel
                # list) instead of leaving it for asyncio.run's cleanup: the read-only
                # training thread is abandoned, not joined.
                self.assertTrue(task.cancelled())

            started = time.monotonic()
            asyncio.run(main())
            elapsed = time.monotonic() - started

        # With the old run_in_executor(None, ...) fit stayed on the default executor,
        # which asyncio.run joins at cleanup: the exit waited out FIT_SECONDS.
        self.assertLess(elapsed, EXIT_BOUND_SECONDS)


class OffLoopRunnerTests(TestCase):
    def test_results_and_errors_flow_back_to_the_loop(self) -> None:
        def boom() -> None:
            raise ValueError("fit failed")

        async def main() -> None:
            self.assertEqual(await forecast_service._run_off_loop(lambda: 42), 42)
            with self.assertRaises(ValueError):
                await forecast_service._run_off_loop(boom)

        asyncio.run(main())

    def test_shutdown_abandons_the_worker_thread(self) -> None:
        async def main() -> None:
            task = asyncio.create_task(
                forecast_service._run_off_loop(time.sleep, FIT_SECONDS)
            )
            await asyncio.sleep(0.2)
            task.cancel()  # shutdown: the thread is abandoned, not joined

        started = time.monotonic()
        asyncio.run(main())
        # A joined executor (or a non-daemon pool) would keep asyncio.run inside
        # the sleep (~FIT_SECONDS); the daemon thread exits with the process.
        self.assertLess(time.monotonic() - started, 2.0)