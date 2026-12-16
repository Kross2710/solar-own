"""Historical metric and aggregation routes."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import datetime
import logging
from typing import Any, cast

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from backend.runtime import AppRuntime, get_runtime
from backend.services.history_summary import build_summary
from backend.services.money import build_money
from providers.base import VN_TZ

logger = logging.getLogger(__name__)


router = APIRouter(prefix="/api", tags=["history"])


@router.get("/history")
async def history(
    hours: int = Query(12, ge=1, le=1000),
    runtime: AppRuntime = Depends(get_runtime),
) -> JSONResponse:
    return JSONResponse(runtime.store.recent(hours))


@router.get("/daily")
async def daily(
    days: int = Query(30, ge=1, le=1000),
    include_unused_solar: bool = False,
    runtime: AppRuntime = Depends(get_runtime),
) -> JSONResponse:
    if include_unused_solar:
        return JSONResponse(runtime.store.daily_full(days, include_unused_solar=True))
    return JSONResponse(runtime.store.daily_full(days))


@router.get("/day")
async def day(
    date: datetime.date = Query(...),
    runtime: AppRuntime = Depends(get_runtime),
) -> JSONResponse:
    fetch_day_curve = getattr(runtime.history_provider, "fetch_day_curve", None)
    if not callable(fetch_day_curve):
        return JSONResponse(
            {"error": "not_supported", "date": date.isoformat(), "points": []}
        )

    iso = date.isoformat()
    try:
        fetch = cast(
            Callable[[str], Awaitable[dict[str, Any]]],
            fetch_day_curve,
        )
        return JSONResponse(await fetch(iso))
    except Exception:
        # Genuine provider failure: log server-side, return only a generic code.
        # Never echo the exception type/message (they can leak internals + caller input).
        logger.error("fetch_day_curve failed for %s", iso, exc_info=True)
        return JSONResponse({"error": "fetch_failed", "date": iso, "points": []})


@router.get("/summary")
async def summary(
    runtime: AppRuntime = Depends(get_runtime),
) -> JSONResponse:
    return JSONResponse(
        build_summary(
            runtime.store,
            runtime.tariff,
            runtime.config.get("currency") or "VND",
        )
    )

@router.get("/money")
async def money(
    runtime: AppRuntime = Depends(get_runtime),
) -> JSONResponse:
    """EVN tiered savings + projected bill + the real EVN bill of the last closed cycle."""
    try:
        return JSONResponse(build_money(runtime, datetime.datetime.now(VN_TZ).date()))
    except Exception:
        # Config-dependent failure (e.g. a tariff schedule gap the money layer
        # cannot price): log server-side and return a diagnostic code instead
        # of an opaque 500 — same pattern as /api/day.
        logger.error("build_money failed", exc_info=True)
        return JSONResponse({"error": "build_failed"})
