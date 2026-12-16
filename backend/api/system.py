"""Settings sheet: system status, manual sync and the CSV export."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import platform
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, Response

from backend.api.auth import ApiToken
from backend.runtime import AppRuntime, get_runtime
from backend.services.sync import sync_once
from providers.base import VN_TZ


router = APIRouter(prefix="/api", tags=["system"])

# SEMS rate-limits aggressively; a manual sync right after another one adds nothing.
MANUAL_SYNC_GAP_SECONDS = 120

_background: set[asyncio.Task] = set()


def background_tasks() -> list[asyncio.Task]:
    """Snapshot of the post-startup tasks (manual syncs) so the lifespan can cancel them too."""
    return list(_background)


# --- version + system block for the settings sheet (GET /api/system) ---

_STARTED_AT = datetime.now(timezone.utc)
_SHA40 = re.compile(r"[0-9a-f]{40}")


def _detect_release() -> str:
    """Production runs from solar-deploy/releases/<sha> (cwd resolves the symlink);
    a dev checkout falls back to git. Computed once at import, not per request."""
    parts = os.getcwd().split(os.sep)
    if len(parts) >= 2 and parts[-2] == "releases" and _SHA40.fullmatch(parts[-1]):
        return parts[-1][:12]  # same 12-char form as the git fallback below
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=3, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    sha = result.stdout.strip()
    return sha[:12] if sha else "unknown"


_RELEASE = _detect_release()


_VERSION_FILE = Path(__file__).resolve().parents[2] / "version.json"


def _read_semver(path: Path = _VERSION_FILE) -> str | None:
    """SemVer from the repo-root version.json — the single source of truth,
    bumped by release-please. A missing or malformed file yields None."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    version = data.get("version") if isinstance(data, dict) else None
    return version if isinstance(version, str) and version else None


_SEMVER = _read_semver()


def _read_proc_first_float(path: str) -> float | None:
    try:
        with open(path, encoding="ascii") as handle:
            return float(handle.read().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def _meminfo_kib(key: str, path: str = "/proc/meminfo") -> int | None:
    try:
        with open(path, encoding="ascii") as handle:
            for line in handle:
                name, _, rest = line.partition(":")
                if name == key:
                    return int(rest.split()[0])
    except (OSError, ValueError, IndexError):
        pass
    return None


def _loadavg() -> list[float] | None:
    try:
        return [round(value, 2) for value in os.getloadavg()]
    except OSError:
        return None


def _disk_usage(path: str = "/") -> Any | None:
    try:
        return shutil.disk_usage(path)
    except OSError:
        return None


def _seconds_since(iso: str | None) -> float | None:
    if not iso:
        return None
    return (datetime.now(VN_TZ) - datetime.fromisoformat(iso)).total_seconds()


@router.get("/status")
async def status(token: ApiToken, runtime: AppRuntime = Depends(get_runtime)) -> JSONResponse:
    store = runtime.store
    rows = store.daily_full(4000)
    evn_days = store.evn_daily_all()
    forecaster = runtime.forecaster
    quality: dict[str, Any] = forecaster.quality if forecaster.ready else {}

    return JSONResponse({
        "source": runtime.config.get("source") or "mock",
        "live": (runtime.latest or {}).get("status"),
        "history": {
            "days": len(rows),
            "first_day": rows[0]["day"] if rows else None,
            "last_day": rows[-1]["day"] if rows else None,
        },
        "sync": {
            "running": runtime.sync_lock.locked(),
            "last": runtime.last_sync,
            "supported": callable(getattr(runtime.history_provider, "fetch_daily_history", None)),
        },
        "evn": {
            "enabled": bool(((runtime.config.get("evn") or {}).get("portal") or {}).get("enabled")),
            "last_day": evn_days[-1]["day"] if evn_days else None,
            "bills": store.evn_counts()["bills"],
            "last_sync": runtime.evn_last_sync.isoformat() if runtime.evn_last_sync else None,
            "last_error": runtime.evn_last_error,
            "failure_since": runtime.evn_failure_since.isoformat() if runtime.evn_failure_since else None,
        },
        "forecast": {
            "ready": forecaster.ready,
            "model": forecaster.model_name if forecaster.ready else None,
            "mae_kwh": quality.get("mae"),
            "n_train": quality.get("n_train"),
            "updated_at": forecaster.updated_at if forecaster.ready else None,
        },
        "assistant": bool(runtime.assistant and runtime.assistant.chat_enabled),
    })


@router.get("/system")
async def system() -> JSONResponse:
    """Read-only version + system block for the settings sheet.

    Open like the other read-only routes (/api/metrics): the payload is a fixed
    whitelist of OS-level facts — never config values, credentials or env vars.
    """
    mem_total = _meminfo_kib("MemTotal")
    mem_available = _meminfo_kib("MemAvailable")
    disk = _disk_usage()
    uptime = _read_proc_first_float("/proc/uptime")
    return JSONResponse({
        "version": {
            "semver": _SEMVER,
            "release": _RELEASE,
            "started_at": _STARTED_AT.isoformat(timespec="seconds"),
            "python": platform.python_version(),
        },
        "system": {
            "hostname": platform.node(),
            "os": f"{platform.system()} {platform.release()}",
            "arch": platform.machine(),
            "cpu_count": os.cpu_count(),
            "load": _loadavg(),
            "mem_total_bytes": mem_total * 1024 if mem_total is not None else None,
            "mem_available_bytes": mem_available * 1024 if mem_available is not None else None,
            "disk_total_bytes": disk.total if disk is not None else None,
            "disk_free_bytes": disk.free if disk is not None else None,
            "uptime_s": int(uptime) if uptime is not None else None,
        },
    })


@router.post("/sync")
async def sync_now(token: ApiToken, runtime: AppRuntime = Depends(get_runtime)) -> JSONResponse:
    """Start a sync pass in the background; the UI polls /api/status for the result."""
    if runtime.sync_lock.locked():
        return JSONResponse({"ok": False, "reason": "running"}, status_code=409)
    since = _seconds_since((runtime.last_sync or {}).get("finished_at"))
    if since is not None and since < MANUAL_SYNC_GAP_SECONDS:
        return JSONResponse(
            {"ok": False, "reason": "too_soon", "retry_in": round(MANUAL_SYNC_GAP_SECONDS - since)},
            status_code=429,
        )
    task = asyncio.create_task(sync_once(runtime))
    _background.add(task)
    task.add_done_callback(_background.discard)
    return JSONResponse({"ok": True})


@router.get("/export.csv")
async def export_csv(token: ApiToken, runtime: AppRuntime = Depends(get_runtime)) -> Response:
    """The whole `daily` table (it is never pruned): generation, consumption, grid purchase."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["day", "generation_kwh", "consumption_kwh", "grid_buy_kwh"])
    for row in runtime.store.daily_full(4000):
        writer.writerow([row["day"], row.get("kwh"), row.get("cons"), row.get("buy")])
    today = datetime.now(VN_TZ).date().isoformat()
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="solar-daily-{today}.csv"'},
    )
