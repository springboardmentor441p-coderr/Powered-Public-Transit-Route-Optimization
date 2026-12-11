"""Diversity-aware road path generation module for RouteRanker (Milestone 3, Task 3.5.5).

Generates genuinely distinct alternative road corridors using configurable corridor-penalty
and corridor-exclusion strategies over the directed MultiDiGraph, preserving one-way
directionality, bus-accessibility, terminal ingress/egress rules, and via-node turn
restrictions, then integrates directly with CandidateCorridorFilter.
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

from routeranker.candidate_filter import (
    CandidateCorridorFilter,
    FilteredCandidatesResult,
)
from routeranker.config import (
    CandidateFilterConfig,
    DiversePathConfig,
    RoadRouterConfig,
)
from routeranker.k_shortest_paths import KPathCandidate, _ordered_unique_ways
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
class DiversePathGenerationResult:
    """Complete output of diversity-aware candidate generation and filtering."""

    origin_id: str
    destination_id: str
    origin_node: Optional[int]
    destination_node: Optional[int]
    status: str
    strategy: str
    baseline_distance_m: Optional[float]
    search_attempts_executed: int
    candidates_generated_count: int
    candidates_retained_count: int
    candidates_rejected_count: int
    retained_candidates: List[KPathCandidate]
    filtered_result: Optional[FilteredCandidatesResult]
    search_failures: List[Dict[str, Any]]
    duplicate_rejections: List[Dict[str, Any]]
    total_runtime_ms: float
    peak_memory_mb: float
    warnings: List[str] = field(default_factory=list)
    failure_reason: Optional[str] = None


class DiversePathGenerator:
    """Generates diverse, feasible, turn-restriction-aware road corridors."""

    ALGORITHM_NAME = "diversity_aware_penalized_dijkstra"

    def __init__(
        self,
        graph: nx.MultiDiGraph,
        router_config: Optional[RoadRouterConfig] = None,
        diverse_config: Optional[DiversePathConfig] = None,
        filter_config: Optional[CandidateFilterConfig] = None,
        turn_index: Optional[TurnRestrictionIndex] = None,
    ) -> None:
        self.graph = graph
        self.router_config = router_config or RoadRouterConfig()
        self.diverse_config = diverse_config or DiversePathConfig()
        self.filter_config = filter_config or CandidateFilterConfig(
            max_symmetric_overlap_ratio=self.diverse_config.max_symmetric_overlap_ratio,
            min_unique_corridor_distance_m=self.diverse_config.min_unique_corridor_distance_m,
            max_retained_candidates=self.diverse_config.target_candidate_count,
        )
        self.turn_index = turn_index
        self.router = DirectedRoadRouter(
            graph=graph,
            config=self.router_config,
            turn_index=self.turn_index,
        )
        self.corridor_filter = CandidateCorridorFilter(config=self.filter_config)

    def _penalty_key(self, u: int, v: int, k: int, way_id: Optional[int]) -> Tuple[Any, ...]:
        scope = self.diverse_config.segment_penalty_scope
        if scope == "OSM_WAY" and way_id is not None:
            return ("WAY", int(way_id))
        if scope == "DIRECTED_EDGE_KEY":
            return ("EDGE_KEY", u, v, k)
        # Default: "DIRECTED_EDGE" — distinguishes opposing directions & separate divided carriageways
        return ("EDGE", u, v)

    def _find_constrained_path(
        self,
        src: int,
        dst: int,
        penalized_segments: Dict[Tuple[Any, ...], float],
        excluded_edges: Set[Tuple[int, int, int]],
        max_actual_distance_m: Optional[float],
    ) -> Optional[Tuple[List[int], List[RoutedEdgeSegment], float, float, Set[int], List[str]]]:
        """Run turn-aware Dijkstra tracking both penalized search cost and true physical distance."""
        enforce_turns = bool(
            self.turn_index is not None and self.turn_index.config.enforce_turn_restrictions
        )
        has_via_ways = bool(
            enforce_turns and self.turn_index is not None and self.turn_index.has_via_way_restrictions
        )

        nodes_data = self.graph.nodes
        dst_attrs = nodes_data[dst]
        use_astar = self.diverse_config.use_geodesic_astar and (
            "lat" in dst_attrs and "lon" in dst_attrs
        )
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

        start_state: Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]] = (src, None, ())
        best_pen_cost: Dict[Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]], float] = {start_state: 0.0}
        prev: Dict[
            Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]],
            Tuple[Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]], int, Dict[str, Any], float],
        ] = {}
        visited: Set[Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]]] = set()

        h_start = _h(src)
        if max_actual_distance_m is not None and h_start > max_actual_distance_m + 1e-9:
            return None

        # Heap: (f_pen = pen_cost + h, pen_cost, actual_dist, node_id, way_sort, state)
        pq: List[Tuple[float, float, float, int, int, Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]]]] = [
            (h_start, 0.0, 0.0, src, -1, start_state)
        ]
        warnings_set: Set[str] = set()
        adj = self.graph.adj
        found_state: Optional[Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]]] = None
        found_pen_cost = 0.0

        while pq:
            f_u, pen_u, act_u, u, _, u_state = heapq.heappop(pq)
            if u_state in visited:
                continue
            visited.add(u_state)
            if u == dst:
                found_state = u_state
                found_pen_cost = pen_u
                break

            _, prev_way_id, u_progress = u_state
            for v, key_dict in adj[u].items():
                best_by_next_way: Dict[
                    Optional[int], Tuple[float, float, int, Dict[str, Any]]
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

                    curr_way_id: Optional[int] = edata.get("osm_way_id")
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

                    p_key = self._penalty_key(u, v, k, curr_way_id)
                    mult = penalized_segments.get(p_key, 1.0)
                    pen_edge_cost = length_m * mult

                    next_key = curr_way_id if enforce_turns else None
                    cand_tuple = (pen_edge_cost, length_m, k, edata)
                    prev_best = best_by_next_way.get(next_key)
                    if prev_best is None or (cand_tuple[0], cand_tuple[1], cand_tuple[2]) < (
                        prev_best[0],
                        prev_best[1],
                        prev_best[2],
                    ):
                        best_by_next_way[next_key] = cand_tuple

                if not best_by_next_way:
                    continue

                h_v = _h(v)
                for next_way_id, (pen_len, act_len, best_k, best_edata) in best_by_next_way.items():
                    new_act = act_u + act_len
                    if max_actual_distance_m is not None and (new_act + h_v) > max_actual_distance_m + 1e-9:
                        continue
                    new_pen = pen_u + pen_len
                    next_progress = (
                        self.turn_index.advance_via_way_progress(prev_way_id, next_way_id, u_progress)
                        if has_via_ways and self.turn_index is not None
                        else ()
                    )
                    v_state: Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]] = (v, next_way_id, next_progress)
                    if v_state in visited:
                        continue
                    if v_state not in best_pen_cost or new_pen < best_pen_cost[v_state]:
                        best_pen_cost[v_state] = new_pen
                        prev[v_state] = (u_state, best_k, best_edata, act_len)
                        way_sort = next_way_id if next_way_id is not None else -1
                        heapq.heappush(pq, (new_pen + h_v, new_pen, new_act, v, way_sort, v_state))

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

        ordered_nodes = list(reversed(rev_nodes))
        ordered_edges = list(reversed(rev_edges))
        actual_dist_m = round(sum(e.length_m for e in ordered_edges), 3)
        return ordered_nodes, ordered_edges, actual_dist_m, round(found_pen_cost, 3), unsupported_seen, sorted(warnings_set)

    def _completeness_status(self, unsupported_ids: List[int]) -> str:
        if self.turn_index is None or not self.turn_index.config.enforce_turn_restrictions:
            return "TURN_RESTRICTIONS_DISABLED"
        if unsupported_ids:
            return "VIA_NODE_ENFORCED_UNSUPPORTED_VIA_WAY_ENCOUNTERED"
        if self.turn_index.get_summary().get("unsupported_count", 0) > 0:
            return "VIA_NODE_ENFORCED_GLOBAL_UNSUPPORTED_EXIST"
        return "COMPLETE_VIA_NODE"

    def _select_interior_exclusions(self, edges: List[RoutedEdgeSegment]) -> Set[Tuple[int, int, int]]:
        """Select interior edges of a path to exclude while preserving terminal approaches."""
        n = len(edges)
        if n == 0:
            return set()
        if n <= 2:
            # Exclude only the first edge if no interior exists
            return {(edges[0].source_node, edges[0].target_node, edges[0].edge_key)}
        frac = max(0.1, min(0.9, self.diverse_config.exclusion_interior_fraction))
        count = max(1, int(round(n * frac)))
        start_idx = max(1, (n - count) // 2)
        end_idx = min(n - 1, start_idx + count)
        return {(e.source_node, e.target_node, e.edge_key) for e in edges[start_idx:end_idx]}

    def generate_diverse_paths(
        self,
        origin: Union[int, RoutingEndpoint],
        destination: Union[int, RoutingEndpoint],
    ) -> DiversePathGenerationResult:
        """Generate up to target_candidate_count diverse corridors and filter via CandidateCorridorFilter."""
        t0 = time.perf_counter()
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

        # 1. Baseline shortest feasible path
        base_res: RoadRouteResult = self.router.find_shortest_path(orig_ep, dest_ep)
        if base_res.status != RouteStatus.SUCCESS.value:
            return DiversePathGenerationResult(
                origin_id=orig_ep.endpoint_id,
                destination_id=dest_ep.endpoint_id,
                origin_node=orig_ep.node_id,
                destination_node=dest_ep.node_id,
                status=base_res.status,
                strategy=self.diverse_config.strategy,
                baseline_distance_m=None,
                search_attempts_executed=0,
                candidates_generated_count=0,
                candidates_retained_count=0,
                candidates_rejected_count=0,
                retained_candidates=[],
                filtered_result=None,
                search_failures=[],
                duplicate_rejections=[],
                total_runtime_ms=round((time.perf_counter() - t0) * 1000.0, 3),
                peak_memory_mb=round(proc.memory_info().rss / (1024 * 1024), 2),
                warnings=base_res.warnings,
                failure_reason=base_res.failure_reason,
            )

        shortest_dist = base_res.total_distance_m
        max_actual_dist = (
            shortest_dist * self.diverse_config.max_detour_ratio
            if shortest_dist > 0.0 and self.diverse_config.max_detour_ratio is not None
            else None
        )

        base_cand = KPathCandidate(
            candidate_id=f"{orig_ep.endpoint_id}_to_{dest_ep.endpoint_id}_d1",
            origin_id=orig_ep.endpoint_id,
            destination_id=dest_ep.endpoint_id,
            rank=1,
            ordered_nodes=base_res.ordered_nodes,
            ordered_edges=base_res.ordered_edges,
            osm_way_ids=_ordered_unique_ways(base_res.ordered_edges),
            total_distance_m=shortest_dist,
            edge_count=base_res.edge_count,
            node_count=base_res.node_count,
            detour_ratio=1.0,
            algorithm=self.ALGORITHM_NAME,
            turn_restrictions_enforced=base_res.turn_restrictions_enforced,
            restriction_completeness_status=self._completeness_status(
                base_res.unsupported_restrictions_encountered
            ),
            unsupported_restrictions_encountered=base_res.unsupported_restrictions_encountered,
            warnings=base_res.warnings,
            runtime_ms=base_res.runtime_ms,
            validity_status="VALID",
        )

        generated: List[KPathCandidate] = [base_cand]
        seen_edge_sigs: Set[Tuple[Tuple[int, int, int], ...]] = {
            tuple((e.source_node, e.target_node, e.edge_key) for e in base_cand.ordered_edges)
        }

        search_failures: List[Dict[str, Any]] = []
        duplicate_rejections: List[Dict[str, Any]] = []
        attempts_executed = 0

        if self.diverse_config.target_candidate_count > 1 and base_res.edge_count > 0:
            src_node = int(orig_ep.node_id)  # type: ignore[arg-type]
            dst_node = int(dest_ep.node_id)  # type: ignore[arg-type]

            penalized_segments: Dict[Tuple[Any, ...], float] = {}
            excluded_edges: Set[Tuple[int, int, int]] = set()
            current_mult = self.diverse_config.corridor_penalty_multiplier
            last_edges = base_cand.ordered_edges

            for attempt in range(1, self.diverse_config.max_search_attempts + 1):
                attempts_executed += 1
                t_att = time.perf_counter()

                if self.diverse_config.strategy in ("CORRIDOR_PENALTY", "HYBRID"):
                    for e in last_edges:
                        pk = self._penalty_key(e.source_node, e.target_node, e.edge_key, e.osm_way_id)
                        penalized_segments[pk] = max(penalized_segments.get(pk, 1.0), current_mult)
                if self.diverse_config.strategy == "CORRIDOR_EXCLUSION":
                    excluded_edges.update(self._select_interior_exclusions(last_edges))

                res_tuple = self._find_constrained_path(
                    src=src_node,
                    dst=dst_node,
                    penalized_segments=penalized_segments,
                    excluded_edges=excluded_edges,
                    max_actual_distance_m=max_actual_dist,
                )

                if res_tuple is None:
                    search_failures.append(
                        {
                            "attempt": attempt,
                            "strategy": self.diverse_config.strategy,
                            "reason": "no_feasible_path_within_detour_or_exclusions",
                        }
                    )
                    if self.diverse_config.strategy == "CORRIDOR_EXCLUSION":
                        break
                    current_mult *= self.diverse_config.penalty_escalation_factor
                    continue

                nodes, edges, act_dist, pen_cost, unsup_set, warns = res_tuple

                # Loopless check
                if len(set(nodes)) != len(nodes):
                    search_failures.append(
                        {"attempt": attempt, "reason": "loop_detected_rejected"}
                    )
                    current_mult *= self.diverse_config.penalty_escalation_factor
                    continue

                detour = round(act_dist / shortest_dist, 4) if shortest_dist > 0 else 1.0
                if (
                    self.diverse_config.max_detour_ratio is not None
                    and detour > self.diverse_config.max_detour_ratio
                ):
                    search_failures.append(
                        {
                            "attempt": attempt,
                            "actual_distance_m": act_dist,
                            "detour_ratio": detour,
                            "reason": f"exceeds_max_detour_ratio ({detour} > {self.diverse_config.max_detour_ratio})",
                        }
                    )
                    break

                sig = tuple((e.source_node, e.target_node, e.edge_key) for e in edges)
                if sig in seen_edge_sigs:
                    duplicate_rejections.append(
                        {
                            "attempt": attempt,
                            "actual_distance_m": act_dist,
                            "penalized_cost": pen_cost,
                            "reason": "exact_duplicate_path",
                        }
                    )
                    last_edges = edges
                    current_mult *= self.diverse_config.penalty_escalation_factor
                    continue

                seen_edge_sigs.add(sig)
                unsup_list = sorted(unsup_set)
                all_warns = list(warns)
                if unsup_list:
                    all_warns.append(
                        f"Path traverses {len(unsup_list)} unsupported via-way/conditional restriction(s): {unsup_list}"
                    )

                cand_idx = len(generated) + 1
                new_cand = KPathCandidate(
                    candidate_id=f"{orig_ep.endpoint_id}_to_{dest_ep.endpoint_id}_d{cand_idx}",
                    origin_id=orig_ep.endpoint_id,
                    destination_id=dest_ep.endpoint_id,
                    rank=cand_idx,
                    ordered_nodes=nodes,
                    ordered_edges=edges,
                    osm_way_ids=_ordered_unique_ways(edges),
                    total_distance_m=act_dist,
                    edge_count=len(edges),
                    node_count=len(nodes),
                    detour_ratio=detour,
                    algorithm=self.ALGORITHM_NAME,
                    turn_restrictions_enforced=bool(
                        self.turn_index is not None
                        and self.turn_index.config.enforce_turn_restrictions
                    ),
                    restriction_completeness_status=self._completeness_status(unsup_list),
                    unsupported_restrictions_encountered=unsup_list,
                    warnings=sorted(set(all_warns)),
                    runtime_ms=round((time.perf_counter() - t_att) * 1000.0, 3),
                    validity_status="VALID",
                )
                generated.append(new_cand)
                last_edges = edges

                # Check if we already have target_candidate_count diverse corridors
                interim_filter = self.corridor_filter.filter_candidates(
                    generated, origin_id=orig_ep.endpoint_id, destination_id=dest_ep.endpoint_id
                )
                if interim_filter.candidates_retained_count >= self.diverse_config.target_candidate_count:
                    break
                # Escalate multiplier moderately for next distinct corridor
                current_mult *= self.diverse_config.penalty_escalation_factor

        # Final diversity filtering via CandidateCorridorFilter
        filtered = self.corridor_filter.filter_candidates(
            generated, origin_id=orig_ep.endpoint_id, destination_id=dest_ep.endpoint_id
        )

        retained = list(filtered.retained_candidates)
        if not self.diverse_config.prioritize_diversity:
            retained.sort(key=lambda c: (c.total_distance_m, c.rank))

        return DiversePathGenerationResult(
            origin_id=orig_ep.endpoint_id,
            destination_id=dest_ep.endpoint_id,
            origin_node=orig_ep.node_id,
            destination_node=dest_ep.node_id,
            status=RouteStatus.SUCCESS.value,
            strategy=self.diverse_config.strategy,
            baseline_distance_m=shortest_dist,
            search_attempts_executed=attempts_executed,
            candidates_generated_count=len(generated),
            candidates_retained_count=len(retained),
            candidates_rejected_count=filtered.candidates_rejected_count + len(duplicate_rejections),
            retained_candidates=retained,
            filtered_result=filtered,
            search_failures=search_failures,
            duplicate_rejections=duplicate_rejections,
            total_runtime_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            peak_memory_mb=round(proc.memory_info().rss / (1024 * 1024), 2),
            warnings=filtered.warnings,
        )


# =============================================================================
# Real Bengaluru Validation Runner
# =============================================================================

def run_diverse_path_validation(
    pbf_path: Union[str, Path] = "dataset/processed/bengaluru_roads.osm.pbf",
    terminal_csv: Union[str, Path] = "outputs/terminal_access_results.csv",
    output_path: Union[str, Path] = "outputs/diverse_path_generation_validation.json",
) -> Dict[str, Any]:
    """Run diversity-aware candidate generation on the 3 Bengaluru O-D terminal pairs."""
    from routeranker.road_graph import RoadGraphBuilder
    from routeranker.turn_restrictions import load_turn_restrictions_from_pbf

    proc = psutil.Process(os.getpid())
    turn_index = load_turn_restrictions_from_pbf(pbf_path)
    builder = RoadGraphBuilder()
    graph, _, _, _ = builder.build_from_pbf(pbf_path)

    diverse_cfg = DiversePathConfig(
        target_candidate_count=3,
        max_detour_ratio=1.5,
        strategy="CORRIDOR_PENALTY",
        corridor_penalty_multiplier=3.0,
        penalty_escalation_factor=1.5,
        max_search_attempts=8,
        use_geodesic_astar=True,
    )
    generator = DiversePathGenerator(
        graph=graph,
        diverse_config=diverse_cfg,
        turn_index=turn_index,
    )

    with open(terminal_csv, "r", encoding="utf-8") as f:
        rows_by_id = {r["stop_id"]: r for r in csv.DictReader(f)}

    ep_bsk = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20623"], graph)
    ep_btm = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20686"], graph)
    ep_dep6 = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20741"], graph)

    pairs = [
        ("bsk_to_btm", ep_bsk, ep_btm),
        ("btm_to_bsk", ep_btm, ep_bsk),
        ("bsk_to_depot6_indiranagara", ep_bsk, ep_dep6),
    ]

    case_results = []
    for label, orig, dest in pairs:
        logger.info(f"Generating diverse paths for {label} ({orig.endpoint_id} -> {dest.endpoint_id})...")
        res = generator.generate_diverse_paths(orig, dest)
        logger.info(
            f"Completed {label}: generated={res.candidates_generated_count}, "
            f"retained={res.candidates_retained_count}, attempts={res.search_attempts_executed}, "
            f"time={res.total_runtime_ms}ms"
        )
        filt = res.filtered_result
        case_results.append(
            {
                "case_label": label,
                "origin_id": res.origin_id,
                "destination_id": res.destination_id,
                "status": res.status,
                "baseline_distance_m": res.baseline_distance_m,
                "search_attempts_executed": res.search_attempts_executed,
                "candidates_generated_count": res.candidates_generated_count,
                "candidates_retained_count": res.candidates_retained_count,
                "candidates_rejected_count": res.candidates_rejected_count,
                "total_runtime_ms": res.total_runtime_ms,
                "warnings": res.warnings,
                "retained_candidates": [
                    {
                        "candidate_id": c.candidate_id,
                        "rank": c.rank,
                        "total_distance_m": c.total_distance_m,
                        "detour_ratio": c.detour_ratio,
                        "edge_count": c.edge_count,
                        "distinct_osm_ways_count": len(set(c.osm_way_ids)),
                        "restriction_completeness_status": c.restriction_completeness_status,
                        "unsupported_restrictions_encountered": c.unsupported_restrictions_encountered,
                    }
                    for c in res.retained_candidates
                ],
                "rejected_by_filter": [asdict(r) for r in filt.rejected_records] if filt else [],
                "duplicate_rejections": res.duplicate_rejections,
                "search_failures": res.search_failures,
                "pairwise_metrics": [asdict(m) for m in filt.pairwise_metrics] if filt else [],
            }
        )

    peak_mem = round(proc.memory_info().rss / (1024 * 1024), 2)
    payload = {
        "algorithm": DiversePathGenerator.ALGORITHM_NAME,
        "config": asdict(diverse_cfg),
        "filter_config": asdict(generator.filter_config),
        "peak_memory_mb": peak_mem,
        "cases": case_results,
    }
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    with open(out_p, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    logger.info(f"Saved diverse path generation validation to {out_p}")
    return payload


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    data = run_diverse_path_validation()
    print(json.dumps(data, indent=2))

