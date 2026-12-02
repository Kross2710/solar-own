import base64
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from providers.cloud_goodwe import (
    CloudGoodWeProvider,
    curve_points,
    energy_by_day,
    RATE_LIMIT_RETRIES,
    sems_password,
    sems_signature,
)
from providers.history import HistoryStore


class SemsPlusParsingTests(TestCase):
    def test_password_is_base64_of_md5_hex(self) -> None:
        self.assertEqual(sems_password("abc"), "OTAwMTUwOTgzY2QyNGZiMGQ2OTYzZjdkMjhlMTdmNzI=")

    def test_signature_binds_the_timestamp(self) -> None:
        signed = sems_signature("uid", "token", 1000)
        raw = base64.b64decode(signed).decode("ascii")
        digest, stamp = raw.rsplit("@", 1)
        self.assertEqual(stamp, "1000")
        self.assertEqual(len(digest), 64)

    def test_daily_energy_flips_grid_import_and_integrates_minutes(self) -> None:
        samples = []
        for minute in range(60):
            stamp = f"2026-09-24 00:{minute:02d}:00"
            samples.append(stamp)
        data = [
            {"item": "pSystem", "powerData": [{"tp": stamp, "power": 1.0} for stamp in samples]},
            {"item": "pConsum", "powerData": [{"tp": stamp, "power": 2.0} for stamp in samples]},
            {"item": "pGrid", "powerData": [{"tp": stamp, "power": -0.5} for stamp in samples]},
        ]

        day = energy_by_day(data)["2026-09-24"]

        self.assertEqual(day["pv"], 1.0)
        self.assertEqual(day["cons"], 2.0)
        self.assertEqual(day["buy"], 0.5)
        self.assertEqual(day["sell"], 0.0)

    def test_curve_converts_kw_and_sign(self) -> None:
        data = [
            {"item": "pSystem", "powerData": [
                {"tp": "2026-09-24 01:00:00", "power": 1.5},
                {"tp": "2026-09-24 01:01:00", "power": 9},
            ]},
            {"item": "pConsum", "powerData": [{"tp": "2026-09-24 01:00:00", "power": 2.0}]},
            {"item": "pBat", "powerData": [{"tp": "2026-09-24 01:00:00", "power": 0.2}]},
            {"item": "pGrid", "powerData": [{"tp": "2026-09-24 01:00:00", "power": -0.7}]},
            {"item": "soc", "powerData": [{"tp": "2026-09-24 01:00:00", "power": 20}]},
        ]

        points = curve_points(data)

        self.assertEqual(len(points), 1)
        self.assertEqual(points[0]["t"], "01:00")
        self.assertEqual(points[0]["pv"], 1500)
        self.assertEqual(points[0]["load"], 2000)
        self.assertEqual(points[0]["batt"], -200)
        self.assertEqual(points[0]["grid"], 700)
        self.assertEqual(points[0]["soc"], 20)


class SemsBackfillTests(IsolatedAsyncioTestCase):
    async def test_backfill_rejects_malformed_raw_timestamps(self) -> None:
        day = "2026-08-07"
        statistics = [{"item": "pSystem", "powerData": [
            {"tp": f"{day} 12:30:60", "power": 1.0},
            {"tp": f"{day} 12:35junk", "power": 2.0},
            {"tp": "2026-02-30 12:40:00", "power": 3.0},
            {"tp": f"{day} 12:45:59", "power": 4.0},
            {"tp": f"{day}T12:50", "power": 5.0},
        ]}]
        provider = CloudGoodWeProvider(account="", password="")
        self.addAsyncCleanup(provider.close)

        with patch.object(provider, "_statistics", return_value=statistics):
            curve = await provider.fetch_day_curve(day)

        with TemporaryDirectory() as folder:
            store = HistoryStore(Path(folder) / "history.db")
            count = store.backfill_samples(day, curve["points"])
            with closing(sqlite3.connect(store.path)) as connection:
                samples = connection.execute(
                    "SELECT minute, pv FROM samples ORDER BY minute"
                ).fetchall()

        self.assertEqual(count, 2)
        self.assertEqual(samples, [(f"{day}T12:45", 4000.0), (f"{day}T12:50", 5000.0)])

    async def test_energy_reads_single_day_windows(self):
        # The SEMS statistics endpoint only returns data for single-day windows,
        # so the backfill must request one day at a time to collect anything.
        from datetime import datetime

        from providers.base import VN_TZ

        provider = CloudGoodWeProvider(account="", password="")
        self.addAsyncCleanup(provider.close)
        today = datetime.now(VN_TZ).date()
        calls = []

        async def fake_statistics(start, end):
            calls.append((start, end))
            if start != end:
                return []  # multi-day windows carry no data
            if (today - end).days <= 2:
                return [{"item": "pSystem", "powerData": [
                    {"tp": f"{end.isoformat()} 12:00:00", "power": 1.0}
                ]}]
            return []

        with patch.object(provider, "_statistics", side_effect=fake_statistics), \
             patch.object(provider, "_ensure_station", new=AsyncMock(return_value=None)):
            result = await provider._energy(1)

        self.assertTrue(all(start == end for start, end in calls), "all calls must be single-day")
        self.assertTrue(result, "expected at least one day of data")


class CloudGoodWeRequestTests(IsolatedAsyncioTestCase):
    def _make_provider(self) -> CloudGoodWeProvider:
        provider = CloudGoodWeProvider(account="", password="")
        self.addAsyncCleanup(provider.close)
        provider._api = "http://fake"
        provider._session = {"uid": "u", "token": "t", "client": "semsPlusWeb"}
        return provider

    @staticmethod
    def _response(body: dict):
        class FakeResponse:
            def __init__(self, body: dict) -> None:
                self._body = body

            def json(self) -> dict:
                return self._body

        return FakeResponse(body)

    async def test_request_retries_rate_limited_calls(self) -> None:
        # A GY0429 (rate-limit) response must be retried with a backoff, not
        # raised immediately.
        provider = self._make_provider()
        rate_limited = {"code": "GY0429", "msg": "rate limit"}
        success = {"code": "0", "data": {"ok": True}}
        mock_request = AsyncMock(side_effect=[
            self._response(rate_limited),
            self._response(rate_limited),
            self._response(success),
        ])
        with patch.object(provider._client, "request", mock_request), \
             patch("providers.cloud_goodwe.asyncio.sleep", new=AsyncMock()):
            result = await provider._request("POST", "/path")

        self.assertEqual(result, success)
        self.assertEqual(mock_request.call_count, 3)

    async def test_request_gives_up_after_rate_limit_retries(self) -> None:
        provider = self._make_provider()
        rate_limited = {"code": "GY0429", "msg": "rate limit"}
        mock_request = AsyncMock(side_effect=[self._response(rate_limited)] * 10)
        with patch.object(provider._client, "request", mock_request), \
             patch("providers.cloud_goodwe.asyncio.sleep", new=AsyncMock()):
            with self.assertRaises(RuntimeError):
                await provider._request("POST", "/path")

        self.assertEqual(mock_request.call_count, RATE_LIMIT_RETRIES + 1)
