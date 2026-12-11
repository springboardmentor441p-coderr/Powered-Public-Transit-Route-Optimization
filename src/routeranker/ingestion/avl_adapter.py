"""Provider-agnostic AVL / GTFS-Realtime VehiclePositions adapters (Milestone 4.5)."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from pydantic import ValidationError

from routeranker.ingestion.interfaces import AVLProviderAdapter, AdapterResult
from routeranker.ingestion.schemas import (
    DataMode,
    ProviderStatus,
    QualityFlag,
    VehiclePosition,
)


def _parse_epoch_or_iso(raw: Any, fallback: datetime) -> datetime:
    if raw is None or raw == "":
        return fallback
    if isinstance(raw, (int, float)):
        return datetime.fromtimestamp(float(raw), tz=timezone.utc)
    if isinstance(raw, str):
        s = raw.strip()
        if s.isdigit():
            return datetime.fromtimestamp(float(s), tz=timezone.utc)
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            raise ValueError("Timestamp must be timezone-aware.")
        return dt.astimezone(timezone.utc)
    raise ValueError(f"Unsupported timestamp value: {raw!r}")


class GtfsRtVehiclePositionsAdapter(AVLProviderAdapter):
    """GTFS-Realtime VehiclePositions adapter (supports JSON FeedMessage and optional protobuf)."""

    provider_name = "bmtc_gtfs_rt"

    def __init__(
        self,
        feed_url: Optional[str],
        api_key: Optional[str] = None,
        timeout_sec: float = 10.0,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.feed_url = feed_url.strip() if feed_url and feed_url.strip() else None
        self._api_key = api_key.strip() if api_key and api_key.strip() else None
        self.timeout_sec = timeout_sec
        self._client = client

    async def fetch_vehicle_positions(
        self, route_id: Optional[str] = None
    ) -> AdapterResult[VehiclePosition]:
        fetched_at = datetime.now(timezone.utc)
        if not self.feed_url:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.DISABLED,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                observations=[],
                message="LIVE BUS TRACKING UNAVAILABLE — AUTHORIZED BMTC AVL/GPS FEED REQUIRED",
            )

        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        try:
            if self._client is not None:
                resp = await self._client.get(self.feed_url, headers=headers, timeout=self.timeout_sec)
            else:
                async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                    resp = await client.get(self.feed_url, headers=headers)
            resp.raise_for_status()
        except httpx.TimeoutException:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.UNAVAILABLE,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"GTFS-RT request timed out after {self.timeout_sec}s.",
            )
        except httpx.HTTPStatusError as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"GTFS-RT HTTP error: {exc.response.status_code}.",
            )
        except httpx.RequestError as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"GTFS-RT request failure: {type(exc).__name__}.",
            )

        content_type = resp.headers.get("content-type", "").lower()
        entities: List[Dict[str, Any]] = []
        if "json" in content_type or resp.text.lstrip().startswith("{"):
            try:
                payload = resp.json()
                entities = payload.get("entity") or []
                if not isinstance(entities, list):
                    raise ValueError("'entity' must be a list.")
            except Exception as exc:
                return AdapterResult(
                    provider_name=self.provider_name,
                    status=ProviderStatus.ERROR,
                    data_mode=DataMode.UNAVAILABLE,
                    fetched_at_utc=fetched_at,
                    message=f"GTFS-RT JSON parse error: {exc}",
                )
        else:
            try:
                from google.transit import gtfs_realtime_pb2  # type: ignore

                feed = gtfs_realtime_pb2.FeedMessage()
                feed.ParseFromString(resp.content)
                for ent in feed.entity:
                    if not ent.HasField("vehicle"):
                        continue
                    v = ent.vehicle
                    entities.append(
                        {
                            "id": ent.id,
                            "vehicle": {
                                "vehicle": {"id": v.vehicle.id},
                                "trip": {
                                    "route_id": v.trip.route_id or None,
                                    "trip_id": v.trip.trip_id or None,
                                    "direction_id": v.trip.direction_id if v.trip.HasField("direction_id") else None,
                                },
                                "position": {
                                    "latitude": v.position.latitude,
                                    "longitude": v.position.longitude,
                                    "bearing": v.position.bearing if v.position.HasField("bearing") else None,
                                    "speed": v.position.speed if v.position.HasField("speed") else None,
                                },
                                "timestamp": v.timestamp if v.HasField("timestamp") else None,
                                "occupancy_status": str(v.occupancy_status) if v.HasField("occupancy_status") else None,
                            },
                        }
                    )
            except ImportError:
                return AdapterResult(
                    provider_name=self.provider_name,
                    status=ProviderStatus.ERROR,
                    data_mode=DataMode.UNAVAILABLE,
                    fetched_at_utc=fetched_at,
                    message="Binary GTFS-RT protobuf requires 'gtfs-realtime-bindings' package.",
                )
            except Exception as exc:
                return AdapterResult(
                    provider_name=self.provider_name,
                    status=ProviderStatus.ERROR,
                    data_mode=DataMode.UNAVAILABLE,
                    fetched_at_utc=fetched_at,
                    message=f"GTFS-RT protobuf parse error: {type(exc).__name__}.",
                )

        observations: List[VehiclePosition] = []
        for ent in entities:
            if not isinstance(ent, dict):
                continue
            veh = ent.get("vehicle") or {}
            pos = veh.get("position") or {}
            trip = veh.get("trip") or {}
            vmeta = veh.get("vehicle") or {}
            vid = str(vmeta.get("id") or ent.get("id") or "").strip()
            rid = str(trip["route_id"]).strip() if trip.get("route_id") else None
            if route_id is not None and rid != route_id:
                continue
            try:
                obs_ts = _parse_epoch_or_iso(veh.get("timestamp"), fetched_at)
                vp = VehiclePosition(
                    observed_at_utc=obs_ts,
                    provider_timestamp_utc=obs_ts,
                    received_at_utc=fetched_at,
                    source_provider=self.provider_name,
                    data_mode=DataMode.LIVE,
                    quality_flag=QualityFlag.VALID,
                    source_record_id=str(ent.get("id") or "") or None,
                    vehicle_id=vid,
                    route_id=rid,
                    trip_id=str(trip["trip_id"]).strip() if trip.get("trip_id") else None,
                    direction_id=trip.get("direction_id"),
                    latitude=float(pos["latitude"]),
                    longitude=float(pos["longitude"]),
                    bearing_deg=float(pos["bearing"]) if pos.get("bearing") is not None else None,
                    speed_mps=float(pos["speed"]) if pos.get("speed") is not None else None,
                    occupancy_status=veh.get("occupancy_status"),
                )
                observations.append(vp)
            except (KeyError, TypeError, ValueError, ValidationError):
                # Do not silently convert invalid coordinates/timestamps into valid positions
                continue

        return AdapterResult(
            provider_name=self.provider_name,
            status=ProviderStatus.OK,
            data_mode=DataMode.LIVE,
            fetched_at_utc=fetched_at,
            observations=observations,
        )


class AuthorizedBmtcAvlAdapter(AVLProviderAdapter):
    """Adapter for an authorized institutional BMTC REST AVL API (disabled without URL + key)."""

    provider_name = "bmtc_avl_api"

    def __init__(
        self,
        base_url: Optional[str],
        api_key: Optional[str],
        timeout_sec: float = 10.0,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.base_url = base_url.strip().rstrip("/") if base_url and base_url.strip() else None
        self._api_key = api_key.strip() if api_key and api_key.strip() else None
        self.timeout_sec = timeout_sec
        self._client = client

    async def fetch_vehicle_positions(
        self, route_id: Optional[str] = None
    ) -> AdapterResult[VehiclePosition]:
        fetched_at = datetime.now(timezone.utc)
        if not self.base_url or not self._api_key:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.DISABLED,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                observations=[],
                message="LIVE BUS TRACKING UNAVAILABLE — AUTHORIZED BMTC AVL/GPS FEED REQUIRED",
            )

        url = f"{self.base_url}/vehicles"
        params = {"route_id": route_id} if route_id else {}
        headers = {"X-API-Key": self._api_key}
        try:
            if self._client is not None:
                resp = await self._client.get(url, params=params, headers=headers, timeout=self.timeout_sec)
            else:
                async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                    resp = await client.get(url, params=params, headers=headers)
            resp.raise_for_status()
            payload = resp.json()
        except httpx.TimeoutException:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.UNAVAILABLE,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"BMTC AVL request timed out after {self.timeout_sec}s.",
            )
        except httpx.HTTPStatusError as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"BMTC AVL HTTP error: {exc.response.status_code}.",
            )
        except (httpx.RequestError, ValueError) as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"BMTC AVL request/JSON failure: {type(exc).__name__}.",
            )

        rows = payload.get("vehicles") if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message="BMTC AVL response missing vehicle list.",
            )

        observations: List[VehiclePosition] = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            try:
                obs_ts = _parse_epoch_or_iso(item.get("observed_at_utc"), fetched_at)
                vp = VehiclePosition(
                    observed_at_utc=obs_ts,
                    provider_timestamp_utc=obs_ts,
                    received_at_utc=fetched_at,
                    source_provider=self.provider_name,
                    data_mode=DataMode.LIVE,
                    quality_flag=QualityFlag.VALID,
                    vehicle_id=str(item["vehicle_id"]).strip(),
                    route_id=str(item["route_id"]).strip() if item.get("route_id") else None,
                    trip_id=str(item["trip_id"]).strip() if item.get("trip_id") else None,
                    direction_id=item.get("direction_id"),
                    latitude=float(item["latitude"]),
                    longitude=float(item["longitude"]),
                    bearing_deg=float(item["bearing_deg"]) if item.get("bearing_deg") is not None else None,
                    speed_mps=float(item["speed_mps"]) if item.get("speed_mps") is not None else None,
                    occupancy_status=item.get("occupancy_status"),
                    gps_accuracy_m=float(item["gps_accuracy_m"]) if item.get("gps_accuracy_m") is not None else None,
                )
                observations.append(vp)
            except (KeyError, TypeError, ValueError, ValidationError):
                continue

        return AdapterResult(
            provider_name=self.provider_name,
            status=ProviderStatus.OK,
            data_mode=DataMode.LIVE,
            fetched_at_utc=fetched_at,
            observations=observations,
        )

