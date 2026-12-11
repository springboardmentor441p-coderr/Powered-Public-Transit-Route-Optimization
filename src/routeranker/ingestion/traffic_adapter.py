"""TomTom Traffic Flow Segment API adapter behind TrafficProviderAdapter."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from pydantic import ValidationError

from routeranker.ingestion.interfaces import AdapterResult, TrafficProviderAdapter
from routeranker.ingestion.schemas import (
    DataMode,
    ProviderStatus,
    QualityFlag,
    TrafficObservation,
)


def _validate_lat_lon(latitude: float, longitude: float) -> None:
    if not (-90.0 <= latitude <= 90.0) or not (-180.0 <= longitude <= 180.0):
        raise ValueError(f"Invalid WGS84 coordinates: ({latitude}, {longitude}).")


class TomTomFlowTrafficAdapter(TrafficProviderAdapter):
    """TomTom Traffic Flow Segment Data v4 adapter.

    Limitations:
    - Each request returns flow for a single road segment nearest to `(latitude, longitude)`
      at the configured zoom level; it does not represent city-wide Bengaluru traffic.
    - Returns `ProviderStatus.DISABLED` and `DataMode.UNAVAILABLE` when `api_key` is absent.
    """

    provider_name = "tomtom_flow_v4"

    def __init__(
        self,
        api_key: Optional[str],
        base_url: str = "https://api.tomtom.com/traffic/services/4/flowSegmentData",
        style: str = "absolute",
        zoom: int = 12,
        timeout_sec: float = 10.0,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key and api_key.strip() else None
        self.base_url = base_url.rstrip("/")
        self.style = style
        self.zoom = zoom
        self.timeout_sec = timeout_sec
        self._client = client

    async def fetch_traffic(self, latitude: float, longitude: float) -> AdapterResult[TrafficObservation]:
        fetched_at = datetime.now(timezone.utc)
        if not self._api_key:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.DISABLED,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                observations=[],
                message="TomTom Traffic is disabled because TOMTOM_API_KEY is not configured.",
            )

        try:
            _validate_lat_lon(latitude, longitude)
        except ValueError as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=str(exc),
            )

        url = f"{self.base_url}/{self.style}/{self.zoom}/json"
        params = {
            "key": self._api_key,
            "point": f"{latitude},{longitude}",
            "unit": "KMPH",
        }

        try:
            if self._client is not None:
                resp = await self._client.get(url, params=params, timeout=self.timeout_sec)
            else:
                async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                    resp = await client.get(url, params=params)
            resp.raise_for_status()
            payload: Dict[str, Any] = resp.json()
        except httpx.TimeoutException:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.UNAVAILABLE,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"TomTom Traffic request timed out after {self.timeout_sec}s.",
            )
        except httpx.HTTPStatusError as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"TomTom Traffic HTTP error: {exc.response.status_code}.",
            )
        except (httpx.RequestError, ValueError) as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"TomTom Traffic request/JSON failure: {type(exc).__name__}.",
            )

        seg = payload.get("flowSegmentData") if isinstance(payload, dict) else None
        if not isinstance(seg, dict):
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message="TomTom response missing 'flowSegmentData' object.",
            )

        try:
            curr_speed = float(seg["currentSpeed"])
            free_speed_raw = seg.get("freeFlowSpeed")
            free_speed = float(free_speed_raw) if free_speed_raw is not None else None
            curr_tt_raw = seg.get("currentTravelTime")
            free_tt_raw = seg.get("freeFlowTravelTime")
            curr_tt = float(curr_tt_raw) if curr_tt_raw is not None else None
            free_tt = float(free_tt_raw) if free_tt_raw is not None else None

            # Do not fabricate confidence if absent
            conf_raw = seg.get("confidence")
            conf = float(conf_raw) if conf_raw is not None else None

            congestion_ratio: Optional[float] = None
            if free_speed is not None and free_speed > 0.0:
                congestion_ratio = round(max(0.0, min(1.0, 1.0 - (curr_speed / free_speed))), 4)

            coords_list: Optional[List[List[float]]] = None
            raw_coords = (seg.get("coordinates") or {}).get("coordinate")
            if isinstance(raw_coords, list) and raw_coords:
                coords_list = [
                    [float(pt["longitude"]), float(pt["latitude"])]
                    for pt in raw_coords
                    if isinstance(pt, dict) and "latitude" in pt and "longitude" in pt
                ] or None

            obs = TrafficObservation(
                observed_at_utc=fetched_at,
                received_at_utc=fetched_at,
                source_provider=self.provider_name,
                data_mode=DataMode.LIVE,
                quality_flag=QualityFlag.VALID,
                latitude=latitude,
                longitude=longitude,
                current_speed_kmh=curr_speed,
                free_flow_speed_kmh=free_speed,
                current_travel_time_sec=curr_tt,
                free_flow_travel_time_sec=free_tt,
                congestion_ratio=congestion_ratio,
                confidence_score=conf,
                road_closure=seg.get("roadClosure"),
                segment_coordinates=coords_list,
            )
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"TomTom payload validation error: {exc}",
            )

        return AdapterResult(
            provider_name=self.provider_name,
            status=ProviderStatus.OK,
            data_mode=DataMode.LIVE,
            fetched_at_utc=fetched_at,
            observations=[obs],
        )

