"""FastAPI application factory."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.api.assistant import router as assistant_router
from backend.api.history import router as history_router
from backend.api.metrics import router as metrics_router
from backend.api.optimization import router as optimization_router
from backend.api.push import router as push_router
from backend.api.system import background_tasks as system_background_tasks
from backend.api.system import router as system_router
from backend.runtime import AppRuntime, create_runtime
from backend.services.collector import close_providers, poll_loop
from backend.services.forecast import forecast_loop
from backend.services.notices import notices_loop
from backend.services.sync import evn_loop, sync_loop


def create_app(runtime: AppRuntime | None = None) -> FastAPI:
    app_runtime = runtime or create_runtime()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        tasks = [
            asyncio.create_task(poll_loop(app_runtime)),
            asyncio.create_task(sync_loop(app_runtime)),
            asyncio.create_task(evn_loop(app_runtime)),
            asyncio.create_task(forecast_loop(app_runtime)),
            asyncio.create_task(notices_loop(app_runtime)),
        ]
        if app_runtime.push_alerts is not None:
            tasks.append(asyncio.create_task(app_runtime.push_alerts.run()))
        try:
            yield
        finally:
            # Tasks spawned after startup are cancelled here too: left out, they would
            # only be cancelled by asyncio.run's cleanup after the loop already stopped
            # -- past the graceful-shutdown bound (SOLAR-P3-0006). The forecast init
            # task (accuracy_init_task) and manual-sync tasks are included so shutdown
            # waits for no training thread: they are read-only, next start retrains.
            late = list(system_background_tasks())
            if app_runtime.accuracy_init_task is not None:
                late.append(app_runtime.accuracy_init_task)
            for task in (*tasks, *late):
                task.cancel()
            await asyncio.gather(*tasks, *late, return_exceptions=True)
            await close_providers(app_runtime)

    application = FastAPI(
        title="Solar Dashboard",
        lifespan=lifespan,
    )
    application.state.runtime = app_runtime

    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_origin_regex=(
            r"https?://(localhost|127\.0\.0\.1|\[::1\]|"
            r"192\.168\.\d{1,3}\.\d{1,3}|"
            r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
            r"172\.(1[6-9]|2[0-9]|3[0-1])\.\d{1,3}\.\d{1,3}"
            r")(:\d+)?"
        ),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(metrics_router)
    application.include_router(history_router)
    application.include_router(optimization_router)
    application.include_router(assistant_router)
    application.include_router(system_router)
    application.include_router(push_router)

    @application.get("/", include_in_schema=False)
    async def root() -> JSONResponse:
        """Deliberate landing page: this process is API-only, no HTML is served.

        Keeps root probes and kiosk bookmarks off an incidental 404 and points
        them at the health endpoint and the Next.js dashboard instead.
        """
        return JSONResponse({
            "service": "solar-dashboard-api",
            "status": "/api/status",
            "docs": "/docs",
            "dashboard": "frontend/solar-next",
        })

    return application
