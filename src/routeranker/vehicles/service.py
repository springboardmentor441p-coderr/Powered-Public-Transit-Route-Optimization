"""Vehicle tracking service coordinating AVL polling, matching, progression, and GeoJSON."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from routeranker.ingestion.interfaces import AVLProviderAdapter, DisabledAVLAdapter
from routeranker.ingestion.schemas import DataMode, ProviderStatus, QualityFlag, VehiclePosition
from routeranker.vehicles.association import RouteStopAssociator
from routeranker.vehicles.matcher import VehicleMatchStatus, VehicleRoadMatcher
from routeranker.vehicles.storage import InMemoryVehicleStore, StoredVehicleRecord, VehicleStateStore


@dataclass(frozen=True)
class VehicleTrackingStatus:
    """Provider health and fleet freshness overview."""

    provider: str
    provider_status: ProviderStatus
    connected: bool
    data_mode: DataMode
    last_poll_utc: Optional[datetime]
    total_observed_vehicles: int
    fresh_vehicles: int
    stale_vehicles: int
    matched_vehicles: int
    unmatched_vehicles: int
    polling_active: bool
    poll_interval_sec: int
    freshness_ttl_sec: int
    error_message: Optional[str] = None


class VehicleTrackingService:
    """Provider-independent bus tracking and progression service."""

    def __init__(
        self,
        adapter: Optional[AVLProviderAdapter] = None,
        matcher: Optional[VehicleRoadMatcher] = None,
        associator: Optional[RouteStopAssociator] = None,
        store: Optional[VehicleStateStore] = None,
        freshness_ttl_sec: int = 120,
        poll_interval_sec: int = 30,
    ) -> None:
        self.adapter: AVLProviderAdapter = adapter or DisabledAVLAdapter()
        self.matcher: VehicleRoadMatcher = matcher or VehicleRoadMatcher(
            graph=None, freshness_ttl_sec=freshness_ttl_sec
        )
        self.associator: RouteStopAssociator = associator or RouteStopAssociator(
            freshness_ttl_sec=freshness_ttl_sec
        )
        self.store: VehicleStateStore = store or InMemoryVehicleStore()
        self.freshness_ttl_sec = freshness_ttl_sec
        self.poll_interval_sec = poll_interval_sec

        self._last_status: ProviderStatus = (
            ProviderStatus.DISABLED
            if isinstance(self.adapter, DisabledAVLAdapter)
            else ProviderStatus.UNAVAILABLE
        )
        self._last_error: Optional[str] = (
            "LIVE BUS TRACKING UNAVAILABLE — AUTHORIZED BMTC AVL/GPS FEED REQUIRED"
            if isinstance(self.adapter, DisabledAVLAdapter)
            else None
        )
        self._last_poll_utc: Optional[datetime] = None
        self._poll_task: Optional[asyncio.Task[None]] = None

    def _apply_freshness(
        self, pos: VehiclePosition, now_utc: Optional[datetime] = None
    ) -> VehiclePosition:
        now = now_utc or datetime.now(timezone.utc)
        age = (now - pos.observed_at_utc).total_seconds()
        if pos.data_mode == DataMode.LIVE and age > self.freshness_ttl_sec:
            return pos.model_copy(update={"quality_flag": QualityFlag.STALE})
        return pos

    def ingest_positions(
        self,
        positions: List[VehiclePosition],
        now_utc: Optional[datetime] = None,
    ) -> List[StoredVehicleRecord]:
        now = now_utc or datetime.now(timezone.utc)
        stored: List[StoredVehicleRecord] = []
        for raw_pos in positions:
            pos = self._apply_freshness(raw_pos, now_utc=now)
            prior = self.store.get_latest(pos.vehicle_id)
            prior_idx = prior.next_stop.current_stop_index if prior else None

            road_match = self.matcher.match(pos, now_utc=now)
            assoc, nxt = self.associator.associate_and_progress(
                pos, prior_stop_index=prior_idx, now_utc=now
            )
            rec, _dup = self.store.save_position(pos, road_match, assoc, nxt)
            stored.append(rec)

        if positions:
            self._last_status = ProviderStatus.OK
            self._last_error = None
            self._last_poll_utc = now
        return stored

    async def poll_once(self, route_id: Optional[str] = None) -> List[StoredVehicleRecord]:
        res = await self.adapter.fetch_vehicle_positions(route_id=route_id)
        self._last_status = res.status
        self._last_error = res.message
        self._last_poll_utc = res.fetched_at_utc
        if res.status != ProviderStatus.OK or not res.observations:
            return []
        return self.ingest_positions(res.observations, now_utc=res.fetched_at_utc)

    async def start_polling(self) -> None:
        if self._poll_task is not None and not self._poll_task.done():
            return
        if isinstance(self.adapter, DisabledAVLAdapter):
            return

        async def _loop() -> None:
            while True:
                await self.poll_once()
                await asyncio.sleep(self.poll_interval_sec)

        self._poll_task = asyncio.create_task(_loop())

    async def stop_polling(self) -> None:
        if self._poll_task is not None and not self._poll_task.done():
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
        self._poll_task = None

    def get_status(self, now_utc: Optional[datetime] = None) -> VehicleTrackingStatus:
        now = now_utc or datetime.now(timezone.utc)
        latest = self.store.list_latest()
        fresh = sum(
            1
            for r in latest
            if (now - r.position.observed_at_utc).total_seconds() <= self.freshness_ttl_sec
        )
        stale = len(latest) - fresh
        matched = sum(1 for r in latest if r.road_match.status == VehicleMatchStatus.MATCHED)
        unmatched = len(latest) - matched

        if self._last_status == ProviderStatus.DISABLED:
            mode = DataMode.UNAVAILABLE
        elif self._last_status == ProviderStatus.OK and fresh > 0:
            mode = DataMode.LIVE
        elif latest:
            mode = DataMode.HISTORICAL
        else:
            mode = DataMode.UNAVAILABLE

        return VehicleTrackingStatus(
            provider=self.adapter.provider_name,
            provider_status=self._last_status,
            connected=self._last_status == ProviderStatus.OK,
            data_mode=mode,
            last_poll_utc=self._last_poll_utc,
            total_observed_vehicles=len(latest),
            fresh_vehicles=fresh,
            stale_vehicles=stale,
            matched_vehicles=matched,
            unmatched_vehicles=unmatched,
            polling_active=self._poll_task is not None and not self._poll_task.done(),
            poll_interval_sec=self.poll_interval_sec,
            freshness_ttl_sec=self.freshness_ttl_sec,
            error_message=self._last_error,
        )

    def to_geojson(
        self,
        route_id: Optional[str] = None,
        now_utc: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        now = now_utc or datetime.now(timezone.utc)
        records = self.store.list_latest(route_id=route_id)
        features = []
        for r in records:
            p = self._apply_freshness(r.position, now_utc=now)
            features.append(
                {
                    "type": "Feature",
                    "id": p.vehicle_id,
                    "geometry": {
                        "type": "Point",
                        "coordinates": [p.longitude, p.latitude],  # WGS84 [lon, lat]
                    },
                    "properties": {
                        "vehicle_id": p.vehicle_id,
                        "route_id": p.route_id,
                        "trip_id": p.trip_id,
                        "bearing_deg": p.bearing_deg,
                        "speed_mps": p.speed_mps,
                        "observed_at_utc": p.observed_at_utc.isoformat(),
                        "data_mode": p.data_mode.value,
                        "quality_flag": p.quality_flag.value,
                        "matching_status": r.road_match.status.value,
                        "next_stop_id": r.next_stop.next_stop_id,
                    },
                }
            )
        return {
            "type": "FeatureCollection",
            "features": features,
            "metadata": {
                "crs": "WGS84",
                "provider": self.adapter.provider_name,
                "provider_status": self._last_status.value,
            },
        }

