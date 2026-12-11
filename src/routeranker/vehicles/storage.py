"""Storage abstraction and in-memory development store for vehicle state and history."""

from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from routeranker.ingestion.schemas import DataMode, VehiclePosition
from routeranker.vehicles.association import NextStopResult, RouteAssociationResult
from routeranker.vehicles.matcher import VehicleMatchStatus, VehicleRoadMatch


@dataclass(frozen=True)
class StoredVehicleRecord:
    """Persisted vehicle observation with road match, route association, and progression."""

    record_id: str
    position: VehiclePosition
    road_match: VehicleRoadMatch
    route_association: RouteAssociationResult
    next_stop: NextStopResult
    stored_at_utc: datetime


class VehicleStateStore(ABC):
    """Database-agnostic interface (future PostgreSQL/PostGIS/TimescaleDB target)."""

    @abstractmethod
    def save_position(
        self,
        position: VehiclePosition,
        road_match: VehicleRoadMatch,
        route_association: RouteAssociationResult,
        next_stop: NextStopResult,
    ) -> Tuple[StoredVehicleRecord, bool]:
        """Store a vehicle observation, returning `(record, is_duplicate)`."""

    @abstractmethod
    def get_latest(self, vehicle_id: str) -> Optional[StoredVehicleRecord]:
        """Return the latest observation for a vehicle."""

    @abstractmethod
    def list_latest(
        self,
        route_id: Optional[str] = None,
        trip_id: Optional[str] = None,
        vehicle_id: Optional[str] = None,
        data_mode: Optional[DataMode] = None,
        matching_status: Optional[VehicleMatchStatus] = None,
    ) -> List[StoredVehicleRecord]:
        """List latest positions per vehicle matching optional filters."""

    @abstractmethod
    def get_history(self, vehicle_id: str) -> List[StoredVehicleRecord]:
        """Return historical observations for a vehicle ordered newest-first."""

    @abstractmethod
    def prune_expired(self, now_utc: Optional[datetime] = None) -> int:
        """Delete expired history records per retention policy."""


class InMemoryVehicleStore(VehicleStateStore):
    """Development/testing in-memory vehicle store handling duplicates and out-of-order timestamps."""

    def __init__(self, retention_hours: int = 24) -> None:
        self.retention_hours = retention_hours
        self._latest: Dict[str, StoredVehicleRecord] = {}
        self._history: Dict[str, List[StoredVehicleRecord]] = defaultdict(list)
        self._dedup: set[Tuple[str, str, str]] = set()
        self._seq = 0

    def save_position(
        self,
        position: VehiclePosition,
        road_match: VehicleRoadMatch,
        route_association: RouteAssociationResult,
        next_stop: NextStopResult,
    ) -> Tuple[StoredVehicleRecord, bool]:
        dkey = (position.source_provider, position.vehicle_id, position.observed_at_utc.isoformat())
        if dkey in self._dedup:
            existing = next(
                r for r in self._history[position.vehicle_id] if r.position.observed_at_utc == position.observed_at_utc
            )
            return existing, True

        self._seq += 1
        rec = StoredVehicleRecord(
            record_id=f"vp_{self._seq}",
            position=position,
            road_match=road_match,
            route_association=route_association,
            next_stop=next_stop,
            stored_at_utc=datetime.now(timezone.utc),
        )
        self._dedup.add(dkey)
        self._history[position.vehicle_id].append(rec)
        self._history[position.vehicle_id].sort(key=lambda r: r.position.observed_at_utc)

        curr = self._latest.get(position.vehicle_id)
        if curr is None or position.observed_at_utc >= curr.position.observed_at_utc:
            self._latest[position.vehicle_id] = rec
        return rec, False

    def get_latest(self, vehicle_id: str) -> Optional[StoredVehicleRecord]:
        return self._latest.get(vehicle_id)

    def list_latest(
        self,
        route_id: Optional[str] = None,
        trip_id: Optional[str] = None,
        vehicle_id: Optional[str] = None,
        data_mode: Optional[DataMode] = None,
        matching_status: Optional[VehicleMatchStatus] = None,
    ) -> List[StoredVehicleRecord]:
        items = list(self._latest.values())
        if vehicle_id is not None:
            items = [r for r in items if r.position.vehicle_id == vehicle_id]
        if route_id is not None:
            items = [r for r in items if r.position.route_id == route_id]
        if trip_id is not None:
            items = [r for r in items if r.position.trip_id == trip_id]
        if data_mode is not None:
            items = [r for r in items if r.position.data_mode == data_mode]
        if matching_status is not None:
            items = [r for r in items if r.road_match.status == matching_status]
        items.sort(key=lambda r: r.position.observed_at_utc, reverse=True)
        return items

    def get_history(self, vehicle_id: str) -> List[StoredVehicleRecord]:
        return list(reversed(self._history.get(vehicle_id, [])))

    def prune_expired(self, now_utc: Optional[datetime] = None) -> int:
        now = now_utc or datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=self.retention_hours)
        removed = 0
        for vid in list(self._history.keys()):
            kept: List[StoredVehicleRecord] = []
            for r in self._history[vid]:
                if r.position.observed_at_utc < cutoff:
                    removed += 1
                    self._dedup.discard(
                        (r.position.source_provider, r.position.vehicle_id, r.position.observed_at_utc.isoformat())
                    )
                else:
                    kept.append(r)
            if kept:
                self._history[vid] = kept
                self._latest[vid] = kept[-1]
            else:
                self._history.pop(vid, None)
                self._latest.pop(vid, None)
        return removed

