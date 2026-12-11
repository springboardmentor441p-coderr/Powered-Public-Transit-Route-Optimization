"""Yen's K-shortest loopless alternative paths over the directed road network (Milestone 3, Task 3.5.3).

Extends DirectedRoadRouter and TurnRestrictionIndex to generate up to K distinct,
loopless, bus-accessible, turn-restriction-aware paths without copying the physical
MultiDiGraph, preserving parallel edge keys and incoming-way context at spur nodes.
"""

import csv
from dataclasses import asdict, dataclass, field
import heapq
import json
import logging
import math
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Set, Tuple, Union

import networkx as nx
import psutil

from routeranker.config import KShortestPathConfig, RoadRouterConfig
from routeranker.road_router import (
    DirectedRoadRouter,
    RoadRouteResult,
    RoutedEdgeSegment,
    RouteStatus,
    RoutingEndpoint,
    is_edge_eligible,
    validate_edge_length,
)
from routeranker.turn_restrictions import TurnRestrictionIndex

logger = logging.getLogger(__name__)


@dataclass
class KPathCandidate:
    """Single ranked alternative road-network path candidate."""

    candidate_id: str
    origin_id: str
    destination_id: str
    rank: int
    ordered_nodes: List[int]
    ordered_edges: List[RoutedEdgeSegment]
    osm_way_ids: List[int]
    total_distance_m: float
    edge_count: int
    node_count: int
    detour_ratio: float
    algorithm: str
    turn_restrictions_enforced: bool
    restriction_completeness_status: str
    unsupported_restrictions_encountered: List[int]
    warnings: List[str]
    runtime_ms: float
    validity_status: str


@dataclass
class KShortestPathsResult:
    """Container for K-shortest loopless paths and audit/performance telemetry."""

    origin_id: str
    destination_id: str
    origin_node: Optional[int]
    destination_node: Optional[int]
    status: str
    k_requested: int
    candidates_found: int
    candidates: List[KPathCandidate]
    rejected_candidates: List[Dict[str, Any]]
    spur_searches_executed: int
    initial_shortest_path_ms: float
    total_runtime_ms: float
    peak_memory_mb: float
    warnings: List[str] = field(default_factory=list)
    failure_reason: Optional[str] = None


def _ordered_unique_ways(edges: List[RoutedEdgeSegment]) -> List[int]:
    """Extract consecutive distinct OSM way IDs along an edge sequence."""
    ways: List[int] = []
    for e in edges:
        if e.osm_way_id is not None and (not ways or ways[-1] != e.osm_way_id):
            ways.append(int(e.osm_way_id))
    return ways


def _path_identity_key(
    edges: List[RoutedEdgeSegment], policy: str
) -> Tuple[Any, ...]:
    """Compute deterministic path deduplication key respecting parallel edge keys."""
    if policy == "OSM_WAY_SEQUENCE":
        return tuple((e.source_node, e.target_node, e.osm_way_id) for e in edges)
    return tuple((e.source_node, e.target_node, e.edge_key) for e in edges)


class YensKShortestPathFinder:
    """Yen's K-shortest loopless paths over a directed MultiDiGraph with turn restrictions."""

    ALGORITHM_NAME = "yens_k_shortest_loopless_paths"

    def __init__(
        self,
        graph: nx.MultiDiGraph,
        router_config: Optional[RoadRouterConfig] = None,
        ksp_config: Optional[KShortestPathConfig] = None,
        turn_index: Optional[TurnRestrictionIndex] = None,
    ) -> None:
        self.graph = graph
        self.router_config = router_config or RoadRouterConfig()
        self.ksp_config = ksp_config or KShortestPathConfig()
        self.turn_index = turn_index
        self.router = DirectedRoadRouter(
            graph=graph,
            config=self.router_config,
            turn_index=self.turn_index,
        )

    def _find_spur_path(
        self,
        spur_node: int,
        dst: int,
        initial_incoming_way_id: Optional[int],
        excluded_nodes: Set[int],
        excluded_edges: Set[Tuple[int, int, int]],
        max_spur_dist: Optional[float],
        initial_via_way_progress: Tuple[Tuple[int, int], ...] = (),
    ) -> Optional[Tuple[List[int], List[RoutedEdgeSegment], float, Set[int], List[str]]]:
        """Run turn-aware Dijkstra from (spur_node, initial_incoming_way_id, initial_via_way_progress) avoiding excluded nodes/edges."""
        if spur_node in excluded_nodes or dst in excluded_nodes:
            return None
        if max_spur_dist is not None and max_spur_dist < 0.0:
            return None

        enforce_turns = bool(
            self.turn_index is not None and self.turn_index.config.enforce_turn_restrictions
        )
        has_via_ways = bool(
            enforce_turns and self.turn_index is not None and self.turn_index.has_via_way_restrictions
        )

        start_state: Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]] = (
            spur_node,
            initial_incoming_way_id if enforce_turns else None,
            initial_via_way_progress if has_via_ways else (),
        )
        dist: Dict[Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]], float] = {start_state: 0.0}
        prev: Dict[
            Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]],
            Tuple[Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]], int, Dict[str, Any], float],
        ] = {}
        visited: Set[Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]]] = set()

        # Admissible A* lower-bound heuristic (only when edge lengths are true geodesic metres)
        nodes_data = self.graph.nodes
        dst_attrs = nodes_data[dst]
        use_astar = self.ksp_config.use_geodesic_astar and ("lat" in dst_attrs and "lon" in dst_attrs)
        if use_astar:
            dst_lat = float(dst_attrs["lat"])
            dst_lon = float(dst_attrs["lon"])
            cos_dst_lat = math.cos(math.radians(dst_lat))

            def _h(nid: int) -> float:
                nd = nodes_data[nid]
                la = nd.get("lat")
                lo = nd.get("lon")
                if la is None or lo is None:
                    return 0.0
                dy = (float(la) - dst_lat) * 110574.0
                dx = (float(lo) - dst_lon) * 111320.0 * cos_dst_lat
                return 0.98 * math.hypot(dx, dy)
        else:
            def _h(nid: int) -> float:
                return 0.0

        h_start = _h(spur_node)
        if max_spur_dist is not None and h_start > max_spur_dist + 1e-9:
            return None

        # Heap items: (f_score = g + h, g_dist, node_id, incoming_way_id_sort_key, state_tuple)
        pq: List[Tuple[float, float, int, int, Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]]]] = [
            (h_start, 0.0, spur_node, -1, start_state)
        ]
        warnings_set: Set[str] = set()
        adj = self.graph.adj
        found_state: Optional[Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]]] = None

        while pq:
            f_u, d_u, u, _, u_state = heapq.heappop(pq)
            if max_spur_dist is not None and f_u > max_spur_dist + 1e-9:
                break
            if u_state in visited:
                continue
            visited.add(u_state)
            if u == dst:
                found_state = u_state
                break

            _, prev_way_id, u_progress = u_state
            for v, key_dict in adj[u].items():
                # Strictly enforce looplessness: never revisit root prefix nodes or spur_node itself
                if v in excluded_nodes or v == spur_node:
                    continue

                best_by_next_way: Dict[
                    Optional[int], Tuple[float, int, Dict[str, Any]]
                ] = {}
                for k in sorted(key_dict.keys()):
                    if (u, v, k) in excluded_edges:
                        continue
                    edata = key_dict[k]
                    eligible, _ = is_edge_eligible(edata, self.router_config)
                    if not eligible:
                        continue
                    valid_len, length_m, len_err = validate_edge_length(
                        edata, self.router_config
                    )
                    if not valid_len or length_m is None:
                        if len_err and len(warnings_set) < 10:
                            warnings_set.add(f"Skipped edge ({u}->{v}, key={k}): {len_err}")
                        continue

                    curr_way_id: Optional[int] = (
                        edata.get("osm_way_id") if enforce_turns else None
                    )
                    if enforce_turns and self.turn_index is not None:
                        allowed, _ = self.turn_index.is_transition_allowed(
                            u, prev_way_id, curr_way_id
                        )
                        if not allowed:
                            continue
                        if u_progress:
                            vw_allowed, _ = self.turn_index.is_via_way_transition_allowed(
                                curr_way_id, u_progress
                            )
                            if not vw_allowed:
                                continue

                    next_key = curr_way_id if enforce_turns else None
                    cand_tuple = (length_m, k, edata)
                    prev_best = best_by_next_way.get(next_key)
                    if prev_best is None or (cand_tuple[0], cand_tuple[1]) < (
                        prev_best[0],
                        prev_best[1],
                    ):
                        best_by_next_way[next_key] = cand_tuple

                if not best_by_next_way:
                    continue

                h_v = _h(v)
                for next_way_id, (edge_len, best_k, best_edata) in best_by_next_way.items():
                    new_dist = d_u + edge_len
                    f_v = new_dist + h_v
                    if max_spur_dist is not None and f_v > max_spur_dist + 1e-9:
                        continue
                    next_progress = (
                        self.turn_index.advance_via_way_progress(prev_way_id, next_way_id, u_progress)
                        if has_via_ways and self.turn_index is not None
                        else ()
                    )
                    v_state: Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]] = (v, next_way_id, next_progress)
                    if v_state in visited:
                        continue
                    if v_state not in dist or new_dist < dist[v_state]:
                        dist[v_state] = new_dist
                        prev[v_state] = (u_state, best_k, best_edata, edge_len)
                        way_sort = next_way_id if next_way_id is not None else -1
                        heapq.heappush(pq, (f_v, new_dist, v, way_sort, v_state))

        if found_state is None:
            return None

        rev_nodes: List[int] = [dst]
        rev_edges: List[RoutedEdgeSegment] = []
        unsupported_seen: Set[int] = set()
        curr_state = found_state
        while curr_state != start_state:
            u_state_prev, k_prev, edata_prev, len_prev = prev[curr_state]
            u_prev = u_state_prev[0]
            v_curr = curr_state[0]
            if self.turn_index is not None:
                unsupported_seen.update(
                    self.turn_index.get_unsupported_at(v_curr, edata_prev.get("osm_way_id"))
                )
                unsupported_seen.update(
                    self.turn_index.get_unsupported_at(u_prev, edata_prev.get("osm_way_id"))
                )
            rev_edges.append(
                RoutedEdgeSegment(
                    source_node=u_prev,
                    target_node=v_curr,
                    edge_key=k_prev,
                    osm_way_id=edata_prev.get("osm_way_id"),
                    length_m=round(len_prev, 3),
                    highway=edata_prev.get("highway"),
                    oneway=edata_prev.get("oneway"),
                    bus_accessible=bool(edata_prev.get("bus_accessible", False)),
                    access_rule=edata_prev.get("access_rule"),
                    name=edata_prev.get("name"),
                )
            )
            rev_nodes.append(u_prev)
            curr_state = u_state_prev

        spur_nodes = list(reversed(rev_nodes))
        spur_edges = list(reversed(rev_edges))
        spur_dist = sum(e.length_m for e in spur_edges)
        return spur_nodes, spur_edges, spur_dist, unsupported_seen, sorted(warnings_set)

    def _completeness_status(self, unsupported_ids: List[int]) -> str:
        if self.turn_index is None or not self.turn_index.config.enforce_turn_restrictions:
            return "TURN_RESTRICTIONS_DISABLED"
        if unsupported_ids:
            return "VIA_NODE_ENFORCED_UNSUPPORTED_VIA_WAY_ENCOUNTERED"
        summary = self.turn_index.get_summary()
        if summary.get("unsupported_count", 0) > 0:
            return "VIA_NODE_ENFORCED_GLOBAL_UNSUPPORTED_EXIST"
        return "COMPLETE_VIA_NODE"

    def find_k_shortest_paths(
        self,
        origin: Union[int, RoutingEndpoint],
        destination: Union[int, RoutingEndpoint],
    ) -> KShortestPathsResult:
        """Execute Yen's K-shortest loopless paths algorithm."""
        t_start = time.perf_counter()
        proc = psutil.Process(os.getpid())

        orig_ep = (
            RoutingEndpoint.from_graph_node(origin)
            if isinstance(origin, int)
            else origin
        )
        dest_ep = (
            RoutingEndpoint.from_graph_node(destination)
            if isinstance(destination, int)
            else destination
        )

        # 1. Obtain initial shortest feasible path A[0]
        first_res: RoadRouteResult = self.router.find_shortest_path(orig_ep, dest_ep)
        initial_ms = first_res.runtime_ms

        if first_res.status != RouteStatus.SUCCESS.value:
            return KShortestPathsResult(
                origin_id=orig_ep.endpoint_id,
                destination_id=dest_ep.endpoint_id,
                origin_node=orig_ep.node_id,
                destination_node=dest_ep.node_id,
                status=first_res.status,
                k_requested=self.ksp_config.k,
                candidates_found=0,
                candidates=[],
                rejected_candidates=[],
                spur_searches_executed=0,
                initial_shortest_path_ms=initial_ms,
                total_runtime_ms=round((time.perf_counter() - t_start) * 1000.0, 3),
                peak_memory_mb=round(proc.memory_info().rss / (1024 * 1024), 2),
                warnings=first_res.warnings,
                failure_reason=first_res.failure_reason,
            )

        shortest_dist = first_res.total_distance_m
        # Check absolute distance bound on initial shortest path
        if (
            self.ksp_config.max_candidate_distance_m is not None
            and shortest_dist > self.ksp_config.max_candidate_distance_m
        ):
            return KShortestPathsResult(
                origin_id=orig_ep.endpoint_id,
                destination_id=dest_ep.endpoint_id,
                origin_node=orig_ep.node_id,
                destination_node=dest_ep.node_id,
                status="NO_CANDIDATES_WITHIN_MAX_DISTANCE",
                k_requested=self.ksp_config.k,
                candidates_found=0,
                candidates=[],
                rejected_candidates=[
                    {
                        "total_distance_m": shortest_dist,
                        "reason": f"Exceeds max_candidate_distance_m ({self.ksp_config.max_candidate_distance_m}m)",
                    }
                ],
                spur_searches_executed=0,
                initial_shortest_path_ms=initial_ms,
                total_runtime_ms=round((time.perf_counter() - t_start) * 1000.0, 3),
                peak_memory_mb=round(proc.memory_info().rss / (1024 * 1024), 2),
                warnings=first_res.warnings,
                failure_reason=f"Shortest path ({shortest_dist}m) exceeds max_candidate_distance_m",
            )

        # Admissible distance ceiling for pruning spur searches
        dist_limit: Optional[float] = None
        if shortest_dist > 0.0 and self.ksp_config.max_detour_ratio is not None:
            dist_limit = shortest_dist * self.ksp_config.max_detour_ratio
        if self.ksp_config.max_candidate_distance_m is not None:
            dist_limit = (
                self.ksp_config.max_candidate_distance_m
                if dist_limit is None
                else min(dist_limit, self.ksp_config.max_candidate_distance_m)
            )

        accepted: List[KPathCandidate] = [
            KPathCandidate(
                candidate_id=f"{orig_ep.endpoint_id}_to_{dest_ep.endpoint_id}_k1",
                origin_id=orig_ep.endpoint_id,
                destination_id=dest_ep.endpoint_id,
                rank=1,
                ordered_nodes=first_res.ordered_nodes,
                ordered_edges=first_res.ordered_edges,
                osm_way_ids=_ordered_unique_ways(first_res.ordered_edges),
                total_distance_m=shortest_dist,
                edge_count=first_res.edge_count,
                node_count=first_res.node_count,
                detour_ratio=1.0,
                algorithm=self.ALGORITHM_NAME,
                turn_restrictions_enforced=first_res.turn_restrictions_enforced,
                restriction_completeness_status=self._completeness_status(
                    first_res.unsupported_restrictions_encountered
                ),
                unsupported_restrictions_encountered=first_res.unsupported_restrictions_encountered,
                warnings=first_res.warnings,
                runtime_ms=initial_ms,
                validity_status="VALID",
            )
        ]

        if self.ksp_config.k <= 1 or first_res.edge_count == 0:
            return KShortestPathsResult(
                origin_id=orig_ep.endpoint_id,
                destination_id=dest_ep.endpoint_id,
                origin_node=orig_ep.node_id,
                destination_node=dest_ep.node_id,
                status=RouteStatus.SUCCESS.value,
                k_requested=self.ksp_config.k,
                candidates_found=len(accepted),
                candidates=accepted,
                rejected_candidates=[],
                spur_searches_executed=0,
                initial_shortest_path_ms=initial_ms,
                total_runtime_ms=round((time.perf_counter() - t_start) * 1000.0, 3),
                peak_memory_mb=round(proc.memory_info().rss / (1024 * 1024), 2),
                warnings=first_res.warnings,
            )

        accepted_keys: Set[Tuple[Any, ...]] = {
            _path_identity_key(
                first_res.ordered_edges, self.ksp_config.deduplication_policy
            )
        }
        # Heap B: (total_distance_m, edge_count, edge_identity_key, candidate_dict)
        potential_heap: List[Tuple[float, int, Tuple[Any, ...], Dict[str, Any]]] = []
        potential_keys: Set[Tuple[Any, ...]] = set()
        rejected_candidates: List[Dict[str, Any]] = []
        spur_searches = 0

        dst_node = int(dest_ep.node_id)  # type: ignore[arg-type]

        for k_idx in range(1, self.ksp_config.k):
            prev_path = accepted[k_idx - 1]
            prev_nodes = prev_path.ordered_nodes
            prev_edges = prev_path.ordered_edges

            max_spur_idx = len(prev_nodes) - 1
            if self.ksp_config.max_spur_nodes_per_path is not None:
                max_spur_idx = min(max_spur_idx, self.ksp_config.max_spur_nodes_per_path)

            root_dist_accum = 0.0
            for i in range(max_spur_idx):
                if (
                    self.ksp_config.max_total_spur_searches is not None
                    and spur_searches >= self.ksp_config.max_total_spur_searches
                ):
                    break

                t_spur = time.perf_counter()
                spur_node = prev_nodes[i]
                root_nodes = prev_nodes[: i + 1]
                root_edges = prev_edges[:i]
                if i > 0:
                    root_dist_accum += prev_edges[i - 1].length_m

                if dist_limit is not None and root_dist_accum > dist_limit + 1e-9:
                    break

                # Incoming OSM way and via-way progress context at spur_node
                incoming_way_at_spur = (
                    root_edges[-1].osm_way_id if i > 0 else None
                )
                initial_via_progress = (
                    self.turn_index.replay_via_way_progress(e.osm_way_id for e in root_edges)
                    if self.turn_index is not None and i > 0
                    else ()
                )

                # Exclude next edges of all previously accepted paths sharing this exact root
                excluded_edges: Set[Tuple[int, int, int]] = set()
                root_edge_id = tuple(
                    (e.source_node, e.target_node, e.edge_key) for e in root_edges
                )
                for p in accepted:
                    if len(p.ordered_edges) > i and p.ordered_nodes[: i + 1] == root_nodes:
                        p_root_id = tuple(
                            (e.source_node, e.target_node, e.edge_key)
                            for e in p.ordered_edges[:i]
                        )
                        if p_root_id == root_edge_id:
                            next_e = p.ordered_edges[i]
                            excluded_edges.add(
                                (next_e.source_node, next_e.target_node, next_e.edge_key)
                            )

                excluded_nodes: Set[int] = set(root_nodes[:-1])
                max_spur_d = (
                    (dist_limit - root_dist_accum) if dist_limit is not None else None
                )

                spur_searches += 1
                spur_res = self._find_spur_path(
                    spur_node=spur_node,
                    dst=dst_node,
                    initial_incoming_way_id=incoming_way_at_spur,
                    excluded_nodes=excluded_nodes,
                    excluded_edges=excluded_edges,
                    max_spur_dist=max_spur_d,
                    initial_via_way_progress=initial_via_progress,
                )
                if spur_res is None:
                    continue

                spur_nodes, spur_edges, spur_dist, spur_unsup, spur_warns = spur_res
                total_nodes = root_nodes[:-1] + spur_nodes
                total_edges = root_edges + spur_edges
                total_dist = round(sum(e.length_m for e in total_edges), 3)

                # Looplessness verification
                if len(set(total_nodes)) != len(total_nodes):
                    rejected_candidates.append(
                        {"total_distance_m": total_dist, "reason": "loop_detected"}
                    )
                    continue

                detour = round(total_dist / shortest_dist, 4) if shortest_dist > 0 else 1.0
                if (
                    self.ksp_config.max_detour_ratio is not None
                    and detour > self.ksp_config.max_detour_ratio
                ):
                    rejected_candidates.append(
                        {
                            "total_distance_m": total_dist,
                            "detour_ratio": detour,
                            "reason": f"exceeds_max_detour_ratio ({detour} > {self.ksp_config.max_detour_ratio})",
                        }
                    )
                    continue

                if (
                    self.ksp_config.max_candidate_distance_m is not None
                    and total_dist > self.ksp_config.max_candidate_distance_m
                ):
                    rejected_candidates.append(
                        {
                            "total_distance_m": total_dist,
                            "detour_ratio": detour,
                            "reason": f"exceeds_max_candidate_distance_m ({total_dist} > {self.ksp_config.max_candidate_distance_m})",
                        }
                    )
                    continue

                id_key = _path_identity_key(
                    total_edges, self.ksp_config.deduplication_policy
                )
                if id_key in accepted_keys or id_key in potential_keys:
                    rejected_candidates.append(
                        {
                            "total_distance_m": total_dist,
                            "detour_ratio": detour,
                            "reason": "duplicate_path_identity",
                        }
                    )
                    continue

                # Combine unsupported restriction warnings from root + spur
                all_unsup = sorted(
                    set(spur_unsup)
                    | {
                        rid
                        for e in root_edges
                        for rid in (
                            self.turn_index.get_unsupported_at(e.source_node, e.osm_way_id)
                            + self.turn_index.get_unsupported_at(e.target_node, e.osm_way_id)
                            if self.turn_index is not None
                            else []
                        )
                    }
                )
                warns = list(spur_warns)
                if all_unsup:
                    warns.append(
                        f"Path traverses {len(all_unsup)} unsupported via-way/conditional restriction(s): {all_unsup}"
                    )

                potential_keys.add(id_key)
                cand_payload = {
                    "ordered_nodes": total_nodes,
                    "ordered_edges": total_edges,
                    "total_distance_m": total_dist,
                    "detour_ratio": detour,
                    "unsupported": all_unsup,
                    "warnings": sorted(set(warns)),
                    "runtime_ms": round((time.perf_counter() - t_spur) * 1000.0, 3),
                }
                exact_tie_key = tuple(
                    (e.source_node, e.target_node, e.edge_key) for e in total_edges
                )
                heapq.heappush(
                    potential_heap,
                    (total_dist, len(total_edges), exact_tie_key, cand_payload),
                )

            # Pop next best unique candidate from B
            next_chosen = None
            while potential_heap:
                _, _, _, cand_payload = heapq.heappop(potential_heap)
                id_key = _path_identity_key(
                    cand_payload["ordered_edges"], self.ksp_config.deduplication_policy
                )
                if id_key not in accepted_keys:
                    accepted_keys.add(id_key)
                    next_chosen = cand_payload
                    break

            if next_chosen is None:
                break

            rank = len(accepted) + 1
            accepted.append(
                KPathCandidate(
                    candidate_id=f"{orig_ep.endpoint_id}_to_{dest_ep.endpoint_id}_k{rank}",
                    origin_id=orig_ep.endpoint_id,
                    destination_id=dest_ep.endpoint_id,
                    rank=rank,
                    ordered_nodes=next_chosen["ordered_nodes"],
                    ordered_edges=next_chosen["ordered_edges"],
                    osm_way_ids=_ordered_unique_ways(next_chosen["ordered_edges"]),
                    total_distance_m=next_chosen["total_distance_m"],
                    edge_count=len(next_chosen["ordered_edges"]),
                    node_count=len(next_chosen["ordered_nodes"]),
                    detour_ratio=next_chosen["detour_ratio"],
                    algorithm=self.ALGORITHM_NAME,
                    turn_restrictions_enforced=bool(
                        self.turn_index is not None
                        and self.turn_index.config.enforce_turn_restrictions
                    ),
                    restriction_completeness_status=self._completeness_status(
                        next_chosen["unsupported"]
                    ),
                    unsupported_restrictions_encountered=next_chosen["unsupported"],
                    warnings=next_chosen["warnings"],
                    runtime_ms=next_chosen["runtime_ms"],
                    validity_status="VALID",
                )
            )

        return KShortestPathsResult(
            origin_id=orig_ep.endpoint_id,
            destination_id=dest_ep.endpoint_id,
            origin_node=orig_ep.node_id,
            destination_node=dest_ep.node_id,
            status=RouteStatus.SUCCESS.value,
            k_requested=self.ksp_config.k,
            candidates_found=len(accepted),
            candidates=accepted,
            rejected_candidates=rejected_candidates,
            spur_searches_executed=spur_searches,
            initial_shortest_path_ms=initial_ms,
            total_runtime_ms=round((time.perf_counter() - t_start) * 1000.0, 3),
            peak_memory_mb=round(proc.memory_info().rss / (1024 * 1024), 2),
            warnings=sorted({w for c in accepted for w in c.warnings}),
        )


# =============================================================================
# Real Bengaluru Validation Runner
# =============================================================================

def run_k_shortest_paths_validation(
    pbf_path: Union[str, Path] = "dataset/processed/bengaluru_roads.osm.pbf",
    terminal_csv: Union[str, Path] = "outputs/terminal_access_results.csv",
    output_path: Union[str, Path] = "outputs/k_shortest_path_validation.json",
    k: int = 3,
    max_detour_ratio: float = 1.5,
) -> Dict[str, Any]:
    """Validate Yen's K-shortest loopless paths on representative Bengaluru terminal pairs."""
    from routeranker.road_graph import RoadGraphBuilder
    from routeranker.turn_restrictions import load_turn_restrictions_from_pbf

    proc = psutil.Process(os.getpid())
    turn_index = load_turn_restrictions_from_pbf(pbf_path)

    builder = RoadGraphBuilder()
    graph, _, _, _ = builder.build_from_pbf(pbf_path)

    ksp_cfg = KShortestPathConfig(k=k, max_detour_ratio=max_detour_ratio, use_geodesic_astar=True)
    finder = YensKShortestPathFinder(
        graph=graph,
        ksp_config=ksp_cfg,
        turn_index=turn_index,
    )

    with open(terminal_csv, "r", encoding="utf-8") as f:
        rows_by_id = {r["stop_id"]: r for r in csv.DictReader(f)}

    ep_bsk = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20623"], graph)
    ep_btm = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20686"], graph)
    ep_dep6 = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20741"], graph)
    ep_kbs = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20921_PF14"], graph)

    pairs = [
        ("bsk_to_btm", ep_bsk, ep_btm),
        ("btm_to_bsk", ep_btm, ep_bsk),
        ("bsk_to_depot6_indiranagara", ep_bsk, ep_dep6),
        ("bsk_to_kbs_non_routable", ep_bsk, ep_kbs),
    ]

    results_summary = []
    for label, orig, dest in pairs:
        logger.info(f"Running Yen's K-shortest paths for {label} ({orig.endpoint_id} -> {dest.endpoint_id})...")
        res = finder.find_k_shortest_paths(orig, dest)
        logger.info(f"Completed {label}: status={res.status}, found={res.candidates_found}, spurs={res.spur_searches_executed}, time={res.total_runtime_ms}ms")
        results_summary.append(
            {
                "case_label": label,
                "origin_id": res.origin_id,
                "destination_id": res.destination_id,
                "status": res.status,
                "k_requested": res.k_requested,
                "candidates_found": res.candidates_found,
                "spur_searches_executed": res.spur_searches_executed,
                "initial_shortest_path_ms": res.initial_shortest_path_ms,
                "total_runtime_ms": res.total_runtime_ms,
                "rejected_count": len(res.rejected_candidates),
                "rejected_sample": res.rejected_candidates[:10],
                "failure_reason": res.failure_reason,
                "candidates": [
                    {
                        "candidate_id": c.candidate_id,
                        "rank": c.rank,
                        "total_distance_m": c.total_distance_m,
                        "detour_ratio": c.detour_ratio,
                        "edge_count": c.edge_count,
                        "node_count": c.node_count,
                        "distinct_osm_ways_count": len(set(c.osm_way_ids)),
                        "osm_way_ids_sample": c.osm_way_ids[:15],
                        "restriction_completeness_status": c.restriction_completeness_status,
                        "unsupported_restrictions_encountered": c.unsupported_restrictions_encountered,
                        "warnings": c.warnings,
                        "validity_status": c.validity_status,
                    }
                    for c in res.candidates
                ],
            }
        )

    peak_mem = round(proc.memory_info().rss / (1024 * 1024), 2)
    payload = {
        "algorithm": YensKShortestPathFinder.ALGORITHM_NAME,
        "config": asdict(ksp_cfg),
        "peak_memory_mb": peak_mem,
        "cases": results_summary,
    }
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    with open(out_p, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    logger.info(f"Saved K-shortest paths validation to {out_p}")
    return payload


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    data = run_k_shortest_paths_validation()
    print(json.dumps(data, indent=2))

