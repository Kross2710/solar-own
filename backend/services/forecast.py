"""Solar yield forecast: weather ingestion, model training and the /api/forecast payload."""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime
from typing import Any, Callable

from backend.services.day_ahead import build_day_ahead
from backend.runtime import AppRuntime
from providers import forecast as fc_mod
from providers.base import VN_TZ


REFRESH_SECONDS = 12 * 3600
# Until the first poll delivers the site's lat/lon, retry often.
WAIT_FOR_LOCATION_SECONDS = 30
WAIT_FOR_SYNC_SECONDS = 10 * 60
MIN_TRAINING_DAYS = 20


def _location(runtime: AppRuntime) -> tuple[float | None, float | None]:
    latest = runtime.latest or {}
    return latest.get("lat"), latest.get("lon")


async def _run_off_loop(func: Callable[..., Any], *args: Any) -> Any:
    """Run a CPU-bound callable on a dedicated daemon thread and await its result.

    uvicorn >= 0.49 on Python 3.12+ exits through asyncio.run, whose cleanup joins the
    loop's DEFAULT thread-pool executor. CPU-bound work submitted there (fit,
    backtest_for) therefore blocks process exit for its remaining duration -- past
    timeout_graceful_shutdown, until systemd SIGKILLs the service (SOLAR-P3-0006).
    A daemon thread owned by the app is never joined at exit: either the call completes
    and reports its result, or shutdown abandons it mid-flight and the process exits
    within the grace bound. Both workloads are read-only (fit trains from a snapshot of
    rows, backtest_for only scores), so abandonment cannot corrupt state; the next start
    simply retrains.
    """
    loop = asyncio.get_running_loop()
    future: asyncio.Future[Any] = loop.create_future()

    def _settle(setter: Callable[[Any], None], value: Any) -> None:
        try:
            setter(value)
        except asyncio.InvalidStateError:
            pass  # the awaiting task was cancelled: nobody is left to receive it

    def _deliver(setter: Callable[[Any], None], value: Any) -> None:
        try:
            loop.call_soon_threadsafe(_settle, setter, value)
        except RuntimeError:
            pass  # loop already closed (shutdown abandoned this thread)

    def _work() -> None:
        try:
            result = func(*args)
        except BaseException as error:  # re-raised inside the awaiting coroutine
            _deliver(future.set_exception, error)
        else:
            _deliver(future.set_result, result)

    threading.Thread(target=_work, daemon=True, name=f"cpu-bound:{getattr(func, '__name__', 'work')}").start()
    return await future


async def refresh_forecast(runtime: AppRuntime) -> bool:
    """Fetch weather (archive for history + forecast for the next days), then retrain.

    The archive API covers the whole history consistently for training; the forecast
    API provides the next 7 days and fills the few recent days the archive still lags.
    Everything is cached in weather_daily.
    """
    forecaster = runtime.forecaster
    if not forecaster.available:
        return False
    lat, lon = _location(runtime)
    if lat is None or lon is None:
        return False

    store = runtime.store
    have = [row for row in store.daily_full(4000) if row.get("kwh") is not None]
    if len(have) < MIN_TRAINING_DAYS:
        return False

    today = datetime.now(VN_TZ).date().isoformat()
    archive_rad_days: set[str] = set()
    try:
        archive = await fc_mod.fetch_archive_weather(lat, lon, have[0]["day"], today)
        store.weather_upsert(archive)
        archive_rad_days = {day for day, value in archive.items() if value.get("rad") is not None}
    except Exception as error:
        print(f"  [forecast] archive error: {type(error).__name__}: {error}", flush=True)

    try:
        forecast_weather = await fc_mod.fetch_daily_weather(
            lat, lon, today, past_days=14, forecast_days=7
        )
        # Future days stay is_fcst=1. Past days the archive has not published yet are
        # filled from the forecast as is_fcst=0 so they train now; the archive overwrites
        # them on a later cycle.
        fill: dict[str, Any] = {}
        for day, value in forecast_weather.items():
            if day > today:
                fill[day] = value
            elif day not in archive_rad_days and value.get("rad") is not None:
                fill[day] = {**value, "is_fcst": 0}
        store.weather_upsert(fill)
    except Exception as error:
        print(f"  [forecast] forecast error: {type(error).__name__}: {error}", flush=True)

    # Training is CPU-bound (numpy + sklearn bake-off): keep it off the event loop
    # and off the default executor asyncio.run joins at shutdown (_run_off_loop).
    ok = await _run_off_loop(forecaster.fit, store.training_rows(), today)
    if ok:
        quality = forecaster.quality
        print(
            f"  [forecast] {quality['model']}: MAE {quality['mae']} kWh, "
            f"MAPE {quality['mape']}%, R² {quality['r2']}, n={quality['n_train']}",
            flush=True,
        )
        # Đặc trưng thời tiết không có dữ liệu nào trong tập train bị impute về 0 ->
        # mô hình mất hẳn đặc trưng đó mà vẫn báo ready. Phải thấy trong journal.
        if quality.get("empty_features"):
            print(
                f"  [forecast] WARNING: weather features with no training data "
                f"(imputed to 0, model cannot use them): "
                f"{', '.join(quality['empty_features'])}",
                flush=True,
            )
    return ok


async def forecast_loop(runtime: AppRuntime) -> None:
    try:
        await asyncio.wait_for(runtime.synced.wait(), timeout=WAIT_FOR_SYNC_SECONDS)
    except asyncio.TimeoutError:
        pass
    first_pass = True
    while True:
        lat, _lon = _location(runtime)
        if lat is None:
            await asyncio.sleep(WAIT_FOR_LOCATION_SECONDS)
            continue
        try:
            async with runtime.forecast_lock:
                if not first_pass or not runtime.forecaster.ready:
                    await refresh_forecast(runtime)
                first_pass = False
            await build_day_ahead(runtime)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            print(f"  [forecast] error: {type(error).__name__}: {error}", flush=True)
        await asyncio.sleep(REFRESH_SECONDS)


async def build_forecast(runtime: AppRuntime) -> dict[str, Any]:
    """Next days' yield forecast + honest walk-forward model quality."""
    forecaster = runtime.forecaster
    if not forecaster.available:
        return {"ready": False, "reason": "no_numpy"}
    if not forecaster.ready:
        async with runtime.forecast_lock:
            if not forecaster.ready:
                await refresh_forecast(runtime)
    if not forecaster.ready:
        return {"ready": False, "reason": "not_enough_data"}

    store = runtime.store
    today = datetime.now(VN_TZ).date().isoformat()
    weather = {row["day"]: row for row in store.weather_all()}
    days = [today] + [day for day in sorted(weather) if day > today][:6]
    predictions = forecaster.predict_days(weather, [day for day in days if day in weather])
    for prediction in predictions:
        prediction["today"] = prediction["date"] == today

    # Khóa số dự báo hôm nay cả ngày: lần refresh hai lần/ngày (thời tiết + model)
    # không làm số hôm nay dao động; ngày mai trở đi vẫn động theo thời tiết.
    locked = forecaster.today_yield_locked(today, weather)
    if locked is not None:
        rmse = forecaster.quality.get("rmse")
        for prediction in predictions:
            if prediction["date"] == today:
                prediction["kwh"] = locked
                if rmse:
                    prediction["lo"] = round(max(0.0, locked - rmse), 1)
                    prediction["hi"] = round(locked + rmse, 1)

    last_30 = [row["kwh"] for row in store.daily(40) if row.get("kwh") is not None][-30:]
    return {
        "ready": True,
        "model": forecaster.model_name,
        "avg30_kwh": round(sum(last_30) / len(last_30), 1) if last_30 else None,
        "night_need_kwh": store.night_load_avg_kwh(14),
        "quality": {key: value for key, value in forecaster.quality.items() if key != "board"},
        "days": predictions,
        "updated_at": forecaster.updated_at,
    }


async def build_accuracy(runtime: AppRuntime, model: str | None = None) -> dict[str, Any]:
    if not runtime.forecaster.ready:
        task = getattr(runtime, "accuracy_init_task", None)
        if task is None or task.done():
            task = asyncio.create_task(build_forecast(runtime))
            runtime.accuracy_init_task = task
            def finished(completed):
                if not completed.cancelled() and completed.exception() is not None:
                    print("  [accuracy] forecast initialization failed", flush=True)
            task.add_done_callback(finished)
        return {"ready": False, "reason": "forecast_not_ready"}
    name = model or runtime.forecaster.model_name
    result = await _run_off_loop(runtime.forecaster.backtest_for, name)
    if result is None:
        return {"ready": False, "reason": "unknown_model"}
    return {"ready": True, **result}
