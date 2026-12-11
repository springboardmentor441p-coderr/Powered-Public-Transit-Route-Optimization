"""Immutable network-level scenario models, baseline fingerprinting, and constraints (Milestone 4.7.1)."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any, Dict, List, Mapping, Optional

from routeranker.optimization.predictive_evaluator import DirectedEdgeSpec
from routeranker.optimization.profiles import OptimizationProfile


class ScenarioOperationType(str, Enum):
    """Explicit auditable network modification operations."""

    ADD_ROUTE = "ADD_ROUTE"
    REMOVE_ROUTE = "REMOVE_ROUTE"
    REPLACE_ROUTE = "REPLACE_ROUTE"
    MODIFY_ROUTE = "MODIFY_ROUTE"


class ScenarioStatus(str, Enum):
    """Lifecycle and validation status of a network-level scenario."""

    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    EVALUATED = "EVALUATED"
    REJECTED = "REJECTED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


@dataclass(frozen=True)
class NetworkRouteSpec:
    """Immutable route-pattern representation for baseline and scenario networks."""

    route_id: str
    pattern_id: str
    route_short_name: str
    ordered_stop_ids: List[str]
    ordered_nodes: List[int]
    edges: List[DirectedEdgeSpec]
    distance_m: float
    scheduled_trips_per_day: float = 0.0
    is_complete_topology: bool = True
    terminal_verified: bool = True
    restriction_compliant: bool = True
    shape_deviation_m: float = 0.0
    detour_ratio_vs_baseline: float = 1.0


@dataclass(frozen=True)
class NetworkScenarioOperation:
    """Single explicit network modification operation."""

    operation_id: str
    operation_type: ScenarioOperationType
    target_route_id: str
    target_pattern_id: Optional[str] = None
    replacement_route: Optional[NetworkRouteSpec] = None
    modified_fields: Optional[Dict[str, Any]] = None
    reason: str = ""


@dataclass(frozen=True)
class NetworkScenarioConstraints:
    """Configurable hard constraints for network-level scenario validation."""

    max_detour_ratio: float = 1.50
    min_stop_coverage_ratio: float = 0.0
    max_route_overlap_ratio: float = 1.0
    min_connectivity_ratio: float = 0.0
    min_geometry_quality_ratio: float = 0.0
    require_turn_restriction_compliance: bool = True
    require_terminal_access: bool = True


def compute_baseline_fingerprint(baseline_routes: Mapping[str, NetworkRouteSpec]) -> str:
    """Compute deterministic SHA-256 fingerprint of baseline route content."""
    canonical = []
    for rid in sorted(baseline_routes.keys()):
        r = baseline_routes[rid]
        canonical.append(
            {
                "route_id": r.route_id,
                "pattern_id": r.pattern_id,
                "route_short_name": r.route_short_name,
                "ordered_stop_ids": list(r.ordered_stop_ids),
                "ordered_nodes": list(r.ordered_nodes),
                "edges": [
                    {
                        "u": e.u,
                        "v": e.v,
                        "key": e.key,
                        "length_m": round(float(e.length_m), 4),
                        "bus_accessible": bool(e.bus_accessible),
                    }
                    for e in r.edges
                ],
                "distance_m": round(float(r.distance_m), 4),
                "scheduled_trips_per_day": round(float(r.scheduled_trips_per_day), 4),
                "is_complete_topology": bool(r.is_complete_topology),
                "terminal_verified": bool(r.terminal_verified),
                "restriction_compliant": bool(r.restriction_compliant),
            }
        )
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass
class NetworkScenario:
    """Complete auditable network-level scenario definition."""

    scenario_id: str
    scenario_name: str
    description: str
    baseline_version: str
    baseline_fingerprint: str = ""
    profile: OptimizationProfile = OptimizationProfile.BALANCED
    operations: List[NetworkScenarioOperation] = field(default_factory=list)
    constraints: NetworkScenarioConstraints = field(default_factory=NetworkScenarioConstraints)
    status: ScenarioStatus = ScenarioStatus.DRAFT
    evidence_quality: str = "SCHEDULE_AND_TOPOLOGY_DERIVED"
    created_at_utc: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    warnings: List[str] = field(default_factory=list)
    limitations: List[str] = field(
        default_factory=lambda: [
            "Metrics are derived from static GTFS schedules and OSM road topology, not observed operations.",
            "Scheduled trips and schedule-derived VKT do not represent actual operated vehicle movement.",
        ]
    )
    metadata: Dict[str, str] = field(default_factory=dict)
