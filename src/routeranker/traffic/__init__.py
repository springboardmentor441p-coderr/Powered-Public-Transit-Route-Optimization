"""Traffic intelligence, road-segment matching, and observation storage (Milestone 4.2)."""

from routeranker.traffic.matcher import MatchConfidence, RoadSegmentMatch, RoadSegmentMatcher
from routeranker.traffic.service import TrafficCoverageSummary, TrafficService, TrafficStatusSnapshot
from routeranker.traffic.storage import InMemoryTrafficStore, StoredTrafficRecord, TrafficObservationStore

__all__ = [
    "InMemoryTrafficStore",
    "MatchConfidence",
    "RoadSegmentMatch",
    "RoadSegmentMatcher",
    "StoredTrafficRecord",
    "TrafficCoverageSummary",
    "TrafficObservationStore",
    "TrafficService",
    "TrafficStatusSnapshot",
]

