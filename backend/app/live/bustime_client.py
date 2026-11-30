"""MTA Bus Time SIRI Vehicle Monitoring client (one route at a time, 30s cache)."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone

import requests

from backend.app.live.env import (
    FIXTURES_DIR,
    LiveExternalError,
    LiveNotConfiguredError,
    get_bustime_api_key,
    is_fake_mode,
)

BUSTIME_URL = "https://bustime.mta.info/api/siri/vehicle-monitoring.json"
TIMEOUT_SECONDS = 15
CACHE_TTL_SECONDS = 30

_VEHICLE_CACHE: dict[str, tuple[float, dict]] = {}

VALID_OCCUPANCY_LABELS = {
    "full": "full",
    "seatsavailable": "seatsAvailable",
    "standingavailable": "standingAvailable",
}


def clear_vehicle_cache() -> None:
    """Clear in-memory per-route vehicle cache (used in tests)."""
    _VEHICLE_CACHE.clear()


def line_ref_for_route(route: str) -> str:
    """Return MTA SIRI LineRef for a Manhattan bus route (e.g. MTA NYCT_M15+)."""
    return f"MTA NYCT_{route}"


def _normalize_occupancy(raw_occ: object) -> str | None:
    if not raw_occ or not isinstance(raw_occ, str):
        return None
    cleaned = raw_occ.strip()
    return VALID_OCCUPANCY_LABELS.get(cleaned.lower())


def _parse_siri_payload(payload: dict, route: str, fetched_at_wall: float) -> dict:
    siri = payload.get("Siri") or {}
    sd = siri.get("ServiceDelivery") or {}
    response_ts = sd.get("ResponseTimestamp")
    deliveries = sd.get("VehicleMonitoringDelivery") or []
    if isinstance(deliveries, dict):
        deliveries = [deliveries]

    vehicles: list[dict] = []
    for delivery in deliveries:
        err_cond = delivery.get("ErrorCondition")
        if err_cond:
            desc = (
                err_cond.get("Description")
                if isinstance(err_cond, dict)
                else str(err_cond)
            )
            raise LiveExternalError(f"MTA Bus Time reported an error: {desc}")

        activities = delivery.get("VehicleActivity") or []
        if isinstance(activities, dict):
            activities = [activities]

        for act in activities:
            mvj = act.get("MonitoredVehicleJourney") or {}
            loc = mvj.get("VehicleLocation") or {}
            lat = loc.get("Latitude")
            lon = loc.get("Longitude")
            if lat is None or lon is None:
                continue

            raw_vid = str(mvj.get("VehicleRef") or "")
            vehicle_id = raw_vid.replace("MTA NYCT_", "") if raw_vid else "unknown"
            dest = mvj.get("DestinationName")
            if isinstance(dest, list):
                dest = dest[0] if dest else None
            dir_ref = mvj.get("DirectionRef")
            direction = (
                f"{dest}"
                if dest
                else (f"Direction {dir_ref}" if dir_ref is not None else "unknown")
            )
            bearing = mvj.get("Bearing")
            vehicles.append(
                {
                    "vehicle_id": vehicle_id,
                    "route": route,
                    "direction": direction,
                    "direction_ref": str(dir_ref) if dir_ref is not None else None,
                    "latitude": float(lat),
                    "longitude": float(lon),
                    "bearing": float(bearing) if bearing is not None else None,
                    "recorded_at": act.get("RecordedAtTime") or response_ts,
                    "occupancy": _normalize_occupancy(mvj.get("Occupancy")),
                }
            )

    return {
        "status": "ok",
        "configured": True,
        "route": route,
        "line_ref": line_ref_for_route(route),
        "response_timestamp": response_ts,
        "fetched_at_utc": datetime.fromtimestamp(
            fetched_at_wall, tz=timezone.utc
        ).isoformat(timespec="seconds"),
        "updated_seconds_ago": 0,
        "vehicle_count": len(vehicles),
        "vehicles": vehicles,
    }


def fetch_vehicles(
    route: str,
    valid_routes: set[str],
    force_refresh: bool = False,
) -> dict:
    """Fetch current vehicles for one route, cached for 30 seconds."""
    if route not in valid_routes:
        raise ValueError(f"Route '{route}' not found in the 41 Manhattan study routes.")

    if is_fake_mode():
        fixture_path = FIXTURES_DIR / "live_bustime.json"
        payload = json.loads(fixture_path.read_text(encoding="utf-8"))
        parsed = _parse_siri_payload(payload, route, time.time())
        return parsed

    api_key = get_bustime_api_key()
    if not api_key:
        raise LiveNotConfiguredError(
            "MTA Bus Time is not configured. Set MTA_BUSTIME_API_KEY in .env or "
            "$env:MTA_BUSTIME_API_KEY in PowerShell before starting the backend."
        )

    now = time.time()
    cached = _VEHICLE_CACHE.get(route)
    if not force_refresh and cached is not None:
        cached_ts, cached_payload = cached
        age = now - cached_ts
        if age < CACHE_TTL_SECONDS:
            return {**cached_payload, "updated_seconds_ago": int(round(age))}

    params = {
        "key": api_key,
        "version": "2",
        "LineRef": line_ref_for_route(route),
    }
    try:
        resp = requests.get(BUSTIME_URL, params=params, timeout=TIMEOUT_SECONDS)
        if resp.status_code in (401, 403):
            raise LiveExternalError(
                "MTA Bus Time rejected the configured API key (HTTP "
                f"{resp.status_code}). Check MTA_BUSTIME_API_KEY on the server."
            )
        resp.raise_for_status()
        payload = resp.json()
    except LiveExternalError:
        raise
    except (requests.RequestException, ValueError) as exc:
        # Never expose request URLs or query parameters that contain api_key.
        raise LiveExternalError(
            f"Unable to reach MTA Bus Time right now ({type(exc).__name__})."
        ) from None

    parsed = _parse_siri_payload(payload, route, now)
    _VEHICLE_CACHE[route] = (now, parsed)
    return parsed
