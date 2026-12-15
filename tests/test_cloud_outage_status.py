"""Regression tests for SOLAR-P2-0003.

A SEMS+ fetch failure after the first successful poll used to return the
frozen cache with status=online, masking the outage: no outage state in
collector logs, /api/status or the DB unless Web Push was configured (audit
R1a-R1f). get_metrics now flags the frozen copy status=error while keeping
the last-known values and the frozen timestamp, so push.py's stale-age
detection keeps working and the collector records an error sample.
"""

import asyncio
import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from providers.base import Metrics, VN_TZ
from providers.cloud_goodwe import CloudGoodWeProvider
from providers.history import HistoryStore
from backend.services.collector import snapshot

FAKE = Metrics(
    source="cloud", status="online", timestamp="",
    pv_power_w=3000.0, load_power_w=1500.0, grid_power_w=-1200.0,
    battery_power_w=500.0, battery_soc=80.0,
    today_energy_kwh=12.5, today_consumption_kwh=20.0,
    today_buy_kwh=8.0, capacity_kw=5.0,
)


def make_provider(fetch_stub) -> CloudGoodWeProvider:
    p = CloudGoodWeProvider(account="test-dummy", password="***", region="cn")
    p.min_refresh_s = 0  # forces a fetch attempt on every get_metrics call
    p._fetch = fetch_stub
    return p


def outage_fetch(state: dict):
    async def fake_fetch() -> Metrics:
        state["n"] += 1
        if state["n"] == 1:
            return FAKE
        raise RuntimeError("simulated SEMS+ outage (network drop)")
    return fake_fetch


class CloudOutageStatusTests(unittest.TestCase):
    def test_fetch_failure_after_success_reports_error_not_online(self) -> None:
        state = {"n": 0}
        p = make_provider(outage_fetch(state))
        try:
            d1 = asyncio.run(p.get_metrics()).to_dict()
            d2 = asyncio.run(p.get_metrics()).to_dict()
        finally:
            asyncio.run(p.close())
        self.assertEqual(d1["status"], "online")
        self.assertEqual(d2["status"], "error")
        self.assertIsNotNone(d2["error"])
        self.assertIn("simulated SEMS+ outage", d2["error"])
        # Frozen timestamp preserved: push.py's stale-age detection depends on it.
        self.assertEqual(d1["timestamp"], d2["timestamp"])
        # Last-known values kept for display.
        self.assertEqual(d2["pv_power_w"], 3000.0)

    def test_collector_records_outage_state(self) -> None:
        with tempfile.TemporaryDirectory(prefix="audit-p2-0003-") as tmp:
            store = HistoryStore(Path(tmp) / "history.db")
            state = {"n": 0}
            p = make_provider(outage_fetch(state))
            runtime = SimpleNamespace(
                live_provider=p, history_provider=None, store=store,
                push_alerts=None, live_fallback_on=False, poll_interval=60, latest=None,
            )
            try:
                snap1 = asyncio.run(snapshot(runtime))
                snap2 = asyncio.run(snapshot(runtime))
            finally:
                asyncio.run(p.close())
            self.assertEqual(snap1["status"], "online")
            self.assertEqual(snap2["status"], "error")
            self.assertEqual(runtime.latest["status"], "error")
            self.assertFalse(runtime.live_fallback_on)

    def test_push_stale_detection_still_works(self) -> None:
        # Audit R1f guard: the frozen-timestamp path must keep firing
        # inverter-offline via push after OUTAGE_SECONDS.
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import serialization
        import backend.services.push as pushmod

        with tempfile.TemporaryDirectory(prefix="audit-p2-0003-push-") as tmp:
            root = Path(tmp)
            key = ec.generate_private_key(ec.SECP256R1())
            pem = key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            (root / "vapid.pem").write_bytes(pem)
            cfg = {
                "private_key_file": "vapid.pem",
                "contact": "mailto:audit@example.invalid",
                "setup_code": "audit-setup-code-0000000",
            }
            pa = pushmod.PushAlerts(root, cfg)
            frozen = FAKE.to_dict()  # stamps timestamp=now, like a last-good poll
            pa.observe(frozen)
            fresh = pa.transitions(time.time())
            stale = pa.transitions(time.time() + pushmod.OUTAGE_SECONDS + 60)
            self.assertNotIn("inverter-offline", fresh)
            self.assertIn("inverter-offline", stale)


if __name__ == "__main__":
    unittest.main()