"""Read-only vehicle-to-road-network matching reusing the directed MultiDiGraph."""

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import math
from typing import List, Optional, Tuple

import networkx as nx

from routeranker.ingestion.schemas import VehiclePosition
from routeranker.traffic.matcher import _angular_diff_deg, _bearing_deg, _point_to_segment_distance_m


class VehicleMatchStatus(str, Enum):
    """Explicit outcome of matching a GPS vehicle position to the physical road graph."""

    MATCHED = "MATCHED"
    AMBIGUOUS = "AMBIGUOUS"
    UNMATCHED = "UNMATCHED"
    INVALID_POSITION = "INVALID_POSITION"
    STALE_POSITION = "STALE_POSITION"


@dataclass(frozen=True)
class VehicleRoadMatch:
    """Result of matching a vehicle coordinate/bearing onto a bus-accessible road edge."""

    status: VehicleMatchStatus
    segment_id: Optional[str]
    u_node_id: Optional[int]
    v_node_id: Optional[int]
    edge_key: Optional[int]
    osm_way_id: Optional[int]
    distance_to_edge_m: Optional[float]
    bearing_diff_deg: Optional[float]
    candidate_count: int
    reason: Optional[str] = None


class VehicleRoadMatcher:
    """Read-only matcher associating vehicle GPS coordinates with bus-accessible directed edges."""

    def __init__(
        self,
        graph: Optional[nx.MultiDiGraph] = None,
        max_match_distance_m: float = 40.0,
        max_bearing_diff_deg: float = 45.0,
        ambiguity_distance_delta_m: float = 12.0,
        freshness_ttl_sec: int = 120,
    ) -> None:
        self.graph = graph
        self.max_match_distance_m = max_match_distance_m
        self.max_bearing_diff_deg = max_bearing_diff_deg
        self.ambiguity_distance_delta_m = ambiguity_distance_delta_m
        self.freshness_ttl_sec = freshness_ttl_sec

    def match(
        self,
        position: VehiclePosition,
        now_utc: Optional[datetime] = None,
    ) -> VehicleRoadMatch:
        if not (-90.0 <= position.latitude <= 90.0) or not (-180.0 <= position.longitude <= 180.0):
            return VehicleRoadMatch(
                status=VehicleMatchStatus.INVALID_POSITION,
                segment_id=None,
                u_node_id=None,
                v_node_id=None,
                edge_key=None,
                osm_way_id=None,
                distance_to_edge_m=None,
                bearing_diff_deg=None,
                candidate_count=0,
                reason="Coordinates out of WGS84 bounds.",
            )

        now = now_utc or datetime.now(timezone.utc)
        age_sec = (now - position.observed_at_utc).total_seconds()
        if age_sec > self.freshness_ttl_sec:
            return VehicleRoadMatch(
                status=VehicleMatchStatus.STALE_POSITION,
                segment_id=None,
                u_node_id=None,
                v_node_id=None,
                edge_key=None,
                osm_way_id=None,
                distance_to_edge_m=None,
                bearing_diff_deg=None,
                candidate_count=0,
                reason=f"Position age ({int(age_sec)}s) exceeds freshness TTL ({self.freshness_ttl_sec}s).",
            )

        if self.graph is None:
            return VehicleRoadMatch(
                status=VehicleMatchStatus.UNMATCHED,
                segment_id=None,
                u_node_id=None,
                v_node_id=None,
                edge_key=None,
                osm_way_id=None,
                distance_to_edge_m=None,
                bearing_diff_deg=None,
                candidate_count=0,
                reason="Road graph is not loaded in memory.",
            )

        search_tol_m = self.max_match_distance_m + min(position.gps_accuracy_m or 0.0, 30.0)
        lat_tol = (search_tol_m / 111320.0) * 2.5
        lon_tol = lat_tol / max(0.2, math.cos(math.radians(position.latitude)))
        bearing = position.bearing_deg % 360.0 if position.bearing_deg is not None else None

        candidates: List[Tuple[float, Optional[float], int, int, int, Optional[int]]] = []
        for u, v, k, data in self.graph.edges(keys=True, data=True):
            if data.get("bus_accessible") is False:
                continue
            u_d, v_d = self.graph.nodes[u], self.graph.nodes[v]
            if (
                max(u_d["lat"], v_d["lat"]) < position.latitude - lat_tol
                or min(u_d["lat"], v_d["lat"]) > position.latitude + lat_tol
                or max(u_d["lon"], v_d["lon"]) < position.longitude - lon_tol
                or min(u_d["lon"], v_d["lon"]) > position.longitude + lon_tol
            ):
                continue

            dist_m = _point_to_segment_distance_m(
                position.latitude, position.longitude, u_d["lat"], u_d["lon"], v_d["lat"], v_d["lon"]
            )
            if dist_m > search_tol_m:
                continue

            b_diff: Optional[float] = None
            if bearing is not None:
                edge_b = _bearing_deg(u_d["lat"], u_d["lon"], v_d["lat"], v_d["lon"])
                b_diff = _angular_diff_deg(bearing, edge_b)
                if b_diff > self.max_bearing_diff_deg:
                    continue

            candidates.append((dist_m, b_diff, u, v, k, data.get("osm_way_id")))

        if not candidates:
            return VehicleRoadMatch(
                status=VehicleMatchStatus.UNMATCHED,
                segment_id=None,
                u_node_id=None,
                v_node_id=None,
                edge_key=None,
                osm_way_id=None,
                distance_to_edge_m=None,
                bearing_diff_deg=None,
                candidate_count=0,
                reason="No bus-accessible road edge within distance and bearing thresholds.",
            )

        candidates.sort(key=lambda c: c[0])
        best_dist, best_b, bu, bv, bk, bwid = candidates[0]
        competitors = [c for c in candidates[1:] if (c[0] - best_dist) <= self.ambiguity_distance_delta_m]
        if competitors:
            return VehicleRoadMatch(
                status=VehicleMatchStatus.AMBIGUOUS,
                segment_id=None,
                u_node_id=None,
                v_node_id=None,
                edge_key=None,
                osm_way_id=bwid,
                distance_to_edge_m=round(best_dist, 2),
                bearing_diff_deg=round(best_b, 2) if best_b is not None else None,
                candidate_count=1 + len(competitors),
                reason="Multiple plausible parallel or opposite-direction road segments.",
            )

        return VehicleRoadMatch(
            status=VehicleMatchStatus.MATCHED,
            segment_id=f"{bu}:{bv}:{bk}",
            u_node_id=bu,
            v_node_id=bv,
            edge_key=bk,
            osm_way_id=bwid,
            distance_to_edge_m=round(best_dist, 2),
            bearing_diff_deg=round(best_b, 2) if best_b is not None else None,
            candidate_count=len(candidates),
        )

