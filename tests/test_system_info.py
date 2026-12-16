"""Version + system block for the settings sheet (GET /api/system)."""

import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from backend.api import system as system_module
from backend.app import create_app
from backend.runtime import AppRuntime
from providers.evn import EvnTariff
from tests.test_api import FakeProvider, FakeStore


class SystemEndpointTests(unittest.TestCase):
    """Read-only route: open like /api/metrics, fixed whitelist payload."""

    def setUp(self) -> None:
        runtime = AppRuntime(
            root=Path("."),
            config={"source": "mock", "currency": "VND"},
            live_provider=FakeProvider(),
            history_provider=FakeProvider(),
            poll_interval=5,
            store=FakeStore(),  # type: ignore[arg-type]
            tariff=EvnTariff(),
        )
        self.client_context = TestClient(create_app(runtime))
        self.client = self.client_context.__enter__()

    def tearDown(self) -> None:
        self.client_context.__exit__(None, None, None)

    def test_route_is_open_and_whitelisted(self) -> None:
        response = self.client.get("/api/system")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(set(body), {"version", "system"})
        self.assertEqual(set(body["version"]), {"semver", "release", "started_at", "python"})
        self.assertEqual(
            set(body["system"]),
            {
                "hostname", "os", "arch", "cpu_count", "load",
                "mem_total_bytes", "mem_available_bytes",
                "disk_total_bytes", "disk_free_bytes", "uptime_s",
            },
        )

    def test_payload_types_and_no_secrets(self) -> None:
        response = self.client.get("/api/system")
        body = response.json()

        self.assertIsInstance(body["version"]["release"], str)
        self.assertTrue(body["version"]["release"])
        self.assertRegex(
            body["version"]["started_at"],
            r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$",
        )
        self.assertRegex(body["version"]["python"], r"^\d+\.\d+")
        semver = body["version"]["semver"]
        self.assertTrue(semver is None or re.match(r"^\d+\.\d+\.\d+", semver))
        load = body["system"]["load"]
        self.assertTrue(load is None or (isinstance(load, list) and len(load) == 3))
        # Fixed whitelist only — nothing derived from config.json may leak.
        lowered = response.text.lower()
        for forbidden in ("password", "secret", "portal", "evn", "bearer", "api_key", "mock"):
            self.assertNotIn(forbidden, lowered)


    def test_semver_matches_repo_version_json(self) -> None:
        # The endpoint must serve exactly what version.json holds (#85).
        response = self.client.get("/api/system")
        body = response.json()
        on_disk = json.loads(Path(system_module._VERSION_FILE).read_text(encoding="utf-8"))
        self.assertEqual(body["version"]["semver"], on_disk["version"])

    def test_disk_usage_failure_yields_null_fields(self) -> None:
        # disk_usage was the only unguarded OS call; OSError must not 500 (#83).
        with mock.patch.object(system_module.shutil, "disk_usage", side_effect=OSError("no disk")):
            response = self.client.get("/api/system")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIsNone(body["system"]["disk_total_bytes"])
        self.assertIsNone(body["system"]["disk_free_bytes"])


class ReleaseDetectionTests(unittest.TestCase):
    def test_deploy_release_directory_wins(self) -> None:
        sha = "a1" * 20  # 40 hex characters, like solar-deploy/releases/<sha>
        with mock.patch.object(system_module.os, "getcwd", return_value=f"/srv/deploy/releases/{sha}"):
            # Normalized to the same 12-char form the git fallback returns (#83).
            self.assertEqual(system_module._detect_release(), sha[:12])

    def test_git_fallback_is_shortened(self) -> None:
        fake = mock.Mock(stdout="0123456789abcdef0123456789abcdef01234567", returncode=0)
        with (
            mock.patch.object(system_module.os, "getcwd", return_value="/home/kross/solar-dashboard"),
            mock.patch.object(system_module.subprocess, "run", return_value=fake),
        ):
            self.assertEqual(system_module._detect_release(), "0123456789ab")

    def test_missing_git_or_empty_output_is_unknown(self) -> None:
        with (
            mock.patch.object(system_module.os, "getcwd", return_value="/tmp/checkout"),
            mock.patch.object(system_module.subprocess, "run", side_effect=OSError("no git")),
        ):
            self.assertEqual(system_module._detect_release(), "unknown")
        empty = mock.Mock(stdout="  \n", returncode=128)
        with (
            mock.patch.object(system_module.os, "getcwd", return_value="/tmp/checkout"),
            mock.patch.object(system_module.subprocess, "run", return_value=empty),
        ):
            self.assertEqual(system_module._detect_release(), "unknown")


class ProcParsingTests(unittest.TestCase):
    def test_meminfo_reads_requested_key(self) -> None:
        with tempfile.NamedTemporaryFile(
            "w", suffix=".txt", delete=False, encoding="ascii"
        ) as fh:
            fh.write("MemTotal:       7881234 kB\nMemFree:         1234 kB\nMemAvailable:   5744000 kB\n")
            path = fh.name
        self.addCleanup(Path(path).unlink)

        self.assertEqual(system_module._meminfo_kib("MemTotal", path), 7881234)
        self.assertEqual(system_module._meminfo_kib("MemAvailable", path), 5744000)
        self.assertIsNone(system_module._meminfo_kib("SwapTotal", path))
        self.assertIsNone(system_module._meminfo_kib("MemTotal", path + ".missing"))

    def test_uptime_reads_first_field(self) -> None:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="ascii") as fh:
            fh.write("123456.78 999.00\n")
            path = fh.name
        self.addCleanup(Path(path).unlink)

        self.assertAlmostEqual(system_module._read_proc_first_float(path), 123456.78)
        self.assertIsNone(system_module._read_proc_first_float(path + ".missing"))


class SemverReaderTests(unittest.TestCase):
    def _write(self, content: str) -> Path:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
            fh.write(content)
            path = Path(fh.name)
        self.addCleanup(path.unlink)
        return path

    def test_valid_file_returns_version(self) -> None:
        self.assertEqual(system_module._read_semver(self._write('{"version": "1.2.3"}')), "1.2.3")

    def test_missing_file_is_none(self) -> None:
        self.assertIsNone(system_module._read_semver(Path("/nonexistent/version.json")))

    def test_malformed_or_wrong_shape_is_none(self) -> None:
        for content in ("not json", '{"version": 42}', '{"other": "x"}', "[1, 2]", ""):
            self.assertIsNone(system_module._read_semver(self._write(content)), content)


if __name__ == "__main__":
    unittest.main()
