"""Direction-aware stop-to-road snapping module for RouteRanker (Milestone 3, Task 3.3).

Projects retained STRICT_URBAN GTFS stops onto bus-accessible directed road segments
in the physical road MultiDiGraph using EPSG:32643 (WGS 84 / UTM Zone 43N) metric
coordinates, Shapely STRtree spatial indexing, and GTFS shape/sequence bearing evidence.
"""

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
import csv
import json
import logging
import math
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Set, Tuple, Union

import networkx as nx
import numpy as np
import psutil
from shapely import STRtree, linestrings

from routeranker.config import PipelineConfig
from routeranker.gtfs_loader import GTFSLoader
from routeranker.schemas import Stop
from routeranker.urban_filter import UrbanFilter

logger = logging.getLogger(__name__)


# =============================================================================
# Spatial Reference System: WGS84 (EPSG:4326) <-> UTM Zone 43N (EPSG:32643)
# =============================================================================

_WGS84_A = 6378137.0
_WGS84_F = 1.0 / 298.257223563
_WGS84_E2 = _WGS84_F * (2.0 - _WGS84_F)
_WGS84_EP2 = _WGS84_E2 / (1.0 - _WGS84_E2)
_UTM43N_K0 = 0.9996
_UTM43N_LON0_RAD = math.radians(75.0)


def wgs84_to_utm43n(
    lat_deg: Union[float, np.ndarray], lon_deg: Union[float, np.ndarray]
) -> Tuple[Union[float, np.ndarray], Union[float, np.ndarray]]:
    """Project WGS84 (EPSG:4326) latitude/longitude to UTM Zone 43N (EPSG:32643) metres."""
    lat = np.radians(lat_deg)
    lon = np.radians(lon_deg)

    sin_lat = np.sin(lat)
    cos_lat = np.cos(lat)
    tan_lat = np.tan(lat)

    e2 = _WGS84_E2
    ep2 = _WGS84_EP2
    a = _WGS84_A

    n_val = a / np.sqrt(1.0 - e2 * sin_lat**2)
    t_val = tan_lat**2
    c_val = ep2 * cos_lat**2
    a_val = cos_lat * (lon - _UTM43N_LON0_RAD)

    m_val = a * (
        (1.0 - e2 / 4.0 - 3.0 * e2**2 / 64.0 - 5.0 * e2**3 / 256.0) * lat
        - (3.0 * e2 / 8.0 + 3.0 * e2**2 / 32.0 + 45.0 * e2**3 / 1024.0) * np.sin(2.0 * lat)
        + (15.0 * e2**2 / 256.0 + 45.0 * e2**3 / 1024.0) * np.sin(4.0 * lat)
        - (35.0 * e2**3 / 3072.0) * np.sin(6.0 * lat)
    )

    easting = 500000.0 + _UTM43N_K0 * n_val * (
        a_val
        + (1.0 - t_val + c_val) * a_val**3 / 6.0
        + (5.0 - 18.0 * t_val + t_val**2 + 72.0 * c_val - 58.0 * ep2) * a_val**5 / 120.0
    )
    northing = _UTM43N_K0 * (
        m_val
        + n_val
        * tan_lat
        * (
            a_val**2 / 2.0
            + (5.0 - t_val + 9.0 * c_val + 4.0 * c_val**2) * a_val**4 / 24.0
            + (61.0 - 58.0 * t_val + t_val**2 + 600.0 * c_val - 330.0 * ep2) * a_val**6 / 720.0
        )
    )
    return easting, northing


def utm43n_to_wgs84(
    easting: Union[float, np.ndarray], northing: Union[float, np.ndarray]
) -> Tuple[Union[float, np.ndarray], Union[float, np.ndarray]]:
    """Inverse-project UTM Zone 43N (EPSG:32643) metres back to WGS84 (EPSG:4326) degrees."""
    e2 = _WGS84_E2
    ep2 = _WGS84_EP2
    a = _WGS84_A
    e1 = (1.0 - math.sqrt(1.0 - e2)) / (1.0 + math.sqrt(1.0 - e2))

    x = easting - 500000.0
    y = northing
    m_val = y / _UTM43N_K0
    mu = m_val / (a * (1.0 - e2 / 4.0 - 3.0 * e2**2 / 64.0 - 5.0 * e2**3 / 256.0))

    phi1 = (
        mu
        + (3.0 * e1 / 2.0 - 27.0 * e1**3 / 32.0) * np.sin(2.0 * mu)
        + (21.0 * e1**2 / 16.0 - 55.0 * e1**4 / 32.0) * np.sin(4.0 * mu)
        + (151.0 * e1**3 / 96.0) * np.sin(6.0 * mu)
        + (1097.0 * e1**4 / 512.0) * np.sin(8.0 * mu)
    )

    sin_p1 = np.sin(phi1)
    cos_p1 = np.cos(phi1)
    tan_p1 = np.tan(phi1)

    n1 = a / np.sqrt(1.0 - e2 * sin_p1**2)
    t1 = tan_p1**2
    c1 = ep2 * cos_p1**2
    r1 = a * (1.0 - e2) / ((1.0 - e2 * sin_p1**2) ** 1.5)
    d_val = x / (n1 * _UTM43N_K0)

    lat = phi1 - (n1 * tan_p1 / r1) * (
        d_val**2 / 2.0
        - (5.0 + 3.0 * t1 + 10.0 * c1 - 4.0 * c1**2 - 9.0 * ep2) * d_val**4 / 24.0
        + (61.0 + 90.0 * t1 + 298.0 * c1 + 45.0 * t1**2 - 252.0 * ep2 - 3.0 * c1**2) * d_val**6 / 720.0
    )
    lon = _UTM43N_LON0_RAD + (
        d_val
        - (1.0 + 2.0 * t1 + c1) * d_val**3 / 6.0
        + (5.0 - 2.0 * c1 + 28.0 * t1 - 3.0 * c1**2 + 8.0 * ep2 + 24.0 * t1**2) * d_val**5 / 120.0
    ) / cos_p1
    return np.degrees(lat), np.degrees(lon)


def vector_to_bearing_deg(dx: float, dy: float) -> float:
    """Convert Easting/Northing delta (dx, dy) into compass bearing [0, 360) degrees from North."""
    angle_rad = math.atan2(dx, dy)
    return (math.degrees(angle_rad) + 360.0) % 360.0


def angular_diff_deg(b1: float, b2: float) -> float:
    """Smallest angular difference in degrees [0, 180] between two compass bearings."""
    diff = abs(b1 - b2) % 360.0
    return 360.0 - diff if diff > 180.0 else diff


# =============================================================================
# Configuration & Data Models
# =============================================================================

@dataclass
class SnapperConfig:
    """Configurable engineering thresholds for stop-to-road snapping."""

    preferred_distance_m: float = 50.0
    max_distance_m: float = 100.0
    compatible_angle_deg: float = 45.0
    marginal_angle_deg: float = 75.0
    shape_consistency_min_resultant: float = 0.70
    shape_max_match_dist_m: float = 200.0
    ambiguity_distance_delta_m: float = 2.0
    incompatible_penalty_m: float = 100.0
    marginal_penalty_m: float = 15.0
    local_road_tiebreak_m: float = 0.5
    max_candidates_audit: int = 5
    terminal_keywords: Tuple[str, ...] = (
        "BUS STATION",
        "TTMC",
        "DEPOT",
        "TERMINAL",
        "BUS STAND",
        "KEMPEGOWDA BUS",
        "MAJESTIC",
    )


@dataclass
class StopDirectionEvidence:
    """Inferred travel direction evidence for a GTFS stop."""

    bearing_deg: Optional[float]
    direction_source: str  # "SHAPE_POLYLINE", "STOP_SEQUENCE", "AMBIGUOUS_SHAPES", "AMBIGUOUS_SEQUENCE", "UNAVAILABLE"
    is_reliable: bool
    sample_count: int = 0
    resultant_length: float = 0.0


@dataclass
class SnapCandidate:
    """A single candidate road edge evaluated for a GTFS stop."""

    edge_u: int
    edge_v: int
    edge_key: int
    osm_way_id: int
    highway: str
    oneway: bool
    snap_distance_m: float
    proj_easting: float
    proj_northing: float
    proj_lat: float
    proj_lon: float
    edge_t_param: float
    projection_type: str  # "INTERIOR", "NODE_U", "NODE_V"
    edge_bearing_deg: float
    heading_diff_deg: Optional[float]
    directional_compatibility: str  # "COMPATIBLE", "MARGINAL", "INCOMPATIBLE", "UNKNOWN"
    rank_score_m: float


@dataclass
class StopSnapResult:
    """Final snapping record for a single retained GTFS stop."""

    stop_id: str
    stop_name: str
    stop_lat: float
    stop_lon: float
    matching_status: str  # "HIGH_CONFIDENCE", "MEDIUM_CONFIDENCE", "LOW_CONFIDENCE", "UNMATCHED"
    osm_way_id: Optional[int]
    edge_u: Optional[int]
    edge_v: Optional[int]
    edge_key: Optional[int]
    highway: Optional[str]
    oneway: Optional[bool]
    proj_lat: Optional[float]
    proj_lon: Optional[float]
    proj_easting: Optional[float]
    proj_northing: Optional[float]
    edge_t_param: Optional[float]
    projection_type: Optional[str]
    snap_distance_m: Optional[float]
    stop_bearing_deg: Optional[float]
    edge_bearing_deg: Optional[float]
    heading_diff_deg: Optional[float]
    directional_compatibility: str
    direction_source: str
    candidate_count_within_max: int
    is_ambiguous: bool
    is_divided_carriageway_near: bool
    is_terminal_candidate: bool
    confidence_reason: str
    top_candidates_json: str


# =============================================================================
# Spatial Index & Stop Snapper
# =============================================================================

_ARTERIAL_HIGHWAYS = {
    "trunk",
    "trunk_link",
    "primary",
    "primary_link",
    "secondary",
    "secondary_link",
    "tertiary",
    "tertiary_link",
    "motorway",
    "motorway_link",
    "busway",
}


class RoadSpatialIndex:
    """Shapely STRtree spatial index over bus-accessible directed road edges in EPSG:32643."""

    def __init__(self, graph: nx.MultiDiGraph):
        t0 = time.time()
        # Collect bus-accessible directed edges
        u_list: List[int] = []
        v_list: List[int] = []
        k_list: List[int] = []
        way_list: List[int] = []
        hw_list: List[str] = []
        oneway_list: List[bool] = []
        coord_pairs: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []

        # Cache projected node coordinates to avoid redundant projections
        node_utm: Dict[int, Tuple[float, float]] = {}
        node_lats: List[float] = []
        node_lons: List[float] = []
        node_ids: List[int] = []
        for nid, ndata in graph.nodes(data=True):
            lat = ndata.get("lat")
            lon = ndata.get("lon")
            if lat is not None and lon is not None:
                node_ids.append(nid)
                node_lats.append(float(lat))
                node_lons.append(float(lon))

        if node_ids:
            e_arr, n_arr = wgs84_to_utm43n(np.array(node_lats), np.array(node_lons))
            for idx, nid in enumerate(node_ids):
                node_utm[nid] = (float(e_arr[idx]), float(n_arr[idx]))

        for u, v, k, edata in graph.edges(keys=True, data=True):
            if not edata.get("bus_accessible", False):
                continue
            if u not in node_utm or v not in node_utm:
                continue
            ue, un = node_utm[u]
            ve, vn = node_utm[v]
            u_list.append(u)
            v_list.append(v)
            k_list.append(k)
            way_list.append(int(edata.get("osm_way_id", 0)))
            hw_list.append(str(edata.get("highway", "")))
            oneway_list.append(bool(edata.get("oneway", False)))
            coord_pairs.append(((ue, un), (ve, vn)))

        self.count = len(u_list)
        self.edge_u = np.array(u_list, dtype=np.int64)
        self.edge_v = np.array(v_list, dtype=np.int64)
        self.edge_key = np.array(k_list, dtype=np.int64)
        self.osm_way_id = np.array(way_list, dtype=np.int64)
        self.highway = hw_list
        self.oneway = np.array(oneway_list, dtype=bool)

        if self.count > 0:
            coords_np = np.array(coord_pairs, dtype=np.float64)
            self.u_e = coords_np[:, 0, 0]
            self.u_n = coords_np[:, 0, 1]
            self.v_e = coords_np[:, 1, 0]
            self.v_n = coords_np[:, 1, 1]
            self.dx = self.v_e - self.u_e
            self.dy = self.v_n - self.u_n
            self.len_sq = self.dx**2 + self.dy**2
            self.geoms = linestrings(coords_np)
            self.tree = STRtree(self.geoms)
        else:
            self.u_e = np.empty(0, dtype=np.float64)
            self.u_n = np.empty(0, dtype=np.float64)
            self.v_e = np.empty(0, dtype=np.float64)
            self.v_n = np.empty(0, dtype=np.float64)
            self.dx = np.empty(0, dtype=np.float64)
            self.dy = np.empty(0, dtype=np.float64)
            self.len_sq = np.empty(0, dtype=np.float64)
            self.geoms = np.empty(0, dtype=object)
            self.tree = None

        self.build_time_sec = time.time() - t0
        logger.info(f"Built RoadSpatialIndex over {self.count} bus-accessible edges in {self.build_time_sec:.2f}s.")


class StopSnapper:
    """Direction-aware GTFS stop-to-road snapping engine."""

    def __init__(self, graph: nx.MultiDiGraph, config: Optional[SnapperConfig] = None):
        self.graph = graph
        self.config = config or SnapperConfig()
        self.index = RoadSpatialIndex(graph)

    def _evaluate_candidate(
        self,
        idx: int,
        stop_e: float,
        stop_n: float,
        evidence: StopDirectionEvidence,
    ) -> SnapCandidate:
        """Project stop onto candidate edge idx and score geometric + directional fit."""
        ue = float(self.index.u_e[idx])
        un = float(self.index.u_n[idx])
        dx = float(self.index.dx[idx])
        dy = float(self.index.dy[idx])
        len_sq = float(self.index.len_sq[idx])

        if len_sq > 1e-12:
            t_raw = ((stop_e - ue) * dx + (stop_n - un) * dy) / len_sq
            t = max(0.0, min(1.0, t_raw))
        else:
            t = 0.0

        pe = ue + t * dx
        pn = un + t * dy
        dist_m = math.hypot(stop_e - pe, stop_n - pn)

        if t <= 1e-9:
            proj_type = "NODE_U"
        elif t >= 1.0 - 1e-9:
            proj_type = "NODE_V"
        else:
            proj_type = "INTERIOR"

        proj_lat, proj_lon = utm43n_to_wgs84(pe, pn)
        edge_bearing = vector_to_bearing_deg(dx, dy) if len_sq > 1e-12 else 0.0

        # Directional compatibility
        heading_diff: Optional[float] = None
        if evidence.is_reliable and evidence.bearing_deg is not None and len_sq > 1e-12:
            heading_diff = angular_diff_deg(evidence.bearing_deg, edge_bearing)
            if heading_diff <= self.config.compatible_angle_deg:
                compat = "COMPATIBLE"
                dir_penalty = 0.0
            elif heading_diff <= self.config.marginal_angle_deg:
                compat = "MARGINAL"
                dir_penalty = self.config.marginal_penalty_m
            else:
                compat = "INCOMPATIBLE"
                dir_penalty = self.config.incompatible_penalty_m
        else:
            compat = "UNKNOWN"
            dir_penalty = 0.0

        hw = self.index.highway[idx]
        hw_tiebreak = 0.0 if hw in _ARTERIAL_HIGHWAYS else self.config.local_road_tiebreak_m
        rank_score = dist_m + dir_penalty + hw_tiebreak

        return SnapCandidate(
            edge_u=int(self.index.edge_u[idx]),
            edge_v=int(self.index.edge_v[idx]),
            edge_key=int(self.index.edge_key[idx]),
            osm_way_id=int(self.index.osm_way_id[idx]),
            highway=hw,
            oneway=bool(self.index.oneway[idx]),
            snap_distance_m=round(dist_m, 3),
            proj_easting=round(pe, 3),
            proj_northing=round(pn, 3),
            proj_lat=round(float(proj_lat), 7),
            proj_lon=round(float(proj_lon), 7),
            edge_t_param=round(t, 6),
            projection_type=proj_type,
            edge_bearing_deg=round(edge_bearing, 2),
            heading_diff_deg=round(heading_diff, 2) if heading_diff is not None else None,
            directional_compatibility=compat,
            rank_score_m=round(rank_score, 3),
        )

    def _classify_confidence(
        self,
        best: SnapCandidate,
        candidates: List[SnapCandidate],
        is_ambiguous: bool,
    ) -> Tuple[str, str]:
        """Determine deterministic matching confidence and explanation."""
        d = best.snap_distance_m
        compat = best.directional_compatibility

        if d > self.config.max_distance_m:
            return "UNMATCHED", f"Nearest eligible road is {d:.1f}m away (> {self.config.max_distance_m}m threshold)"

        if d <= self.config.preferred_distance_m:
            if compat == "COMPATIBLE":
                if is_ambiguous:
                    return (
                        "MEDIUM_CONFIDENCE",
                        f"Distance {d:.1f}m <= {self.config.preferred_distance_m}m and direction compatible, "
                        f"but multiple competing candidates within {self.config.ambiguity_distance_delta_m}m",
                    )
                return (
                    "HIGH_CONFIDENCE",
                    f"Distance {d:.1f}m <= {self.config.preferred_distance_m}m and direction compatible "
                    f"(heading diff {best.heading_diff_deg:.1f} deg)",
                )
            elif compat == "UNKNOWN":
                return (
                    "MEDIUM_CONFIDENCE",
                    f"Distance {d:.1f}m <= {self.config.preferred_distance_m}m, but travel direction is unknown/ambiguous",
                )
            elif compat == "MARGINAL":
                return (
                    "MEDIUM_CONFIDENCE",
                    f"Distance {d:.1f}m <= {self.config.preferred_distance_m}m with marginal heading alignment "
                    f"({best.heading_diff_deg:.1f} deg)",
                )
            else:  # INCOMPATIBLE
                return (
                    "LOW_CONFIDENCE",
                    f"Distance {d:.1f}m <= {self.config.preferred_distance_m}m, but heading incompatible "
                    f"({best.heading_diff_deg:.1f} deg)",
                )
        else:
            # Review range: (preferred_distance_m, max_distance_m]
            if compat == "COMPATIBLE":
                return (
                    "MEDIUM_CONFIDENCE",
                    f"Distance {d:.1f}m in review range ({self.config.preferred_distance_m}-{self.config.max_distance_m}m) "
                    f"with compatible heading",
                )
            return (
                "LOW_CONFIDENCE",
                f"Distance {d:.1f}m in review range ({self.config.preferred_distance_m}-{self.config.max_distance_m}m) "
                f"with {compat.lower()} heading",
            )

    def _is_terminal_stop(self, stop: Stop, evidence: StopDirectionEvidence) -> bool:
        """Identify terminal/depot/station stops requiring special off-street review."""
        if stop.location_type == "1":
            return True
        name_upper = stop.stop_name.upper()
        if any(kw in name_upper for kw in self.config.terminal_keywords):
            return True
        if evidence.direction_source == "AMBIGUOUS_SHAPES" and "STAND" in name_upper:
            return True
        return False

    def snap_stops(
        self,
        stops: List[Stop],
        direction_evidence: Optional[Dict[str, StopDirectionEvidence]] = None,
    ) -> List[StopSnapResult]:
        """Snap a list of GTFS stops onto bus-accessible physical road segments."""
        direction_evidence = direction_evidence or {}
        if not stops:
            return []

        lats = np.array([s.stop_lat for s in stops], dtype=np.float64)
        lons = np.array([s.stop_lon for s in stops], dtype=np.float64)
        eastings, northings = wgs84_to_utm43n(lats, lons)

        # Bulk spatial query using Shapely STRtree
        from shapely import points as shapely_points

        stop_geoms = shapely_points(np.column_stack([eastings, northings]))
        candidates_by_stop: Dict[int, List[int]] = defaultdict(list)

        if self.index.tree is not None and self.index.count > 0:
            query_res = self.index.tree.query(stop_geoms, predicate="dwithin", distance=self.config.max_distance_m)
            for s_idx, e_idx in zip(query_res[0], query_res[1]):
                candidates_by_stop[int(s_idx)].append(int(e_idx))

        results: List[StopSnapResult] = []
        for s_idx, stop in enumerate(stops):
            se = float(eastings[s_idx])
            sn = float(northings[s_idx])
            ev = direction_evidence.get(
                stop.stop_id,
                StopDirectionEvidence(bearing_deg=None, direction_source="UNAVAILABLE", is_reliable=False),
            )
            is_terminal = self._is_terminal_stop(stop, ev)
            edge_indices = candidates_by_stop.get(s_idx, [])

            if not edge_indices:
                # Check nearest edge beyond max_distance_m solely for diagnostic audit
                nearest_dist = None
                if self.index.tree is not None and self.index.count > 0:
                    nearest_idx = int(self.index.tree.nearest(stop_geoms[s_idx]))
                    nearest_cand = self._evaluate_candidate(nearest_idx, se, sn, ev)
                    nearest_dist = nearest_cand.snap_distance_m

                reason = f"No bus-accessible road within {self.config.max_distance_m}m"
                if nearest_dist is not None:
                    reason += f" (nearest eligible road at {nearest_dist:.1f}m)"

                results.append(
                    StopSnapResult(
                        stop_id=stop.stop_id,
                        stop_name=stop.stop_name,
                        stop_lat=stop.stop_lat,
                        stop_lon=stop.stop_lon,
                        matching_status="UNMATCHED",
                        osm_way_id=None,
                        edge_u=None,
                        edge_v=None,
                        edge_key=None,
                        highway=None,
                        oneway=None,
                        proj_lat=None,
                        proj_lon=None,
                        proj_easting=None,
                        proj_northing=None,
                        edge_t_param=None,
                        projection_type=None,
                        snap_distance_m=nearest_dist,
                        stop_bearing_deg=round(ev.bearing_deg, 2) if ev.bearing_deg is not None else None,
                        edge_bearing_deg=None,
                        heading_diff_deg=None,
                        directional_compatibility= "UNKNOWN" if not ev.is_reliable else "UNMATCHED",
                        direction_source=ev.direction_source,
                        candidate_count_within_max=0,
                        is_ambiguous=False,
                        is_divided_carriageway_near=False,
                        is_terminal_candidate=is_terminal,
                        confidence_reason=reason,
                        top_candidates_json="[]",
                    )
                )
                continue

            # Evaluate all candidates within max_distance_m
            cands = [self._evaluate_candidate(idx, se, sn, ev) for idx in edge_indices]
            # Filter strictly within max_distance_m (dwithin bounding-box / exact check)
            cands = [c for c in cands if c.snap_distance_m <= self.config.max_distance_m]
            cands.sort(key=lambda c: (c.rank_score_m, c.snap_distance_m))

            if not cands:
                results.append(
                    StopSnapResult(
                        stop_id=stop.stop_id,
                        stop_name=stop.stop_name,
                        stop_lat=stop.stop_lat,
                        stop_lon=stop.stop_lon,
                        matching_status="UNMATCHED",
                        osm_way_id=None,
                        edge_u=None,
                        edge_v=None,
                        edge_key=None,
                        highway=None,
                        oneway=None,
                        proj_lat=None,
                        proj_lon=None,
                        proj_easting=None,
                        proj_northing=None,
                        edge_t_param=None,
                        projection_type=None,
                        snap_distance_m=None,
                        stop_bearing_deg=round(ev.bearing_deg, 2) if ev.bearing_deg is not None else None,
                        edge_bearing_deg=None,
                        heading_diff_deg=None,
                        directional_compatibility="UNKNOWN" if not ev.is_reliable else "UNMATCHED",
                        direction_source=ev.direction_source,
                        candidate_count_within_max=0,
                        is_ambiguous=False,
                        is_divided_carriageway_near=False,
                        is_terminal_candidate=is_terminal,
                        confidence_reason=f"No bus-accessible road within {self.config.max_distance_m}m",
                        top_candidates_json="[]",
                    )
                )
                continue

            best = cands[0]

            # Ambiguity: another distinct OSM way with same compatibility within ambiguity_distance_delta_m
            is_ambiguous = any(
                c.osm_way_id != best.osm_way_id
                and c.directional_compatibility == best.directional_compatibility
                and abs(c.snap_distance_m - best.snap_distance_m) <= self.config.ambiguity_distance_delta_m
                for c in cands[1:]
            )

            # Divided carriageway detection: nearby one-way edge in opposite direction
            has_fwd_oneway = any(c.oneway and c.directional_compatibility == "COMPATIBLE" for c in cands)
            has_opp_oneway = any(c.oneway and c.directional_compatibility == "INCOMPATIBLE" for c in cands)
            is_divided = has_fwd_oneway and has_opp_oneway

            status, reason = self._classify_confidence(best, cands, is_ambiguous)

            top_audit = [
                {
                    "osm_way_id": c.osm_way_id,
                    "edge": [c.edge_u, c.edge_v, c.edge_key],
                    "highway": c.highway,
                    "oneway": c.oneway,
                    "dist_m": c.snap_distance_m,
                    "compat": c.directional_compatibility,
                    "heading_diff": c.heading_diff_deg,
                }
                for c in cands[: self.config.max_candidates_audit]
            ]

            results.append(
                StopSnapResult(
                    stop_id=stop.stop_id,
                    stop_name=stop.stop_name,
                    stop_lat=stop.stop_lat,
                    stop_lon=stop.stop_lon,
                    matching_status=status,
                    osm_way_id=best.osm_way_id,
                    edge_u=best.edge_u,
                    edge_v=best.edge_v,
                    edge_key=best.edge_key,
                    highway=best.highway,
                    oneway=best.oneway,
                    proj_lat=best.proj_lat,
                    proj_lon=best.proj_lon,
                    proj_easting=best.proj_easting,
                    proj_northing=best.proj_northing,
                    edge_t_param=best.edge_t_param,
                    projection_type=best.projection_type,
                    snap_distance_m=best.snap_distance_m,
                    stop_bearing_deg=round(ev.bearing_deg, 2) if ev.bearing_deg is not None else None,
                    edge_bearing_deg=best.edge_bearing_deg,
                    heading_diff_deg=best.heading_diff_deg,
                    directional_compatibility=best.directional_compatibility,
                    direction_source=ev.direction_source,
                    candidate_count_within_max=len(cands),
                    is_ambiguous=is_ambiguous,
                    is_divided_carriageway_near=is_divided,
                    is_terminal_candidate=is_terminal,
                    confidence_reason=reason,
                    top_candidates_json=json.dumps(top_audit),
                )
            )

        return results


# =============================================================================
# GTFS Retained Stop & Shape Direction Evidence Extraction
# =============================================================================

def extract_gtfs_stops_and_direction_evidence(
    config: PipelineConfig,
    snapper_config: Optional[SnapperConfig] = None,
) -> Tuple[List[Stop], Dict[str, StopDirectionEvidence]]:
    """Load retained STRICT_URBAN GTFS stops and compute direction evidence from shapes/stop_times."""
    snapper_config = snapper_config or SnapperConfig()
    loader = GTFSLoader(config.gtfs_dir)
    agencies = loader.load_agency()
    calendar = loader.load_calendar()
    routes = loader.load_routes(set(agencies.keys()))
    stops = loader.load_stops()
    trips = loader.load_trips(set(routes.keys()), set(calendar.keys()))

    # Stream stop_times to collect trip->stops mapping
    trip_stop_ids: Dict[str, Set[str]] = {}
    trip_sequences: Dict[str, List[Tuple[int, str]]] = defaultdict(list)
    st_file = config.gtfs_dir / "stop_times.txt"
    with open(st_file, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            tid = row["trip_id"]
            sid = row["stop_id"]
            seq = int(row["stop_sequence"])
            if tid not in trip_stop_ids:
                trip_stop_ids[tid] = set()
            trip_stop_ids[tid].add(sid)
            trip_sequences[tid].append((seq, sid))

    urban_filter = UrbanFilter(config)
    stop_metrics = urban_filter.evaluate_stops(stops)
    route_decisions = urban_filter.classify_routes(routes, trips, trip_stop_ids, stop_metrics)
    _, retained_trips, _, _ = urban_filter.apply_filter(routes, trips, stops, route_decisions)

    # Identify active retained stops and the shapes/sequences serving each stop
    retained_stop_ids: Set[str] = set()
    stop_shapes: Dict[str, Set[str]] = defaultdict(set)
    stop_seq_vectors: Dict[str, List[Tuple[float, float]]] = defaultdict(list)

    # Project all stops once for sequence vector fallback
    all_sids = list(stops.keys())
    s_lats = np.array([stops[sid].stop_lat for sid in all_sids], dtype=np.float64)
    s_lons = np.array([stops[sid].stop_lon for sid in all_sids], dtype=np.float64)
    s_e, s_n = wgs84_to_utm43n(s_lats, s_lons)
    stop_utm = {sid: (float(s_e[i]), float(s_n[i])) for i, sid in enumerate(all_sids)}

    for tid in retained_trips:
        trip = trips[tid]
        seq_list = trip_sequences.get(tid, [])
        if len(seq_list) < 2:
            continue
        seq_list.sort(key=lambda x: x[0])
        for i, (_, sid) in enumerate(seq_list):
            if sid not in stops:
                continue
            retained_stop_ids.add(sid)
            if trip.shape_id:
                stop_shapes[sid].add(trip.shape_id)
            # Local stop-sequence vector fallback
            if i < len(seq_list) - 1 and seq_list[i + 1][1] in stop_utm:
                u_e, u_n = stop_utm[sid]
                v_e, v_n = stop_utm[seq_list[i + 1][1]]
                dx, dy = v_e - u_e, v_n - u_n
                norm = math.hypot(dx, dy)
                if norm > 1.0:
                    stop_seq_vectors[sid].append((dx / norm, dy / norm))
            elif i > 0 and seq_list[i - 1][1] in stop_utm:
                u_e, u_n = stop_utm[seq_list[i - 1][1]]
                v_e, v_n = stop_utm[sid]
                dx, dy = v_e - u_e, v_n - u_n
                norm = math.hypot(dx, dy)
                if norm > 1.0:
                    stop_seq_vectors[sid].append((dx / norm, dy / norm))

    retained_stops = [stops[sid] for sid in sorted(retained_stop_ids)]

    # Load shapes needed by retained stops
    needed_shapes: Set[str] = set()
    for sid in retained_stop_ids:
        needed_shapes.update(stop_shapes.get(sid, set()))

    shapes_raw: Dict[str, List[Tuple[int, float, float]]] = defaultdict(list)
    shapes_file = config.gtfs_dir / "shapes.txt"
    if shapes_file.exists() and needed_shapes:
        with open(shapes_file, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                sh_id = row["shape_id"]
                if sh_id in needed_shapes:
                    shapes_raw[sh_id].append(
                        (int(row["shape_pt_sequence"]), float(row["shape_pt_lat"]), float(row["shape_pt_lon"]))
                    )

    # Project shape polylines to UTM43N
    shape_utm: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}
    for sh_id, pts in shapes_raw.items():
        pts.sort(key=lambda x: x[0])
        if len(pts) >= 2:
            sh_lats = np.array([p[1] for p in pts], dtype=np.float64)
            sh_lons = np.array([p[2] for p in pts], dtype=np.float64)
            sh_e, sh_n = wgs84_to_utm43n(sh_lats, sh_lons)
            shape_utm[sh_id] = (sh_e, sh_n)

    # Compute local shape tangent bearing for each retained stop
    evidence_map: Dict[str, StopDirectionEvidence] = {}
    for stop in retained_stops:
        sid = stop.stop_id
        se, sn = stop_utm[sid]
        shape_vecs: List[Tuple[float, float]] = []

        for sh_id in stop_shapes.get(sid, set()):
            if sh_id not in shape_utm:
                continue
            sh_e, sh_n = shape_utm[sh_id]
            dx_arr = sh_e[1:] - sh_e[:-1]
            dy_arr = sh_n[1:] - sh_n[:-1]
            len_sq_arr = dx_arr**2 + dy_arr**2

            valid_mask = len_sq_arr > 1e-6
            if not np.any(valid_mask):
                continue

            # Vectorized segment projection
            t_arr = np.zeros_like(len_sq_arr)
            t_arr[valid_mask] = (
                (se - sh_e[:-1][valid_mask]) * dx_arr[valid_mask]
                + (sn - sh_n[:-1][valid_mask]) * dy_arr[valid_mask]
            ) / len_sq_arr[valid_mask]
            t_arr = np.clip(t_arr, 0.0, 1.0)

            pe_arr = sh_e[:-1] + t_arr * dx_arr
            pn_arr = sh_n[:-1] + t_arr * dy_arr
            dist_sq_arr = (se - pe_arr) ** 2 + (sn - pn_arr) ** 2

            best_seg = int(np.argmin(dist_sq_arr))
            best_dist = math.sqrt(float(dist_sq_arr[best_seg]))
            if best_dist <= snapper_config.shape_max_match_dist_m and valid_mask[best_seg]:
                seg_len = math.sqrt(float(len_sq_arr[best_seg]))
                shape_vecs.append((float(dx_arr[best_seg]) / seg_len, float(dy_arr[best_seg]) / seg_len))

        if shape_vecs:
            rx = sum(v[0] for v in shape_vecs) / len(shape_vecs)
            ry = sum(v[1] for v in shape_vecs) / len(shape_vecs)
            r_len = math.hypot(rx, ry)
            if r_len >= snapper_config.shape_consistency_min_resultant:
                evidence_map[sid] = StopDirectionEvidence(
                    bearing_deg=vector_to_bearing_deg(rx, ry),
                    direction_source="SHAPE_POLYLINE",
                    is_reliable=True,
                    sample_count=len(shape_vecs),
                    resultant_length=round(r_len, 4),
                )
            else:
                evidence_map[sid] = StopDirectionEvidence(
                    bearing_deg=None,
                    direction_source="AMBIGUOUS_SHAPES",
                    is_reliable=False,
                    sample_count=len(shape_vecs),
                    resultant_length=round(r_len, 4),
                )
        elif stop_seq_vectors.get(sid):
            vecs = stop_seq_vectors[sid]
            rx = sum(v[0] for v in vecs) / len(vecs)
            ry = sum(v[1] for v in vecs) / len(vecs)
            r_len = math.hypot(rx, ry)
            if r_len >= snapper_config.shape_consistency_min_resultant:
                evidence_map[sid] = StopDirectionEvidence(
                    bearing_deg=vector_to_bearing_deg(rx, ry),
                    direction_source="STOP_SEQUENCE",
                    is_reliable=True,
                    sample_count=len(vecs),
                    resultant_length=round(r_len, 4),
                )
            else:
                evidence_map[sid] = StopDirectionEvidence(
                    bearing_deg=None,
                    direction_source="AMBIGUOUS_SEQUENCE",
                    is_reliable=False,
                    sample_count=len(vecs),
                    resultant_length=round(r_len, 4),
                )
        else:
            evidence_map[sid] = StopDirectionEvidence(
                bearing_deg=None,
                direction_source="UNAVAILABLE",
                is_reliable=False,
            )

    logger.info(f"Extracted {len(retained_stops)} retained STRICT_URBAN stops and direction evidence.")
    return retained_stops, evidence_map


# =============================================================================
# Output Generation & Reproducible Runner
# =============================================================================

def export_snap_outputs(
    results: List[StopSnapResult],
    snapper: StopSnapper,
    match_duration_sec: float,
    peak_memory_mb: float,
    output_dir: Union[str, Path] = "outputs",
) -> Dict[str, Any]:
    """Export stop snapping CSVs, reconciled JSON summary, and audit markdown report."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # 1. outputs/stop_snap_results.csv (one row per retained stop)
    results_csv = output_dir / "stop_snap_results.csv"
    fieldnames = [
        "stop_id",
        "stop_name",
        "stop_lat",
        "stop_lon",
        "matching_status",
        "osm_way_id",
        "edge_u",
        "edge_v",
        "edge_key",
        "highway",
        "oneway",
        "proj_lat",
        "proj_lon",
        "proj_easting",
        "proj_northing",
        "edge_t_param",
        "projection_type",
        "snap_distance_m",
        "stop_bearing_deg",
        "edge_bearing_deg",
        "heading_diff_deg",
        "directional_compatibility",
        "direction_source",
        "candidate_count_within_max",
        "is_ambiguous",
        "is_divided_carriageway_near",
        "is_terminal_candidate",
        "confidence_reason",
        "top_candidates_json",
    ]
    with open(results_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            writer.writerow(asdict(r))

    # 2. outputs/unmatched_stops.csv
    unmatched = [r for r in results if r.matching_status == "UNMATCHED"]
    unmatched_csv = output_dir / "unmatched_stops.csv"
    with open(unmatched_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in unmatched:
            writer.writerow(asdict(r))

    # 3. Reconciled Summary Statistics
    total = len(results)
    status_counts = Counter(r.matching_status for r in results)
    high = status_counts.get("HIGH_CONFIDENCE", 0)
    medium = status_counts.get("MEDIUM_CONFIDENCE", 0)
    low = status_counts.get("LOW_CONFIDENCE", 0)
    unmatched_cnt = status_counts.get("UNMATCHED", 0)
    matched_cnt = high + medium + low

    matched_dists = sorted([r.snap_distance_m for r in results if r.matching_status != "UNMATCHED" and r.snap_distance_m is not None])
    if matched_dists:
        dist_arr = np.array(matched_dists, dtype=np.float64)
        dist_stats = {
            "min_m": round(float(np.min(dist_arr)), 3),
            "p25_m": round(float(np.percentile(dist_arr, 25)), 3),
            "median_m": round(float(np.median(dist_arr)), 3),
            "mean_m": round(float(np.mean(dist_arr)), 3),
            "p75_m": round(float(np.percentile(dist_arr, 75)), 3),
            "p95_m": round(float(np.percentile(dist_arr, 95)), 3),
            "max_m": round(float(np.max(dist_arr)), 3),
            "within_15m": int(np.sum(dist_arr <= 15.0)),
            "within_50m": int(np.sum(dist_arr <= 50.0)),
            "between_50m_and_100m": int(np.sum((dist_arr > 50.0) & (dist_arr <= 100.0))),
        }
    else:
        dist_stats = {}

    dir_compat_counts = dict(Counter(r.directional_compatibility for r in results))
    dir_source_counts = dict(Counter(r.direction_source for r in results))
    highway_counts = dict(Counter(r.highway for r in results if r.highway is not None))

    ambiguous_cnt = sum(1 for r in results if r.is_ambiguous)
    divided_cnt = sum(1 for r in results if r.is_divided_carriageway_near)
    above_50_cnt = sum(1 for r in results if r.matching_status != "UNMATCHED" and r.snap_distance_m is not None and r.snap_distance_m > 50.0)
    terminal_cnt = sum(1 for r in results if r.is_terminal_candidate)

    summary = {
        "crs": "EPSG:32643 (WGS 84 / UTM Zone 43N)",
        "thresholds": {
            "preferred_distance_m": snapper.config.preferred_distance_m,
            "max_distance_m": snapper.config.max_distance_m,
            "compatible_angle_deg": snapper.config.compatible_angle_deg,
            "marginal_angle_deg": snapper.config.marginal_angle_deg,
        },
        "reconciliation": {
            "total_retained_stops": total,
            "successfully_matched_stops": matched_cnt,
            "unmatched_stops": unmatched_cnt,
            "high_confidence": high,
            "medium_confidence": medium,
            "low_confidence": low,
            "reconciled_ok": (total == matched_cnt + unmatched_cnt) and (matched_cnt == high + medium + low),
        },
        "distance_distribution_matched": dist_stats,
        "directional_compatibility_counts": dir_compat_counts,
        "direction_source_counts": dir_source_counts,
        "counts_by_road_classification": highway_counts,
        "audit_flags": {
            "stops_with_competing_candidates": ambiguous_cnt,
            "stops_near_divided_carriageways": divided_cnt,
            "matched_stops_above_50m": above_50_cnt,
            "terminal_and_depot_candidates": terminal_cnt,
        },
        "performance": {
            "indexed_road_segments": snapper.index.count,
            "processed_stops": total,
            "index_construction_sec": round(snapper.index.build_time_sec, 3),
            "matching_duration_sec": round(match_duration_sec, 3),
            "peak_memory_mb": round(peak_memory_mb, 2),
        },
    }

    summary_path = output_dir / "stop_snap_summary.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    # 4. outputs/stop_snap_audit_report.md
    audit_md = output_dir / "stop_snap_audit_report.md"
    _write_audit_markdown(audit_md, results, summary)

    logger.info(f"Exported stop snapping results to {output_dir}")
    return summary


def _write_audit_markdown(path: Path, results: List[StopSnapResult], summary: Dict[str, Any]) -> None:
    """Write lightweight manual audit report highlighting edge cases for review."""
    rec = summary["reconciliation"]
    dist = summary["distance_distribution_matched"]
    flags = summary["audit_flags"]

    divided_samples = [r for r in results if r.is_divided_carriageway_near][:10]
    ambiguous_samples = [r for r in results if r.is_ambiguous][:10]
    above_50_samples = [r for r in results if r.matching_status != "UNMATCHED" and (r.snap_distance_m or 0) > 50.0][:10]
    unmatched_samples = [r for r in results if r.matching_status == "UNMATCHED"][:15]
    terminal_samples = [r for r in results if r.is_terminal_candidate][:15]

    lines = [
        "# RouteRanker Task 3.3: Stop-to-Road Snapping Manual Audit Report",
        "",
        "## 1. Reconciled Matching Overview",
        f"- **Total Retained GTFS Stops:** {rec['total_retained_stops']}",
        f"- **Successfully Matched:** {rec['successfully_matched_stops']} ({rec['successfully_matched_stops']/max(1, rec['total_retained_stops'])*100:.2f}%)",
        f"  - `HIGH_CONFIDENCE`: {rec['high_confidence']}",
        f"  - `MEDIUM_CONFIDENCE`: {rec['medium_confidence']}",
        f"  - `LOW_CONFIDENCE`: {rec['low_confidence']}",
        f"- **Unmatched (`UNMATCHED`):** {rec['unmatched_stops']}",
        f"- **Reconciliation Check:** `{rec['reconciled_ok']}`",
        "",
        "## 2. Snapping Distance Distribution (Matched Stops)",
        f"- **Median:** {dist.get('median_m', 'N/A')} m | **Mean:** {dist.get('mean_m', 'N/A')} m | **Max:** {dist.get('max_m', 'N/A')} m",
        f"- **Within 15 m:** {dist.get('within_15m', 0)} | **Within 50 m:** {dist.get('within_50m', 0)} | **50–100 m Review Range:** {dist.get('between_50m_and_100m', 0)}",
        "",
        "## 3. Audit Flag Counts",
        f"- **Competing Road Candidates (Ambiguous):** {flags['stops_with_competing_candidates']}",
        f"- **Near Divided Carriageways:** {flags['stops_near_divided_carriageways']}",
        f"- **Matched Beyond 50 m (Review Range):** {flags['matched_stops_above_50m']}",
        f"- **Terminal / Depot Candidates:** {flags['terminal_and_depot_candidates']}",
        "",
        "## 4. Sample Stops Near Divided Carriageways (Top 10)",
        "| stop_id | stop_name | osm_way_id | highway | snap_dist_m | compat | heading_diff |",
        "| :--- | :--- | :--- | :--- | :---: | :--- | :---: |",
    ]
    for r in divided_samples:
        lines.append(f"| {r.stop_id} | {r.stop_name} | {r.osm_way_id} | {r.highway} | {r.snap_distance_m} | {r.directional_compatibility} | {r.heading_diff_deg} |")

    lines.extend([
        "",
        "## 5. Sample Competing-Candidate Ambiguous Stops (Top 10)",
        "| stop_id | stop_name | osm_way_id | highway | snap_dist_m | candidates_within_100m |",
        "| :--- | :--- | :--- | :--- | :---: | :---: |",
    ])
    for r in ambiguous_samples:
        lines.append(f"| {r.stop_id} | {r.stop_name} | {r.osm_way_id} | {r.highway} | {r.snap_distance_m} | {r.candidate_count_within_max} |")

    lines.extend([
        "",
        "## 6. Sample Matched Stops > 50 m (Top 10)",
        "| stop_id | stop_name | osm_way_id | highway | snap_dist_m | status |",
        "| :--- | :--- | :--- | :--- | :---: | :--- |",
    ])
    for r in above_50_samples:
        lines.append(f"| {r.stop_id} | {r.stop_name} | {r.osm_way_id} | {r.highway} | {r.snap_distance_m} | {r.matching_status} |")

    lines.extend([
        "",
        "## 7. Sample Unmatched Stops (Top 15)",
        "| stop_id | stop_name | lat | lon | nearest_road_m | reason |",
        "| :--- | :--- | :---: | :---: | :---: | :--- |",
    ])
    for r in unmatched_samples:
        lines.append(f"| {r.stop_id} | {r.stop_name} | {r.stop_lat} | {r.stop_lon} | {r.snap_distance_m} | {r.confidence_reason} |")

    lines.extend([
        "",
        "## 8. Sample Terminal & Depot Candidates Requiring Special Review (Top 15)",
        "| stop_id | stop_name | status | direction_source | snap_dist_m |",
        "| :--- | :--- | :--- | :--- | :---: |",
    ])
    for r in terminal_samples:
        lines.append(f"| {r.stop_id} | {r.stop_name} | {r.matching_status} | {r.direction_source} | {r.snap_distance_m} |")

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_stop_snapping_pipeline(
    pbf_path: Union[str, Path] = "dataset/processed/bengaluru_roads.osm.pbf",
    output_dir: Union[str, Path] = "outputs",
) -> Dict[str, Any]:
    """Execute end-to-end Task 3.3 physical road graph build + direction-aware stop snapping."""
    from routeranker.road_graph import RoadGraphBuilder

    proc = psutil.Process(os.getpid())
    config = PipelineConfig()
    snapper_config = SnapperConfig()

    # 1. Extract retained GTFS stops and shape/sequence direction evidence
    stops, evidence = extract_gtfs_stops_and_direction_evidence(config, snapper_config)

    # 2. Build physical road graph (non-destructive)
    builder = RoadGraphBuilder()
    graph, _, _, _ = builder.build_from_pbf(pbf_path)

    # 3. Index and snap stops
    snapper = StopSnapper(graph, snapper_config)
    t0 = time.time()
    results = snapper.snap_stops(stops, evidence)
    match_dur = time.time() - t0
    peak_mem = proc.memory_info().rss / (1024 * 1024)

    # 4. Export artifacts
    summary = export_snap_outputs(results, snapper, match_dur, peak_mem, output_dir=output_dir)
    return summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    summary = run_stop_snapping_pipeline()
    print(json.dumps(summary, indent=2))
