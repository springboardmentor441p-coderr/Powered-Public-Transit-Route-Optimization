"""Real-time vehicle tracking, road matching, and route/stop progression (Milestone 4.5)."""

from routeranker.vehicles.association import (
    NextStopResult,
    RouteAssociationResult,
    RouteAssociationStatus,
    RouteStopAssociator,
)
from routeranker.vehicles.matcher import VehicleMatchStatus, VehicleRoadMatch, VehicleRoadMatcher
from routeranker.vehicles.service import VehicleTrackingService, VehicleTrackingStatus
from routeranker.vehicles.storage import InMemoryVehicleStore, StoredVehicleRecord, VehicleStateStore

__all__ = [
    "InMemoryVehicleStore",
    "NextStopResult",
    "RouteAssociationResult",
    "RouteAssociationStatus",
    "RouteStopAssociator",
    "StoredVehicleRecord",
    "VehicleMatchStatus",
    "VehicleRoadMatch",
    "VehicleRoadMatcher",
    "VehicleStateStore",
    "VehicleTrackingService",
    "VehicleTrackingStatus",
]

