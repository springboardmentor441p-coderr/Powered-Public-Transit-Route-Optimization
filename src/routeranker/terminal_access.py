"""Terminal and depot access modelling module for RouteRanker (Milestone 3, Task 3.4).

Models evidence-based, non-destructive connectors between off-street GTFS terminals,
depots, and unmatched stops and the physical directed road network (networkx.MultiDiGraph),
preserving access restrictions and uncertainty without fabricating routable links.
"""

from collections import Counter, defaultdict, deque
import csv
from dataclasses import asdict, dataclass, field
from enum import Enum
import json
import logging
import math
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Set, Tuple, Union

import networkx as nx
import numpy as np
import osmium
import psutil
from shapely import STRtree, linestrings, points

from routeranker.config import TerminalAccessConfig
from routeranker.stop_snapper import utm43n_to_wgs84, wgs84_to_utm43n

logger = logging.getLogger(__name__)


class AccessClassification(str, Enum):
    """Five-tier evidence-based terminal access classification."""

    VERIFIED_INTERNAL_ROAD = "VERIFIED_INTERNAL_ROAD"
    VERIFIED_ENTRANCE = "VERIFIED_ENTRANCE"
    POTENTIAL_ACCESS = "POTENTIAL_ACCESS"
    UNKNOWN_ACCESS = "UNKNOWN_ACCESS"
    NO_ACCESS_EVIDENCE = "NO_ACCESS_EVIDENCE"


@dataclass(frozen=True)
class EntranceNode:
    """OSM gate or entrance node extracted for terminal access verification."""

    node_id: int
    lat: float
    lon: float
    barrier: Optional[str] = None
    entrance: Optional[str] = None
    access: Optional[str] = None
    bus: Optional[str] = None
    motor_vehicle: Optional[str] = None
    name: Optional[str] = None


@dataclass(frozen=True)
class TerminalStopCandidate:
    """Input stop record selected for terminal/depot/unmatched access modelling."""

    stop_id: str
    stop_name: str
    stop_lat: float
    stop_lon: float
    snap_status: str
    snap_distance_m: Optional[float]
    snap_osm_way_id: Optional[int]
    snap_edge_u: Optional[int]
    snap_edge_v: Optional[int]
    snap_edge_key: Optional[int]
    snap_highway: Optional[str]
    is_terminal_candidate: bool


@dataclass
class TerminalConnectorResult:
    """Non-destructive terminal access connector record for a single inspected stop."""

    stop_id: str
    stop_name: str
    stop_lat: float
    stop_lon: float
    access_classification: str
    connector_id: str
    connector_geometry_wkt: Optional[str]
    connector_length_m: Optional[float]
    relevant_osm_way_ids: str  # JSON list of relevant way IDs
    source_node_id: Optional[int]
    target_node_id: Optional[int]
    edge_key: Optional[int]
    public_road_osm_way_id: Optional[int]
    entrance_node_id: Optional[int]
    access_restrictions: str
    evidence_description: str
    confidence_classification: str  # "HIGH", "MEDIUM", "LOW", "NONE"
    manual_review_required: bool
    routable: bool
    is_terminal_candidate: bool
    prior_snap_status: str
    candidate_entrances_count: int = 0


# =============================================================================
# Lightweight OSM Gate & Entrance Extractor
# =============================================================================

_VALID_BARRIERS = {"gate", "lift_gate", "swing_gate", "entrance"}
_VALID_ENTRANCES = {"yes", "main", "exit", "service", "secondary"}


class OSMEntranceExtractor(osmium.SimpleHandler):
    """Single-pass pyosmium node handler extracting gate and entrance features."""

    def __init__(self) -> None:
        super().__init__()
        self.entrances: List[EntranceNode] = []

    def node(self, n: osmium.osm.Node) -> None:
        barrier = n.tags.get("barrier")
        entrance = n.tags.get("entrance")
        if (barrier in _VALID_BARRIERS or entrance in _VALID_ENTRANCES) and n.location.valid():
            self.entrances.append(
                EntranceNode(
                    node_id=n.id,
                    lat=n.location.lat,
                    lon=n.location.lon,
                    barrier=barrier,
                    entrance=entrance,
                    access=n.tags.get("access"),
                    bus=n.tags.get("bus"),
                    motor_vehicle=n.tags.get("motor_vehicle"),
                    name=n.tags.get("name"),
                )
            )


def extract_osm_entrances(pbf_path: Union[str, Path]) -> List[EntranceNode]:
    """Extract OSM gate/entrance nodes from a PBF file."""
    pbf_path = Path(pbf_path)
    if not pbf_path.exists():
        raise FileNotFoundError(f"OSM PBF file not found: {pbf_path}")
    t0 = time.time()
    handler = OSMEntranceExtractor()
    handler.apply_file(str(pbf_path), locations=False)
    logger.info(f"Extracted {len(handler.entrances)} OSM gate/entrance nodes in {time.time() - t0:.2f}s.")
    return handler.entrances


# =============================================================================
# Spatial Index & Graph Connectivity Helpers
# =============================================================================

_PROHIBITED_ACCESS = {"no", "private", "military", "emergency"}
_PUBLIC_ACCESS = {"yes", "permissive", "designated", "public"}


class FullRoadSpatialIndex:
    """STRtree spatial index over ALL drivable edges (public + service/private) in EPSG:32643."""

    def __init__(self, graph: nx.MultiDiGraph) -> None:
        t0 = time.time()
        self.node_utm: Dict[int, Tuple[float, float]] = {}

        node_ids: List[int] = []
        node_lats: List[float] = []
        node_lons: List[float] = []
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
                self.node_utm[nid] = (float(e_arr[idx]), float(n_arr[idx]))

        u_list: List[int] = []
        v_list: List[int] = []
        k_list: List[int] = []
        way_list: List[int] = []
        hw_list: List[str] = []
        bus_acc_list: List[bool] = []
        oneway_list: List[bool] = []
        access_list: List[Optional[str]] = []
        bus_tag_list: List[Optional[str]] = []
        service_list: List[Optional[str]] = []
        coord_pairs: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []

        for u, v, k, edata in graph.edges(keys=True, data=True):
            if u not in self.node_utm or v not in self.node_utm:
                continue
            ue, un = self.node_utm[u]
            ve, vn = self.node_utm[v]
            u_list.append(u)
            v_list.append(v)
            k_list.append(k)
            way_list.append(int(edata.get("osm_way_id", 0)))
            hw_list.append(str(edata.get("highway", "")))
            bus_acc_list.append(bool(edata.get("bus_accessible", False)))
            oneway_list.append(bool(edata.get("oneway", False)))
            access_list.append(edata.get("access"))
            bus_tag_list.append(edata.get("bus"))
            service_list.append(edata.get("service"))
            coord_pairs.append(((ue, un), (ve, vn)))

        self.count = len(u_list)
        self.edge_u = np.array(u_list, dtype=np.int64)
        self.edge_v = np.array(v_list, dtype=np.int64)
        self.edge_key = np.array(k_list, dtype=np.int64)
        self.osm_way_id = np.array(way_list, dtype=np.int64)
        self.highway = hw_list
        self.bus_accessible = np.array(bus_acc_list, dtype=bool)
        self.oneway = np.array(oneway_list, dtype=bool)
        self.access = access_list
        self.bus_tag = bus_tag_list
        self.service = service_list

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

    def project_onto_edge(self, idx: int, pe_query: float, pn_query: float) -> Tuple[float, float, float, float]:
        """Return (dist_m, proj_e, proj_n, t_param) for edge idx."""
        ue = float(self.u_e[idx])
        un = float(self.u_n[idx])
        dx = float(self.dx[idx])
        dy = float(self.dy[idx])
        lsq = float(self.len_sq[idx])
        if lsq > 1e-12:
            t = max(0.0, min(1.0, ((pe_query - ue) * dx + (pn_query - un) * dy) / lsq))
        else:
            t = 0.0
        pe = ue + t * dx
        pn = un + t * dy
        return math.hypot(pe_query - pe, pn_query - pn), pe, pn, t


# =============================================================================
# Terminal Access Modeler
# =============================================================================

class TerminalAccessModeler:
    """Evidence-based, non-destructive terminal and depot access connector generator."""

    def __init__(
        self,
        graph: nx.MultiDiGraph,
        entrances: Optional[List[EntranceNode]] = None,
        config: Optional[TerminalAccessConfig] = None,
    ) -> None:
        self.graph = graph
        self.entrances = entrances or []
        self.config = config or TerminalAccessConfig()
        self.road_index = FullRoadSpatialIndex(graph)

        # Build entrance spatial index in EPSG:32643
        if self.entrances:
            e_lats = np.array([e.lat for e in self.entrances], dtype=np.float64)
            e_lons = np.array([e.lon for e in self.entrances], dtype=np.float64)
            self.ent_e, self.ent_n = wgs84_to_utm43n(e_lats, e_lons)
            self.ent_geoms = points(np.column_stack([self.ent_e, self.ent_n]))
            self.ent_tree = STRtree(self.ent_geoms)
        else:
            self.ent_e = np.empty(0, dtype=np.float64)
            self.ent_n = np.empty(0, dtype=np.float64)
            self.ent_geoms = np.empty(0, dtype=object)
            self.ent_tree = None

    @staticmethod
    def _is_public_bus_road(highway: str, bus_accessible: bool) -> bool:
        """True if edge is a bus-accessible public street (not a service apron)."""
        return bus_accessible and highway != "service"

    def _find_path_to_public_road(
        self, start_u: int, start_v: int, max_hops: int
    ) -> Tuple[bool, Optional[int], Optional[int], List[int]]:
        """Verify via directed BFS whether an internal road connects to a bus-accessible public road.

        Respects directed edge topology (one-way edges cannot be traversed backwards).
        Returns (connected, public_target_node, public_osm_way_id, path_way_ids).
        """
        # Check if start edge's endpoints already touch a public bus-accessible road
        # We search outward from start_v (following directed edges) and also check incoming public roads to start_u
        visited: Set[int] = {start_v}
        queue: deque[Tuple[int, int, List[int]]] = deque([(start_v, 0, [])])

        while queue:
            curr, depth, way_path = queue.popleft()
            if depth >= max_hops:
                continue
            if curr not in self.graph:
                continue
            for nbr in self.graph.successors(curr):
                for k, edata in self.graph[curr][nbr].items():
                    hw = str(edata.get("highway", ""))
                    bus_acc = bool(edata.get("bus_accessible", False))
                    wid = int(edata.get("osm_way_id", 0))
                    if self._is_public_bus_road(hw, bus_acc):
                        return True, nbr, wid, way_path + [wid]
                    # Only traverse further along non-prohibited internal/service roads
                    acc = (edata.get("access") or "").lower()
                    bus_tag = (edata.get("bus") or "").lower()
                    if bus_tag == "no" or acc in ("military", "no"):
                        continue
                    if nbr not in visited:
                        visited.add(nbr)
                        queue.append((nbr, depth + 1, way_path + [wid]))

        # Also check if a public bus-accessible road enters start_u (ingress-only or two-way attachment)
        if start_u in self.graph:
            for pred in self.graph.predecessors(start_u):
                for k, edata in self.graph[pred][start_u].items():
                    hw = str(edata.get("highway", ""))
                    bus_acc = bool(edata.get("bus_accessible", False))
                    if self._is_public_bus_road(hw, bus_acc):
                        return True, start_u, int(edata.get("osm_way_id", 0)), [int(edata.get("osm_way_id", 0))]

        return False, None, None, []

    @staticmethod
    def _is_entrance_permitted(ent: EntranceNode) -> Tuple[bool, bool, str]:
        """Evaluate whether an OSM gate/entrance permits bus passage.

        Returns (is_verified_permitted, is_explicitly_prohibited, restriction_note).
        """
        bus_val = (ent.bus or "").lower()
        acc_val = (ent.access or "").lower()
        mv_val = (ent.motor_vehicle or "").lower()

        if bus_val in ("no", "private"):
            return False, True, f"bus={bus_val}"
        if bus_val in _PUBLIC_ACCESS:
            return True, False, f"bus={bus_val}"
        if acc_val in _PROHIBITED_ACCESS or mv_val in _PROHIBITED_ACCESS:
            return False, False, f"access={acc_val or mv_val}"
        if acc_val in _PUBLIC_ACCESS:
            return True, False, f"access={acc_val}"
        # Untagged gate/entrance on a terminal/road without restriction
        if ent.entrance in ("main", "yes", "service", "exit") or ent.barrier in ("gate", "lift_gate", "entrance"):
            return True, False, "unrestricted_gate_or_entrance"
        return False, False, "insufficient_entrance_tag"

    @staticmethod
    def _build_wkt_linestring(coords_latlon: List[Tuple[float, float]]) -> str:
        """Build WGS84 WKT LineString (lon lat order per OGC WKT standard)."""
        pts_str = ", ".join(f"{lon:.7f} {lat:.7f}" for lat, lon in coords_latlon)
        return f"LINESTRING ({pts_str})"

    def model_stop_access(self, candidates: List[TerminalStopCandidate]) -> List[TerminalConnectorResult]:
        """Classify terminal/depot/unmatched stops and generate evidence-backed connectors."""
        if not candidates:
            return []

        lats = np.array([c.stop_lat for c in candidates], dtype=np.float64)
        lons = np.array([c.stop_lon for c in candidates], dtype=np.float64)
        stop_e, stop_n = wgs84_to_utm43n(lats, lons)
        stop_geoms = points(np.column_stack([stop_e, stop_n]))

        # Bulk spatial queries against roads and entrances
        roads_by_stop: Dict[int, List[int]] = defaultdict(list)
        if self.road_index.tree is not None and self.road_index.count > 0:
            max_r = max(
                self.config.internal_road_search_radius_m,
                self.config.public_road_search_radius_m,
            )
            q_roads = self.road_index.tree.query(stop_geoms, predicate="dwithin", distance=max_r)
            for s_idx, e_idx in zip(q_roads[0], q_roads[1]):
                roads_by_stop[int(s_idx)].append(int(e_idx))

        entrances_by_stop: Dict[int, List[int]] = defaultdict(list)
        if self.ent_tree is not None and len(self.entrances) > 0:
            q_ent = self.ent_tree.query(
                stop_geoms, predicate="dwithin", distance=self.config.entrance_search_radius_m
            )
            for s_idx, ent_idx in zip(q_ent[0], q_ent[1]):
                entrances_by_stop[int(s_idx)].append(int(ent_idx))

        results: List[TerminalConnectorResult] = []
        for s_idx, cand in enumerate(candidates):
            se = float(stop_e[s_idx])
            sn = float(stop_n[s_idx])
            conn_id = f"TERM_CONN_{cand.stop_id}"

            road_indices = roads_by_stop.get(s_idx, [])
            ent_indices = entrances_by_stop.get(s_idx, [])

            # Evaluate nearby road edges in EPSG:32643
            nearby_edges = []
            for e_idx in road_indices:
                dist_m, pe, pn, t_param = self.road_index.project_onto_edge(e_idx, se, sn)
                if dist_m <= self.config.public_road_search_radius_m:
                    nearby_edges.append((dist_m, e_idx, pe, pn, t_param))
            nearby_edges.sort(key=lambda x: x[0])

            # Separate internal/service/private edges within internal_road_search_radius_m
            internal_edges = [
                item
                for item in nearby_edges
                if item[0] <= self.config.internal_road_search_radius_m
                and (
                    self.road_index.highway[item[1]] in ("service", "busway", "platform")
                    or not self.road_index.bus_accessible[item[1]]
                )
            ]

            # Evaluate nearby entrances
            nearby_entrances = []
            for ent_idx in ent_indices:
                d_ent = math.hypot(se - float(self.ent_e[ent_idx]), sn - float(self.ent_n[ent_idx]))
                if d_ent <= self.config.entrance_search_radius_m:
                    nearby_entrances.append((d_ent, ent_idx))
            nearby_entrances.sort(key=lambda x: x[0])

            result = self._classify_single_stop(
                cand=cand,
                conn_id=conn_id,
                se=se,
                sn=sn,
                nearby_edges=nearby_edges,
                internal_edges=internal_edges,
                nearby_entrances=nearby_entrances,
            )
            results.append(result)

        return results

    def _classify_single_stop(
        self,
        cand: TerminalStopCandidate,
        conn_id: str,
        se: float,
        sn: float,
        nearby_edges: List[Tuple[float, int, float, float, float]],
        internal_edges: List[Tuple[float, int, float, float, float]],
        nearby_entrances: List[Tuple[float, int]],
    ) -> TerminalConnectorResult:
        """Apply strict evidence-based classification rules for one candidate stop."""
        # -----------------------------------------------------------------
        # 1. Check for VERIFIED_INTERNAL_ROAD
        # -----------------------------------------------------------------
        best_potential_internal: Optional[Tuple[float, int, float, float, bool, str]] = None

        for dist_m, e_idx, pe, pn, _ in internal_edges:
            u = int(self.road_index.edge_u[e_idx])
            v = int(self.road_index.edge_v[e_idx])
            k = int(self.road_index.edge_key[e_idx])
            wid = int(self.road_index.osm_way_id[e_idx])
            hw = self.road_index.highway[e_idx]
            bus_acc = bool(self.road_index.bus_accessible[e_idx])
            acc_tag = (self.road_index.access[e_idx] or "").lower()
            bus_tag = (self.road_index.bus_tag[e_idx] or "").lower()
            svc_tag = (self.road_index.service[e_idx] or "").lower()

            # Explicit prohibition -> never routable
            if bus_tag == "no" or acc_tag in ("no", "military"):
                continue

            connected, pub_node, pub_wid, path_wids = self._find_path_to_public_road(
                u, v, self.config.max_bfs_hops_to_public_road
            )

            # Case A: Explicitly bus-accessible internal way (bus=yes, service=bus, busway, platform)
            # OR non-private service road inside a terminal/depot that connects to a public bus road
            is_explicit_bus_internal = bus_acc or svc_tag == "bus" or bus_tag in _PUBLIC_ACCESS
            is_nonprivate_terminal_service = (
                cand.is_terminal_candidate
                and hw == "service"
                and acc_tag not in _PROHIBITED_ACCESS
                and acc_tag not in ("customers", "destination")
            )

            if connected and (is_explicit_bus_internal or is_nonprivate_terminal_service):
                proj_lat, proj_lon = utm43n_to_wgs84(pe, pn)
                wkt = self._build_wkt_linestring([(cand.stop_lat, cand.stop_lon), (float(proj_lat), float(proj_lon))])
                is_routable = dist_m <= self.config.max_routable_connector_length_m
                conf = "HIGH" if is_explicit_bus_internal else "MEDIUM"
                manual_rev = (conf != "HIGH") or (dist_m > 50.0)
                way_ids = sorted(set([wid] + path_wids))
                return TerminalConnectorResult(
                    stop_id=cand.stop_id,
                    stop_name=cand.stop_name,
                    stop_lat=cand.stop_lat,
                    stop_lon=cand.stop_lon,
                    access_classification=AccessClassification.VERIFIED_INTERNAL_ROAD.value,
                    connector_id=conn_id,
                    connector_geometry_wkt=wkt,
                    connector_length_m=round(dist_m, 3),
                    relevant_osm_way_ids=json.dumps(way_ids),
                    source_node_id=u,
                    target_node_id=pub_node or v,
                    edge_key=k,
                    public_road_osm_way_id=pub_wid,
                    entrance_node_id=None,
                    access_restrictions=acc_tag or "none",
                    evidence_description=(
                        f"Connected internal road way {wid} ({hw}, service={svc_tag or 'none'}) "
                        f"at {dist_m:.1f}m reaches public road way {pub_wid} via graph topology"
                    ),
                    confidence_classification=conf,
                    manual_review_required=manual_rev,
                    routable=is_routable,
                    is_terminal_candidate=cand.is_terminal_candidate,
                    prior_snap_status=cand.snap_status,
                    candidate_entrances_count=len(nearby_entrances),
                )

            # Otherwise record as potential internal road (e.g. private or disconnected)
            if best_potential_internal is None:
                reason_tag = "disconnected_from_public_road" if not connected else f"restricted_access:{acc_tag or hw}"
                best_potential_internal = (dist_m, e_idx, pe, pn, connected, reason_tag)

        # -----------------------------------------------------------------
        # 2. Check for VERIFIED_ENTRANCE (OSM Gate / Entrance + Public Road)
        # -----------------------------------------------------------------
        best_potential_entrance: Optional[Tuple[float, int, str]] = None
        for d_ent, ent_idx in nearby_entrances:
            ent = self.entrances[ent_idx]
            permitted, prohibited, restr_note = self._is_entrance_permitted(ent)
            if prohibited:
                continue

            ee = float(self.ent_e[ent_idx])
            en = float(self.ent_n[ent_idx])

            # Check if entrance connects to a bus-accessible public road
            best_pub_edge = None
            if self.road_index.tree is not None and self.road_index.count > 0:
                ent_pt = self.ent_geoms[ent_idx]
                q_pub = self.road_index.tree.query(
                    ent_pt, predicate="dwithin", distance=self.config.entrance_to_road_snap_radius_m
                )
                for e_idx in q_pub:
                    e_idx_int = int(e_idx)
                    if self._is_public_bus_road(
                        self.road_index.highway[e_idx_int], bool(self.road_index.bus_accessible[e_idx_int])
                    ):
                        d_pub, pe, pn, _ = self.road_index.project_onto_edge(e_idx_int, ee, en)
                        if d_pub <= self.config.entrance_to_road_snap_radius_m:
                            if best_pub_edge is None or d_pub < best_pub_edge[0]:
                                best_pub_edge = (d_pub, e_idx_int, pe, pn)

            if permitted and best_pub_edge is not None:
                d_pub, e_idx, pe, pn = best_pub_edge
                total_len = d_ent + d_pub
                pub_lat, pub_lon = utm43n_to_wgs84(pe, pn)
                wkt = self._build_wkt_linestring(
                    [(cand.stop_lat, cand.stop_lon), (ent.lat, ent.lon), (float(pub_lat), float(pub_lon))]
                )
                u = int(self.road_index.edge_u[e_idx])
                v = int(self.road_index.edge_v[e_idx])
                k = int(self.road_index.edge_key[e_idx])
                pub_wid = int(self.road_index.osm_way_id[e_idx])
                is_routable = total_len <= self.config.max_routable_connector_length_m
                conf = "HIGH" if d_pub <= 5.0 else "MEDIUM"
                return TerminalConnectorResult(
                    stop_id=cand.stop_id,
                    stop_name=cand.stop_name,
                    stop_lat=cand.stop_lat,
                    stop_lon=cand.stop_lon,
                    access_classification=AccessClassification.VERIFIED_ENTRANCE.value,
                    connector_id=conn_id,
                    connector_geometry_wkt=wkt,
                    connector_length_m=round(total_len, 3),
                    relevant_osm_way_ids=json.dumps([pub_wid]),
                    source_node_id=u,
                    target_node_id=v,
                    edge_key=k,
                    public_road_osm_way_id=pub_wid,
                    entrance_node_id=ent.node_id,
                    access_restrictions=restr_note,
                    evidence_description=(
                        f"Verified OSM entrance/gate node {ent.node_id} ({ent.barrier or ent.entrance}, {restr_note}) "
                        f"at {d_ent:.1f}m linked to public road way {pub_wid} (+{d_pub:.1f}m)"
                    ),
                    confidence_classification=conf,
                    manual_review_required=(conf != "HIGH"),
                    routable=is_routable,
                    is_terminal_candidate=cand.is_terminal_candidate,
                    prior_snap_status=cand.snap_status,
                    candidate_entrances_count=len(nearby_entrances),
                )

            if best_potential_entrance is None:
                reason_ent = restr_note if not permitted else "entrance_not_linked_to_public_road"
                best_potential_entrance = (d_ent, ent_idx, reason_ent)

        # -----------------------------------------------------------------
        # 3. Check for POTENTIAL_ACCESS (Non-routable, requires manual review)
        # -----------------------------------------------------------------
        if best_potential_internal is not None:
            dist_m, e_idx, pe, pn, connected, reason_tag = best_potential_internal
            u = int(self.road_index.edge_u[e_idx])
            v = int(self.road_index.edge_v[e_idx])
            k = int(self.road_index.edge_key[e_idx])
            wid = int(self.road_index.osm_way_id[e_idx])
            acc_tag = self.road_index.access[e_idx] or "none"
            proj_lat, proj_lon = utm43n_to_wgs84(pe, pn)
            wkt = self._build_wkt_linestring([(cand.stop_lat, cand.stop_lon), (float(proj_lat), float(proj_lon))])
            return TerminalConnectorResult(
                stop_id=cand.stop_id,
                stop_name=cand.stop_name,
                stop_lat=cand.stop_lat,
                stop_lon=cand.stop_lon,
                access_classification=AccessClassification.POTENTIAL_ACCESS.value,
                connector_id=conn_id,
                connector_geometry_wkt=wkt,
                connector_length_m=round(dist_m, 3),
                relevant_osm_way_ids=json.dumps([wid]),
                source_node_id=u,
                target_node_id=v,
                edge_key=k,
                public_road_osm_way_id=None,
                entrance_node_id=None,
                access_restrictions=f"{acc_tag} ({reason_tag})",
                evidence_description=(
                    f"Potential internal road way {wid} ({self.road_index.highway[e_idx]}) at {dist_m:.1f}m, "
                    f"non-routable due to {reason_tag}"
                ),
                confidence_classification="LOW",
                manual_review_required=True,
                routable=False,
                is_terminal_candidate=cand.is_terminal_candidate,
                prior_snap_status=cand.snap_status,
                candidate_entrances_count=len(nearby_entrances),
            )

        if best_potential_entrance is not None:
            d_ent, ent_idx, reason_ent = best_potential_entrance
            ent = self.entrances[ent_idx]
            wkt = self._build_wkt_linestring([(cand.stop_lat, cand.stop_lon), (ent.lat, ent.lon)])
            return TerminalConnectorResult(
                stop_id=cand.stop_id,
                stop_name=cand.stop_name,
                stop_lat=cand.stop_lat,
                stop_lon=cand.stop_lon,
                access_classification=AccessClassification.POTENTIAL_ACCESS.value,
                connector_id=conn_id,
                connector_geometry_wkt=wkt,
                connector_length_m=round(d_ent, 3),
                relevant_osm_way_ids="[]",
                source_node_id=None,
                target_node_id=None,
                edge_key=None,
                public_road_osm_way_id=None,
                entrance_node_id=ent.node_id,
                access_restrictions=reason_ent,
                evidence_description=(
                    f"Potential OSM gate/entrance node {ent.node_id} at {d_ent:.1f}m, "
                    f"non-routable due to {reason_ent}"
                ),
                confidence_classification="LOW",
                manual_review_required=True,
                routable=False,
                is_terminal_candidate=cand.is_terminal_candidate,
                prior_snap_status=cand.snap_status,
                candidate_entrances_count=len(nearby_entrances),
            )

        # -----------------------------------------------------------------
        # 4. UNKNOWN_ACCESS vs NO_ACCESS_EVIDENCE
        # -----------------------------------------------------------------
        # Check if a bus-accessible public road exists within public_road_search_radius_m
        # (e.g., terminal stop snapped directly to roadside arterial, or off-street compound near road without gate/service road)
        public_nearby = [
            item
            for item in nearby_edges
            if self._is_public_bus_road(
                self.road_index.highway[item[1]], bool(self.road_index.bus_accessible[item[1]])
            )
        ]

        if cand.snap_status != "UNMATCHED" and public_nearby:
            dist_m, e_idx, pe, pn, _ = public_nearby[0]
            pub_wid = int(self.road_index.osm_way_id[e_idx])
            return TerminalConnectorResult(
                stop_id=cand.stop_id,
                stop_name=cand.stop_name,
                stop_lat=cand.stop_lat,
                stop_lon=cand.stop_lon,
                access_classification=AccessClassification.UNKNOWN_ACCESS.value,
                connector_id=conn_id,
                connector_geometry_wkt=None,
                connector_length_m=round(dist_m, 3),
                relevant_osm_way_ids=json.dumps([pub_wid]),
                source_node_id=int(self.road_index.edge_u[e_idx]),
                target_node_id=int(self.road_index.edge_v[e_idx]),
                edge_key=int(self.road_index.edge_key[e_idx]),
                public_road_osm_way_id=pub_wid,
                entrance_node_id=None,
                access_restrictions="unverified_offstreet_or_roadside_bay",
                evidence_description=(
                    f"Stop matched to public road way {pub_wid} at {dist_m:.1f}m in Task 3.3, "
                    f"but lacks mapped internal road or entrance gate geometry in OSM"
                ),
                confidence_classification="LOW",
                manual_review_required=True,
                routable=False,
                is_terminal_candidate=cand.is_terminal_candidate,
                prior_snap_status=cand.snap_status,
                candidate_entrances_count=len(nearby_entrances),
            )

        # Unmatched stop or no bus-accessible road / entrance evidence within search radius
        nearest_note = (
            f"Nearest public road at {public_nearby[0][0]:.1f}m without gate/internal road evidence"
            if public_nearby
            else f"No bus-accessible road within {self.config.public_road_search_radius_m}m"
        )
        return TerminalConnectorResult(
            stop_id=cand.stop_id,
            stop_name=cand.stop_name,
            stop_lat=cand.stop_lat,
            stop_lon=cand.stop_lon,
            access_classification=AccessClassification.NO_ACCESS_EVIDENCE.value,
            connector_id=conn_id,
            connector_geometry_wkt=None,
            connector_length_m=round(public_nearby[0][0], 3) if public_nearby else None,
            relevant_osm_way_ids=json.dumps([int(self.road_index.osm_way_id[public_nearby[0][1]])]) if public_nearby else "[]",
            source_node_id=None,
            target_node_id=None,
            edge_key=None,
            public_road_osm_way_id=None,
            entrance_node_id=None,
            access_restrictions="no_verified_access",
            evidence_description=nearest_note,
            confidence_classification="NONE",
            manual_review_required=True,
            routable=False,
            is_terminal_candidate=cand.is_terminal_candidate,
            prior_snap_status=cand.snap_status,
            candidate_entrances_count=len(nearby_entrances),
        )


# =============================================================================
# Pipeline Integration & Output Export
# =============================================================================

def load_terminal_and_unmatched_candidates(
    snap_results_csv: Union[str, Path] = "outputs/stop_snap_results.csv",
) -> List[TerminalStopCandidate]:
    """Load all terminal/depot candidates and unmatched stops from Task 3.3 results."""
    snap_results_csv = Path(snap_results_csv)
    if not snap_results_csv.exists():
        raise FileNotFoundError(f"Task 3.3 results CSV not found: {snap_results_csv}")

    candidates: List[TerminalStopCandidate] = []
    with open(snap_results_csv, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            is_term = row.get("is_terminal_candidate") == "True"
            status = row.get("matching_status", "")
            if is_term or status == "UNMATCHED":
                candidates.append(
                    TerminalStopCandidate(
                        stop_id=row["stop_id"],
                        stop_name=row["stop_name"],
                        stop_lat=float(row["stop_lat"]),
                        stop_lon=float(row["stop_lon"]),
                        snap_status=status,
                        snap_distance_m=float(row["snap_distance_m"]) if row.get("snap_distance_m") else None,
                        snap_osm_way_id=int(row["osm_way_id"]) if row.get("osm_way_id") else None,
                        snap_edge_u=int(row["edge_u"]) if row.get("edge_u") else None,
                        snap_edge_v=int(row["edge_v"]) if row.get("edge_v") else None,
                        snap_edge_key=int(row["edge_key"]) if row.get("edge_key") else None,
                        snap_highway=row.get("highway") or None,
                        is_terminal_candidate=is_term,
                    )
                )
    return candidates


def export_terminal_access_outputs(
    results: List[TerminalConnectorResult],
    config: TerminalAccessConfig,
    duration_sec: float,
    peak_memory_mb: float,
    total_entrances_extracted: int,
    output_dir: Union[str, Path] = "outputs",
) -> Dict[str, Any]:
    """Export terminal access CSV, reconciled JSON summary, and audit markdown report."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # 1. outputs/terminal_access_results.csv
    csv_path = output_dir / "terminal_access_results.csv"
    fieldnames = [
        "stop_id",
        "stop_name",
        "stop_lat",
        "stop_lon",
        "access_classification",
        "connector_id",
        "connector_geometry_wkt",
        "connector_length_m",
        "relevant_osm_way_ids",
        "source_node_id",
        "target_node_id",
        "edge_key",
        "public_road_osm_way_id",
        "entrance_node_id",
        "access_restrictions",
        "evidence_description",
        "confidence_classification",
        "manual_review_required",
        "routable",
        "is_terminal_candidate",
        "prior_snap_status",
        "candidate_entrances_count",
    ]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in results:
            writer.writerow(asdict(r))

    # 2. Reconciled Summary
    total = len(results)
    class_counts = dict(Counter(r.access_classification for r in results))
    verified_internal = class_counts.get(AccessClassification.VERIFIED_INTERNAL_ROAD.value, 0)
    verified_entrance = class_counts.get(AccessClassification.VERIFIED_ENTRANCE.value, 0)
    potential = class_counts.get(AccessClassification.POTENTIAL_ACCESS.value, 0)
    unknown = class_counts.get(AccessClassification.UNKNOWN_ACCESS.value, 0)
    no_evidence = class_counts.get(AccessClassification.NO_ACCESS_EVIDENCE.value, 0)

    routable_cnt = sum(1 for r in results if r.routable)
    manual_rev_cnt = sum(1 for r in results if r.manual_review_required)

    routable_dists = sorted([r.connector_length_m for r in results if r.routable and r.connector_length_m is not None])
    all_conn_dists = sorted([r.connector_length_m for r in results if r.connector_length_m is not None])

    def _dist_summary(vals: List[float]) -> Dict[str, Any]:
        if not vals:
            return {}
        arr = np.array(vals, dtype=np.float64)
        return {
            "count": len(vals),
            "min_m": round(float(np.min(arr)), 3),
            "median_m": round(float(np.median(arr)), 3),
            "mean_m": round(float(np.mean(arr)), 3),
            "max_m": round(float(np.max(arr)), 3),
        }

    reconciled_ok = total == (verified_internal + verified_entrance + potential + unknown + no_evidence)

    summary = {
        "crs": "EPSG:32643 (WGS 84 / UTM Zone 43N)",
        "engineering_parameters": {
            "internal_road_search_radius_m": config.internal_road_search_radius_m,
            "entrance_search_radius_m": config.entrance_search_radius_m,
            "entrance_to_road_snap_radius_m": config.entrance_to_road_snap_radius_m,
            "public_road_search_radius_m": config.public_road_search_radius_m,
            "max_routable_connector_length_m": config.max_routable_connector_length_m,
            "max_bfs_hops_to_public_road": config.max_bfs_hops_to_public_road,
        },
        "reconciliation": {
            "total_inspected_stops": total,
            "verified_internal_road": verified_internal,
            "verified_entrance": verified_entrance,
            "total_verified_connections": verified_internal + verified_entrance,
            "potential_access": potential,
            "unknown_access": unknown,
            "no_access_evidence": no_evidence,
            "routable_connectors": routable_cnt,
            "non_routable_records": total - routable_cnt,
            "manual_review_required": manual_rev_cnt,
            "reconciled_ok": reconciled_ok,
        },
        "routable_connector_distance_stats": _dist_summary(routable_dists),
        "all_evaluated_distance_stats": _dist_summary(all_conn_dists),
        "performance": {
            "osm_entrances_indexed": total_entrances_extracted,
            "processing_duration_sec": round(duration_sec, 3),
            "peak_memory_mb": round(peak_memory_mb, 2),
        },
    }

    summary_path = output_dir / "terminal_access_summary.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    # 3. outputs/terminal_access_audit_report.md
    audit_path = output_dir / "terminal_access_audit_report.md"
    _write_terminal_audit_md(audit_path, results, summary)
    logger.info(f"Exported terminal access outputs to {output_dir}")
    return summary


def _write_terminal_audit_md(
    path: Path, results: List[TerminalConnectorResult], summary: Dict[str, Any]
) -> None:
    """Write human-readable manual review audit report for terminal/depot access."""
    rec = summary["reconciliation"]
    lines = [
        "# RouteRanker Task 3.4: Terminal & Depot Access Audit Report",
        "",
        "## 1. Reconciled Classification Summary",
        f"- **Total Inspected Stops (Terminal/Depot OR Unmatched):** {rec['total_inspected_stops']}",
        f"- **`VERIFIED_INTERNAL_ROAD`:** {rec['verified_internal_road']}",
        f"- **`VERIFIED_ENTRANCE`:** {rec['verified_entrance']}",
        f"- **`POTENTIAL_ACCESS` (Non-Routable):** {rec['potential_access']}",
        f"- **`UNKNOWN_ACCESS` (Non-Routable):** {rec['unknown_access']}",
        f"- **`NO_ACCESS_EVIDENCE` (Non-Routable):** {rec['no_access_evidence']}",
        f"- **Routable Connectors Generated:** {rec['routable_connectors']}",
        f"- **Manual Review Required:** {rec['manual_review_required']}",
        f"- **Reconciliation Check:** `{rec['reconciled_ok']}`",
        "",
        "## 2. Sample Verified Connections (Internal Road / Entrance)",
        "| stop_id | stop_name | classification | length_m | entrance_id | public_way_id | routable |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: |",
    ]
    verified = [r for r in results if r.routable][:15]
    for r in verified:
        lines.append(
            f"| {r.stop_id} | {r.stop_name} | {r.access_classification} | {r.connector_length_m} | "
            f"{r.entrance_node_id or '-'} | {r.public_road_osm_way_id or '-'} | {r.routable} |"
        )

    lines.extend([
        "",
        "## 3. Sample Potential Access (Non-Routable, Review Needed)",
        "| stop_id | stop_name | length_m | restrictions | evidence |",
        "| :--- | :--- | :---: | :--- | :--- |",
    ])
    for r in [x for x in results if x.access_classification == AccessClassification.POTENTIAL_ACCESS.value][:15]:
        lines.append(
            f"| {r.stop_id} | {r.stop_name} | {r.connector_length_m} | {r.access_restrictions} | {r.evidence_description} |"
        )

    lines.extend([
        "",
        "## 4. Sample Unmatched / No Access Evidence Stops",
        "| stop_id | stop_name | prior_status | nearest_public_m | evidence |",
        "| :--- | :--- | :--- | :---: | :--- |",
    ])
    for r in [x for x in results if x.access_classification == AccessClassification.NO_ACCESS_EVIDENCE.value][:20]:
        lines.append(
            f"| {r.stop_id} | {r.stop_name} | {r.prior_snap_status} | {r.connector_length_m or 'N/A'} | {r.evidence_description} |"
        )

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_terminal_access_pipeline(
    pbf_path: Union[str, Path] = "dataset/processed/bengaluru_roads.osm.pbf",
    snap_results_csv: Union[str, Path] = "outputs/stop_snap_results.csv",
    output_dir: Union[str, Path] = "outputs",
) -> Dict[str, Any]:
    """Execute end-to-end Task 3.4 terminal/depot access modelling."""
    from routeranker.road_graph import RoadGraphBuilder

    proc = psutil.Process(os.getpid())
    config = TerminalAccessConfig()

    candidates = load_terminal_and_unmatched_candidates(snap_results_csv)
    entrances = extract_osm_entrances(pbf_path)

    builder = RoadGraphBuilder()
    graph, _, _, _ = builder.build_from_pbf(pbf_path)

    t0 = time.time()
    modeler = TerminalAccessModeler(graph=graph, entrances=entrances, config=config)
    results = modeler.model_stop_access(candidates)
    dur = time.time() - t0
    peak_mem = proc.memory_info().rss / (1024 * 1024)

    return export_terminal_access_outputs(
        results=results,
        config=config,
        duration_sec=dur,
        peak_memory_mb=peak_mem,
        total_entrances_extracted=len(entrances),
        output_dir=output_dir,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    summary = run_terminal_access_pipeline()
    print(json.dumps(summary, indent=2))

