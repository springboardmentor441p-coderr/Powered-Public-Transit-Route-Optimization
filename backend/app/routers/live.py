"""Live predictions, vehicle monitoring, and scoring API endpoints."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from backend.app.live import bustime_client, gtfs_client, live_forecast, ridership_client
from backend.app.live.env import (
    LiveExternalError,
    LiveNotConfiguredError,
    ScheduleUnavailableError,
    get_bustime_api_key,
    get_ny_app_token,
    is_fake_mode,
    now_ny,
    today_ny,
    tomorrow_ny,
)
from backend.app.live.scoring import score_published_live_forecasts

router = APIRouter(prefix="/api/live", tags=["live"])


class LiveForecastRequest(BaseModel):
    route: str = Field(..., min_length=1, max_length=32)
    target_date: str = Field(
        default="today",
        description="Target service date in America/New_York: 'today', 'tomorrow', or YYYY-MM-DD.",
    )


def _runtime_cache_dir(request: Request):
    return request.app.state.runtime.runtime_dir / "cache"


@router.get("/status")
def get_live_status(request: Request) -> dict:
    """Return latest published ridership date, GTFS cache metadata, Bus Time status, and NY time."""
    cache_dir = _runtime_cache_dir(request)
    ny_now = now_ny()
    ny_today = ny_now.strftime("%Y-%m-%d")
    try:
        pub_date = ridership_client.published_through(cache_dir=cache_dir)
        gtfs_meta = gtfs_client.ensure_current_gtfs(cache_dir=cache_dir)
    except LiveExternalError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    delay_days = max(
        0,
        (datetime.strptime(ny_today, "%Y-%m-%d") - datetime.strptime(pub_date, "%Y-%m-%d")).days,
    )
    bustime_configured = is_fake_mode() or bool(get_bustime_api_key())
    ny_token_configured = bool(get_ny_app_token())

    return {
        "published_through": pub_date,
        "delay_days": delay_days,
        "gtfs_download_date": gtfs_meta.get("download_date"),
        "gtfs_sha256": gtfs_meta.get("sha256"),
        "gtfs_service_start": gtfs_meta.get("service_start"),
        "gtfs_service_end": gtfs_meta.get("service_end"),
        "bustime_configured": bustime_configured,
        "ny_app_token_configured": ny_token_configured,
        "ridership_cache_age_seconds": ridership_client.ridership_cache_age_seconds(cache_dir),
        "gtfs_cache_age_seconds": gtfs_meta.get("cache_age_seconds"),
        "now_ny_iso": ny_now.isoformat(timespec="seconds"),
        "now_ny_display": ny_now.strftime("%Y-%m-%d %H:%M"),
        "now_ny_time": ny_now.strftime("%H:%M"),
        "today_ny": today_ny(),
        "tomorrow_ny": tomorrow_ny(),
    }


@router.post("/forecasts")
def issue_live_forecast(request: Request, payload: LiveForecastRequest) -> dict:
    """Issue and save an hourly forecast for one route on today or tomorrow (New York time)."""
    store = request.app.state.store
    runtime = request.app.state.runtime
    cache_dir = _runtime_cache_dir(request)

    try:
        forecast = live_forecast.build_live_forecast(
            route=payload.route,
            target_date=payload.target_date,
            route_features=store.model_route_features,
            valid_routes=store.valid_routes,
            cache_dir=cache_dir,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except LiveExternalError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    runtime.save_live_forecast(forecast)
    return forecast


@router.get("/forecasts")
def list_live_forecasts(
    request: Request,
    route: str | None = Query(default=None),
    target_date: str | None = Query(default=None),
) -> dict:
    """Return saved live forecasts filtered optionally by route and target_date."""
    store = request.app.state.store
    if route is not None and route.strip():
        route = route.strip()
        if route not in store.valid_routes:
            raise HTTPException(
                status_code=422,
                detail=f"Route '{route}' not found in the 41 Manhattan study routes.",
            )
    else:
        route = None

    if target_date is not None and target_date.strip():
        t_raw = target_date.strip().lower()
        if t_raw == "today":
            target_date = today_ny()
        elif t_raw == "tomorrow":
            target_date = tomorrow_ny()
        else:
            try:
                target_date = datetime.strptime(target_date.strip(), "%Y-%m-%d").strftime("%Y-%m-%d")
            except ValueError as exc:
                raise HTTPException(
                    status_code=422,
                    detail="target_date must be 'today', 'tomorrow', or YYYY-MM-DD.",
                ) from exc
    else:
        target_date = None

    rows = request.app.state.runtime.list_live_forecasts(route=route, target_date=target_date)
    return {"count": len(rows), "rows": rows}


@router.get("/vehicles")
def get_live_vehicles(
    request: Request,
    route: str = Query(..., min_length=1, description="Manhattan study route code"),
) -> dict:
    """Return current MTA Bus Time vehicles for one route plus scheduled trips this hour."""
    store = request.app.state.store
    cache_dir = _runtime_cache_dir(request)
    route_clean = route.strip()
    if route_clean not in store.valid_routes:
        raise HTTPException(
            status_code=422,
            detail=f"Route '{route_clean}' not found in the 41 Manhattan study routes.",
        )

    try:
        vehicle_data = bustime_client.fetch_vehicles(route_clean, store.valid_routes)
    except LiveNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except LiveExternalError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    ny_now = now_ny()
    ny_today = ny_now.strftime("%Y-%m-%d")
    current_hour = ny_now.hour
    scheduled_trips_running: int | None = None
    schedule_note: str | None = None

    try:
        sched_df, _, _ = gtfs_client.get_schedule_for_date(ny_today, cache_dir=cache_dir)
        row = sched_df[
            (sched_df["route"] == route_clean) & (sched_df["hour"] == current_hour)
        ]
        scheduled_trips_running = int(row["trips_running"].iloc[0]) if not row.empty else 0
    except ScheduleUnavailableError as exc:
        schedule_note = str(exc)
    except LiveExternalError:
        schedule_note = "not available: current timetable could not be loaded"

    return {
        **vehicle_data,
        "ny_date": ny_today,
        "ny_hour": current_hour,
        "scheduled_trips_running": scheduled_trips_running,
        "schedule_note": schedule_note,
        "occupancy_note": "Occupancy labels are MTA-reported where available and do not provide passenger counts.",
    }


@router.post("/score")
def run_live_scoring(request: Request) -> dict:
    """Score saved live forecasts whose target dates have now been published."""
    cache_dir = _runtime_cache_dir(request)
    try:
        return score_published_live_forecasts(request.app.state.runtime, cache_dir=cache_dir)
    except LiveExternalError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/evaluation")
def get_live_evaluation(request: Request) -> dict:
    """Return aggregated live forecast accuracy vs simple baseline and per-route scores."""
    return request.app.state.runtime.get_live_evaluation()
