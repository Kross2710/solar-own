"""SOLAR-P3-0008: non-login EVN portal error states must surface, not be swallowed.

The portal answers every call with a JSON `state`; anything other than 'success'
(e.g. 'error' for a bad customer id or a portal form change) used to make
fetch_daily/fetch_bills return {} silently, so evn_loop booked the empty result
as a success: evn_last_error stayed None and the evn_sync_dead notice never fired
while the EVN ground-truth tables went stale. Mock transport only — no network.
"""
import asyncio
import tempfile
from datetime import date
from pathlib import Path
from unittest import TestCase

import httpx

from backend.runtime import AppRuntime
from backend.services import sync as sync_service
from providers.evn import EvnTariff
from providers.evn_portal import EvnAuthError, EvnPortal, EvnPortalError
from providers.history import HistoryStore


def _portal(handler) -> EvnPortal:
    p = EvnPortal("0000000000", "dummy@example.com", "dummy-pass")
    p._client = httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=5.0)
    return p


def _login_ok(request) -> httpx.Response:
    return httpx.Response(200, json={"state": "success"})


def _error_handler(request) -> httpx.Response:
    if request.url.path.endswith("checkLG"):
        return _login_ok(request)
    return httpx.Response(200, json={"state": "error", "alert": "ma khong hop le"})


class PortalErrorStateTests(TestCase):
    def test_fetch_daily_error_state_raises(self) -> None:
        p = _portal(_error_handler)
        with self.assertRaises(EvnPortalError) as ctx:
            asyncio.run(p.fetch_daily(date(2026, 12, 1), date(2026, 12, 15)))
        self.assertIn("ma khong hop le", str(ctx.exception))

    def test_fetch_bills_error_state_raises(self) -> None:
        p = _portal(_error_handler)
        with self.assertRaises(EvnPortalError):
            asyncio.run(p.fetch_bills())

    def test_fetch_payments_error_state_raises(self) -> None:
        p = _portal(_error_handler)
        with self.assertRaises(EvnPortalError):
            asyncio.run(p.fetch_payments())

    def test_error_login_relogin_is_bounded_then_raises(self) -> None:
        # Session expiry retries exactly one forced re-login; if the portal still
        # answers error_login, that must surface instead of returning {} silently.
        calls = {"login": 0}

        def handler(request) -> httpx.Response:
            if request.url.path.endswith("checkLG"):
                calls["login"] += 1
                return httpx.Response(200, json={"state": "success"})
            return httpx.Response(200, json={"state": "error_login"})

        p = _portal(handler)
        with self.assertRaises(EvnPortalError):
            asyncio.run(p.fetch_daily(date(2026, 12, 1), date(2026, 12, 15)))
        self.assertEqual(calls["login"], 2)  # 1 initial + 1 forced relogin, no more

    def test_4xx_error_login_still_relogins_once(self) -> None:
        # #67: a 4xx carrying state=error_login must still take the bounded
        # re-login path — the r.is_error guard must not preempt it.
        calls = {"login": 0}

        def handler(request) -> httpx.Response:
            if request.url.path.endswith("checkLG"):
                calls["login"] += 1
                return _login_ok(request)
            return httpx.Response(401, json={"state": "error_login"})

        p = _portal(handler)
        with self.assertRaises(EvnPortalError) as ctx:
            asyncio.run(p.fetch_daily(date(2026, 12, 1), date(2026, 12, 15)))
        self.assertEqual(calls["login"], 2)
        self.assertIn("error_login", str(ctx.exception))

    def test_success_state_still_parses_rows(self) -> None:
        # Guard against over-raising: a genuine success must parse as before.
        def handler(request) -> httpx.Response:
            if request.url.path.endswith("checkLG"):
                return _login_ok(request)
            return httpx.Response(200, json={"state": "success", "data": {
                "sanluong_tungngay": [
                    {"ngayFull": "01/12/2026", "Tong": "11,704.90", "tong_p_giao": "1034.00"},
                ]}})

        p = _portal(handler)
        out = asyncio.run(p.fetch_daily(date(2026, 12, 1), date(2026, 12, 15)))
        self.assertEqual(out, {"2026-12-01": {"kwh": 11704.9, "index": 1034.0}})


class SyncOnceErrorTests(TestCase):
    """Loop-level proof: the error state propagates out of evn_sync_once, so
    evn_loop's except branch records evn_last_error and starts the failure streak
    that the evn_sync_dead notice measures (instead of booking {} as success)."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = HistoryStore(Path(self.tmp.name) / "history.db")

    def test_evn_sync_once_raises_on_portal_error_state(self) -> None:
        # One stored day puts evn_sync_once on the sync_recent path.
        self.store.evn_backfill_daily({"2026-12-01": {"kwh": 8.0}})
        runtime = AppRuntime(
            root=Path("."),
            config={},
            live_provider=None,
            history_provider=None,
            poll_interval=5,
            store=self.store,
            tariff=EvnTariff(),
        )
        p = _portal(_error_handler)
        with self.assertRaises(EvnPortalError):
            asyncio.run(sync_service.evn_sync_once(runtime, p))


class NonJsonResponseTests(TestCase):
    """Issue #61: a non-JSON response or HTTP error must raise typed EvnPortalError.

    The portal (unofficial, behind a proxy/gateway) can answer with an HTML error
    page or a 5xx body; previously r.json() threw an untyped JSONDecodeError and
    a 5xx carrying {'state':'success'} was parsed as a success.
    """

    def _handler(self, data_response_factory):
        # Build a fresh Response per call — reusing one httpx.Response object
        # across requests is fragile (#67).
        def handler(request):
            if request.url.path.endswith("checkLG"):
                return _login_ok(request)
            return data_response_factory()
        return handler

    def test_html_body_raises_typed_error(self) -> None:
        # 200 + HTML (gateway error page): typed EvnPortalError, not JSONDecodeError
        p = _portal(self._handler(
            lambda: httpx.Response(200, text="<html><body>502 Bad Gateway</body></html>")))
        with self.assertRaises(EvnPortalError) as ctx:
            asyncio.run(p.fetch_daily(date(2026, 12, 1), date(2026, 12, 15)))
        self.assertIn("JSON", str(ctx.exception))

    def test_http_error_with_success_state_raises(self) -> None:
        # 500 + {'state':'success'} body: the HTTP error wins, data must not be returned
        p = _portal(self._handler(lambda: httpx.Response(
            500, json={"state": "success", "data": {
                "sanluong_tungngay": [
                    {"ngayFull": "01/12/2026", "Tong": "5.00"}]}})))
        with self.assertRaises(EvnPortalError) as ctx:
            asyncio.run(p.fetch_daily(date(2026, 12, 1), date(2026, 12, 15)))
        self.assertIn("500", str(ctx.exception))
        # #68: the message carries the portal's own state so logs show what
        # came back behind the HTTP code
        self.assertIn("success", str(ctx.exception))


class LoginFailureTests(TestCase):
    """Issue #62: pin the login() failure path and the backoff class split.

    A credential problem must stay EvnAuthError (slow auth backoff) and never
    merge into EvnPortalError (transient backoff) — _evn_backoff keys off the
    isinstance check, so a refactor that collapses the two classes would flip
    retry behaviour silently.
    """

    def test_login_non_success_state_raises_auth_error(self) -> None:
        def handler(request):
            return httpx.Response(200, json={"state": "error", "alert": "sai tai khoan"})

        p = _portal(handler)
        with self.assertRaises(EvnAuthError) as ctx:
            asyncio.run(p.login())
        self.assertIn("sai tai khoan", str(ctx.exception))
        self.assertFalse(p._logged_in)

    def test_login_success_sets_flag(self) -> None:
        p = _portal(_login_ok)
        self.assertTrue(asyncio.run(p.login()))
        self.assertTrue(p._logged_in)

    def test_login_html_body_raises_typed_auth_error(self) -> None:
        # #66: a non-JSON login response must raise typed EvnAuthError (slow
        # auth backoff), not an untyped JSONDecodeError.
        p = _portal(lambda request: httpx.Response(200, text="<html>gateway</html>"))
        with self.assertRaises(EvnAuthError) as ctx:
            asyncio.run(p.login())
        self.assertIn("JSON", str(ctx.exception))
        self.assertFalse(p._logged_in)

    def test_backoff_distinguishes_auth_from_portal_errors(self) -> None:
        self.assertEqual(sync_service._evn_backoff(EvnAuthError("x")),
                         sync_service.EVN_AUTH_BACKOFF)
        self.assertEqual(sync_service._evn_backoff(EvnPortalError("x")),
                         sync_service.EVN_TRANSIENT_BACKOFF)
        self.assertNotEqual(sync_service.EVN_AUTH_BACKOFF,
                            sync_service.EVN_TRANSIENT_BACKOFF)
