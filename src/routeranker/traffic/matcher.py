"""Transparent road-segment association for traffic observations (read-only on MultiDiGraph)."""

from dataclasses import dataclass
from enum import Enum
import math
from typing import Dict, List, Optional, Tuple

import networkx as nx


class MatchConfidence(str, Enum):
    """Explicit classification of road-segment matching certainty."""

    EXACT_WAY_AND_DIRECTION = "EXACT_WAY_AND_DIRECTION"
    WAY_MATCH_AMBIGUOUS_DIRECTION = "WAY_MATCH_AMBIGUOUS_DIRECTION"
    PROXIMITY_SINGLE_EDGE = "PROXIMITY_SINGLE_EDGE"
    AMBIGUOUS_PARALLEL_OR_CARRIAGEWAY = "AMBIGUOUS_PARALLEL_OR_CARRIAGEWAY"
    UNMATCHED = "UNMATCHED"


@dataclass(frozen=True)
class RoadSegmentMatch:
    """Result of attempting to associate a traffic observation with a directed graph edge."""

    matched: bool
    segment_id: Optional[str]
    u_node_id: Optional[int]
    v_node_id: Optional[int]
    edge_key: Optional[int]
    osm_way_id: Optional[int]
    match_confidence: MatchConfidence
    distance_to_edge_m: Optional[float]
    bearing_diff_deg: Optional[float]
    candidate_count: int
    ambiguity_reason: Optional[str] = None


def _bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dlon = math.radians(lon2 - lon1)
    y = math.sin(dlon) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(dlon)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def _angular_diff_deg(a: float, b: float) -> float:
    diff = abs(a - b) % 360.0
    return 360.0 - diff if diff > 180.0 else diff


def _point_to_segment_distance_m(
    plat: float, plon: float, lat1: float, lon1: float, lat2: float, lon2: float
) -> float:
    """Approximate local equirectangular point-to-segment distance in metres."""
    m_per_deg_lat = 111320.0
    m_per_deg_lon = 111320.0 * math.cos(math.radians(plat))

    px, py = 0.0, 0.0
    ax, ay = (lon1 - plon) * m_per_deg_lon, (lat1 - plat) * m_per_deg_lat
    bx, by = (lon2 - plon) * m_per_deg_lon, (lat2 - plat) * m_per_deg_lat

    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-9:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len_sq))
    proj_x = ax + t * dx
    proj_y = ay + t * dy
    return math.hypot(px - proj_x, py - proj_y)


class RoadSegmentMatcher:
    """Read-only matcher associating traffic observations with directed OSM edges.

    Never mutates the underlying `nx.MultiDiGraph`. If a match is ambiguous
    (e.g. divided carriageways, parallel roads, or missing direction), the observation
    is retained as unmatched rather than forced onto an arbitrary edge.
    """

    def __init__(
        self,
        graph: Optional[nx.MultiDiGraph] = None,
        max_match_distance_m: float = 35.0,
        max_bearing_diff_deg: float = 45.0,
        ambiguity_distance_delta_m: float = 12.0,
    ) -> None:
        self.graph = graph
        self.max_match_distance_m = max_match_distance_m
        self.max_bearing_diff_deg = max_bearing_diff_deg
        self.ambiguity_distance_delta_m = ambiguity_distance_delta_m
        self._way_index: Dict[int, List[Tuple[int, int, int]]] = {}
        if graph is not None:
            for u, v, k, data in graph.edges(keys=True, data=True):
                wid = data.get("osm_way_id")
                if wid is not None:
                    self._way_index.setdefault(int(wid), []).append((u, v, k))

    def _estimate_obs_bearing(
        self, segment_coordinates: Optional[List[List[float]]]
    ) -> Optional[float]:
        if not segment_coordinates or len(segment_coordinates) < 2:
            return None
        lon1, lat1 = segment_coordinates[0][0], segment_coordinates[0][1]
        lon2, lat2 = segment_coordinates[-1][0], segment_coordinates[-1][1]
        if abs(lat2 - lat1) < 1e-7 and abs(lon2 - lon1) < 1e-7:
            return None
        return _bearing_deg(lat1, lon1, lat2, lon2)

    def match(
        self,
        latitude: float,
        longitude: float,
        osm_way_id: Optional[int] = None,
        segment_coordinates: Optional[List[List[float]]] = None,
    ) -> RoadSegmentMatch:
        if self.graph is None:
            return RoadSegmentMatch(
                matched=False,
                segment_id=None,
                u_node_id=None,
                v_node_id=None,
                edge_key=None,
                osm_way_id=osm_way_id,
                match_confidence=MatchConfidence.UNMATCHED,
                distance_to_edge_m=None,
                bearing_diff_deg=None,
                candidate_count=0,
                ambiguity_reason="Road graph is not loaded in memory.",
            )

        obs_bearing = self._estimate_obs_bearing(segment_coordinates)

        # 1. Exact OSM way lookup if provided
        if osm_way_id is not None and osm_way_id in self._way_index:
            way_edges = self._way_index[osm_way_id]
            scored: List[Tuple[float, Optional[float], int, int, int]] = []
            for u, v, k in way_edges:
                u_d, v_d = self.graph.nodes[u], self.graph.nodes[v]
                dist_m = _point_to_segment_distance_m(
                    latitude, longitude, u_d["lat"], u_d["lon"], v_d["lat"], v_d["lon"]
                )
                b_diff: Optional[float] = None
                if obs_bearing is not None:
                    edge_b = _bearing_deg(u_d["lat"], u_d["lon"], v_d["lat"], v_d["lon"])
                    b_diff = _angular_diff_deg(obs_bearing, edge_b)
                scored.append((dist_m, b_diff, u, v, k))

            if obs_bearing is not None:
                dir_ok = [c for c in scored if c[1] is not None and c[1] <= self.max_bearing_diff_deg]
                if len(dir_ok) == 1:
                    dist_m, b_diff, u, v, k = dir_ok[0]
                    return RoadSegmentMatch(
                        matched=True,
                        segment_id=f"{u}:{v}:{k}",
                        u_node_id=u,
                        v_node_id=v,
                        edge_key=k,
                        osm_way_id=osm_way_id,
                        match_confidence=MatchConfidence.EXACT_WAY_AND_DIRECTION,
                        distance_to_edge_m=round(dist_m, 2),
                        bearing_diff_deg=round(b_diff, 2) if b_diff is not None else None,
                        candidate_count=len(way_edges),
                    )
                if len(dir_ok) > 1:
                    dir_ok.sort(key=lambda x: x[0])
                    dist_m, b_diff, u, v, k = dir_ok[0]
                    return RoadSegmentMatch(
                        matched=True,
                        segment_id=f"{u}:{v}:{k}",
                        u_node_id=u,
                        v_node_id=v,
                        edge_key=k,
                        osm_way_id=osm_way_id,
                        match_confidence=MatchConfidence.EXACT_WAY_AND_DIRECTION,
                        distance_to_edge_m=round(dist_m, 2),
                        bearing_diff_deg=round(b_diff, 2) if b_diff is not None else None,
                        candidate_count=len(dir_ok),
                    )

            if len(scored) == 1:
                dist_m, b_diff, u, v, k = scored[0]
                return RoadSegmentMatch(
                    matched=True,
                    segment_id=f"{u}:{v}:{k}",
                    u_node_id=u,
                    v_node_id=v,
                    edge_key=k,
                    osm_way_id=osm_way_id,
                    match_confidence=MatchConfidence.EXACT_WAY_AND_DIRECTION,
                    distance_to_edge_m=round(dist_m, 2),
                    bearing_diff_deg=round(b_diff, 2) if b_diff is not None else None,
                    candidate_count=1,
                )

            return RoadSegmentMatch(
                matched=False,
                segment_id=None,
                u_node_id=None,
                v_node_id=None,
                edge_key=None,
                osm_way_id=osm_way_id,
                match_confidence=MatchConfidence.WAY_MATCH_AMBIGUOUS_DIRECTION,
                distance_to_edge_m=round(min(c[0] for c in scored), 2),
                bearing_diff_deg=None,
                candidate_count=len(scored),
                ambiguity_reason="Multiple directed edges share osm_way_id without disambiguating bearing.",
            )

        # 2. Proximity + directional search (without mutating graph)
        lat_deg_tol = (self.max_match_distance_m / 111320.0) * 2.5
        lon_deg_tol = lat_deg_tol / max(0.2, math.cos(math.radians(latitude)))
        nearby: List[Tuple[float, Optional[float], int, int, int, Optional[int]]] = []

        for u, v, k, data in self.graph.edges(keys=True, data=True):
            u_d, v_d = self.graph.nodes[u], self.graph.nodes[v]
            if (
                max(u_d["lat"], v_d["lat"]) < latitude - lat_deg_tol
                or min(u_d["lat"], v_d["lat"]) > latitude + lat_deg_tol
                or max(u_d["lon"], v_d["lon"]) < longitude - lon_deg_tol
                or min(u_d["lon"], v_d["lon"]) > longitude + lon_deg_tol
            ):
                continue
            dist_m = _point_to_segment_distance_m(
                latitude, longitude, u_d["lat"], u_d["lon"], v_d["lat"], v_d["lon"]
            )
            if dist_m > self.max_match_distance_m:
                continue
            b_diff = None
            if obs_bearing is not None:
                edge_b = _bearing_deg(u_d["lat"], u_d["lon"], v_d["lat"], v_d["lon"])
                b_diff = _angular_diff_deg(obs_bearing, edge_b)
                if b_diff > self.max_bearing_diff_deg:
                    continue
            nearby.append((dist_m, b_diff, u, v, k, data.get("osm_way_id")))

        if not nearby:
            return RoadSegmentMatch(
                matched=False,
                segment_id=None,
                u_node_id=None,
                v_node_id=None,
                edge_key=None,
                osm_way_id=osm_way_id,
                match_confidence=MatchConfidence.UNMATCHED,
                distance_to_edge_m=None,
                bearing_diff_deg=None,
                candidate_count=0,
                ambiguity_reason="No directed road edge within matching distance and bearing thresholds.",
            )

        nearby.sort(key=lambda x: x[0])
        best_dist, best_b, best_u, best_v, best_k, best_wid = nearby[0]

        # Check for parallel roads / divided carriageways within ambiguity delta
        close_competitors = [
            c for c in nearby[1:] if (c[0] - best_dist) <= self.ambiguity_distance_delta_m
        ]
        if close_competitors:
            return RoadSegmentMatch(
                matched=False,
                segment_id=None,
                u_node_id=None,
                v_node_id=None,
                edge_key=None,
                osm_way_id=best_wid,
                match_confidence=MatchConfidence.AMBIGUOUS_PARALLEL_OR_CARRIAGEWAY,
                distance_to_edge_m=round(best_dist, 2),
                bearing_diff_deg=round(best_b, 2) if best_b is not None else None,
                candidate_count=1 + len(close_competitors),
                ambiguity_reason=(
                    f"{1 + len(close_competitors)} nearby parallel/carriageway edges within "
                    f"{self.ambiguity_distance_delta_m}m of closest edge."
                ),
            )

        return RoadSegmentMatch(
            matched=True,
            segment_id=f"{best_u}:{best_v}:{best_k}",
            u_node_id=best_u,
            v_node_id=best_v,
            edge_key=best_k,
            osm_way_id=best_wid,
            match_confidence=MatchConfidence.PROXIMITY_SINGLE_EDGE,
            distance_to_edge_m=round(best_dist, 2),
            bearing_diff_deg=round(best_b, 2) if best_b is not None else None,
            candidate_count=len(nearby),
        )

