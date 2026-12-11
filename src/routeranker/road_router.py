"""Directed road-network routing foundation for RouteRanker (Milestone 3, Task 3.5.1).

Provides deterministic, access-aware shortest-path routing over the physical
networkx.MultiDiGraph without copying the graph, preserving parallel edge keys,
respecting one-way directionality, validating physical edge lengths, and enforcing
Task 3.4 terminal connector routability and ingress/egress semantics.
"""

import csv
from dataclasses import asdict, dataclass, field
from enum import Enum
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

from routeranker.config import RoadRouterConfig
from routeranker.turn_restrictions import TurnRestrictionIndex

logger = logging.getLogger(__name__)

_PROHIBITED_ACCESS_VALUES = {"no", "private", "military", "emergency"}
_PUBLIC_BUS_VALUES = {"yes", "designated", "permissive"}
_VERIFIED_CONNECTOR_CLASSES = {"VERIFIED_INTERNAL_ROAD", "VERIFIED_ENTRANCE"}


class RouteStatus(str, Enum):
    """Explicit outcome statuses for directed road-network routing."""

    SUCCESS = "SUCCESS"
    ORIGIN_NOT_FOUND = "ORIGIN_NOT_FOUND"
    DESTINATION_NOT_FOUND = "DESTINATION_NOT_FOUND"
    NON_ROUTABLE_CONNECTOR = "NON_ROUTABLE_CONNECTOR"
    EGRESS_NOT_PERMITTED = "EGRESS_NOT_PERMITTED"
    INGRESS_NOT_PERMITTED = "INGRESS_NOT_PERMITTED"
    UNREACHABLE = "UNREACHABLE"
    INVALID_GRAPH_DATA = "INVALID_GRAPH_DATA"


@dataclass(frozen=True)
class RoutingEndpoint:
    """Represents a routing origin or destination (graph node or terminal connector)."""

    endpoint_id: str
    kind: str  # "GRAPH_NODE" or "TERMINAL_CONNECTOR"
    node_id: Optional[int]
    routable: bool = True
    access_classification: Optional[str] = None
    allows_egress: bool = True
    allows_ingress: bool = True
    connector_id: Optional[str] = None
    connector_length_m: Optional[float] = None
    public_road_osm_way_id: Optional[int] = None
    failure_detail: Optional[str] = None

    @classmethod
    def from_graph_node(cls, node_id: int, endpoint_id: Optional[str] = None) -> "RoutingEndpoint":
        """Create an endpoint directly referencing a physical road graph node."""
        return cls(
            endpoint_id=endpoint_id or str(node_id),
            kind="GRAPH_NODE",
            node_id=node_id,
            routable=True,
            allows_egress=True,
            allows_ingress=True,
        )

    @classmethod
    def from_terminal_csv_row(
        cls,
        row: Dict[str, str],
        graph: Optional[nx.MultiDiGraph] = None,
    ) -> "RoutingEndpoint":
        """Create a TerminalConnectorEndpoint from a Task 3.4 terminal_access_results.csv row.

        Determines explicit ingress/egress capability from the actual directed graph
        topology rather than assuming bidirectional terminal access.
        """
        stop_id = row["stop_id"]
        cls_name = row["access_classification"]
        is_routable = row["routable"] == "True" and cls_name in _VERIFIED_CONNECTOR_CLASSES
        conn_id = row.get("connector_id") or f"TERM_CONN_{stop_id}"
        conn_len = float(row["connector_length_m"]) if row.get("connector_length_m") else None
        pub_wid = int(row["public_road_osm_way_id"]) if row.get("public_road_osm_way_id") else None

        src_node = int(row["source_node_id"]) if row.get("source_node_id") else None
        tgt_node = int(row["target_node_id"]) if row.get("target_node_id") else None

        if not is_routable or tgt_node is None:
            return cls(
                endpoint_id=stop_id,
                kind="TERMINAL_CONNECTOR",
                node_id=None,
                routable=False,
                access_classification=cls_name,
                allows_egress=False,
                allows_ingress=False,
                connector_id=conn_id,
                connector_length_m=conn_len,
                public_road_osm_way_id=pub_wid,
                failure_detail=f"Connector {conn_id} is non-routable (classification={cls_name})",
            )

        # Evaluate explicit directed egress/ingress at target_node_id on the physical graph
        allows_egress = True
        allows_ingress = True
        if graph is not None and tgt_node in graph:
            has_outgoing_pub = any(
                d.get("bus_accessible") and d.get("highway") != "service"
                for nbr in graph.successors(tgt_node)
                for _, d in graph[tgt_node][nbr].items()
            )
            has_incoming_pub = any(
                d.get("bus_accessible") and d.get("highway") != "service"
                for pred in graph.predecessors(tgt_node)
                for _, d in graph[pred][tgt_node].items()
            )
            allows_egress = has_outgoing_pub
            allows_ingress = has_incoming_pub or has_outgoing_pub

        return cls(
            endpoint_id=stop_id,
            kind="TERMINAL_CONNECTOR",
            node_id=tgt_node,
            routable=True,
            access_classification=cls_name,
            allows_egress=allows_egress,
            allows_ingress=allows_ingress,
            connector_id=conn_id,
            connector_length_m=conn_len,
            public_road_osm_way_id=pub_wid,
        )


@dataclass(frozen=True)
class RoutedEdgeSegment:
    """Single directed edge traversal in a reconstructed MultiDiGraph path."""

    source_node: int
    target_node: int
    edge_key: int
    osm_way_id: Optional[int]
    length_m: float
    highway: Optional[str]
    oneway: Optional[bool]
    bus_accessible: bool
    access_rule: Optional[str]
    name: Optional[str]


@dataclass
class RoadRouteResult:
    """Structured output for a directed road-network shortest-path query."""

    origin_id: str
    destination_id: str
    origin_node: Optional[int]
    destination_node: Optional[int]
    status: str
    ordered_nodes: List[int]
    ordered_edges: List[RoutedEdgeSegment]
    total_distance_m: float
    edge_count: int
    node_count: int
    algorithm: str
    routing_config: Dict[str, Any]
    warnings: List[str] = field(default_factory=list)
    failure_reason: Optional[str] = None
    runtime_ms: float = 0.0
    turn_restrictions_enforced: bool = False
    blocked_transitions_count: int = 0
    unsupported_restrictions_encountered: List[int] = field(default_factory=list)


# =============================================================================
# Edge Eligibility & Cost Validation
# =============================================================================

def validate_edge_length(edata: Dict[str, Any], config: RoadRouterConfig) -> Tuple[bool, Optional[float], Optional[str]]:
    """Validate that an edge's physical length_m exists, is finite, and is strictly positive."""
    val = edata.get("length_m")
    if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
        return False, None, "missing_or_non_numeric_length_m"
    length_f = float(val)
    if not math.isfinite(length_f):
        return False, None, "non_finite_length_m"
    if length_f <= config.min_valid_edge_length_m:
        return False, None, f"non_positive_length_m:{length_f}"
    if length_f > config.max_valid_edge_length_m:
        return False, None, f"excessive_length_m:{length_f}"
    return True, length_f, None


def is_edge_eligible(edata: Dict[str, Any], config: RoadRouterConfig) -> Tuple[bool, Optional[str]]:
    """Determine whether a directed MultiDiGraph edge is eligible for bus routing.

    Handles missing attributes conservatively: edges without explicit bus_accessible=True
    are rejected when config.require_bus_accessible is True.
    """
    bus_tag = (edata.get("bus") or "").strip().lower()
    psv_tag = (edata.get("psv") or "").strip().lower()
    if bus_tag in ("no", "private") or psv_tag in ("no", "private"):
        return False, "explicit_bus_prohibition"

    bus_acc = edata.get("bus_accessible")
    if config.require_bus_accessible and bus_acc is not True:
        return False, "bus_accessible_not_true"

    # Explicit bus permissions override general restrictions on drivable ways
    has_explicit_bus = bus_tag in _PUBLIC_BUS_VALUES or psv_tag in _PUBLIC_BUS_VALUES
    if not has_explicit_bus:
        acc_tag = (edata.get("access") or "").strip().lower()
        mv_tag = (edata.get("motor_vehicle") or "").strip().lower()
        v_tag = (edata.get("vehicle") or "").strip().lower()
        if acc_tag in _PROHIBITED_ACCESS_VALUES or mv_tag in _PROHIBITED_ACCESS_VALUES or v_tag in _PROHIBITED_ACCESS_VALUES:
            return False, "restricted_access_tag"

        hw = (edata.get("highway") or "").strip().lower()
        if hw == "service" and not config.allow_service_without_bus_tag:
            svc = (edata.get("service") or "").strip().lower()
            if svc != "bus":
                return False, "service_road_without_bus_tag"

    return True, None


# =============================================================================
# Directed MultiDiGraph Router
# =============================================================================

class DirectedRoadRouter:
    """Access-aware directed shortest-path router over a networkx.MultiDiGraph."""

    ALGORITHM_NAME = "directed_multidigraph_dijkstra"

    def __init__(
        self,
        graph: nx.MultiDiGraph,
        config: Optional[RoadRouterConfig] = None,
        turn_index: Optional[TurnRestrictionIndex] = None,
    ) -> None:
        if not isinstance(graph, nx.MultiDiGraph):
            raise TypeError(f"DirectedRoadRouter requires a networkx.MultiDiGraph, got {type(graph).__name__}")
        self.graph = graph
        self.config = config or RoadRouterConfig()
        self.turn_index = turn_index

    def _validate_endpoints(
        self, origin: RoutingEndpoint, destination: RoutingEndpoint
    ) -> Optional[RoadRouteResult]:
        """Validate endpoint routability, ingress/egress permissions, and graph presence."""
        cfg_dict = asdict(self.config)

        def _fail(status: RouteStatus, reason: str) -> RoadRouteResult:
            return RoadRouteResult(
                origin_id=origin.endpoint_id,
                destination_id=destination.endpoint_id,
                origin_node=origin.node_id,
                destination_node=destination.node_id,
                status=status.value,
                ordered_nodes=[],
                ordered_edges=[],
                total_distance_m=0.0,
                edge_count=0,
                node_count=0,
                algorithm=self.ALGORITHM_NAME,
                routing_config=cfg_dict,
                warnings=[],
                failure_reason=reason,
                runtime_ms=0.0,
            )

        if not origin.routable:
            return _fail(
                RouteStatus.NON_ROUTABLE_CONNECTOR,
                origin.failure_detail or f"Origin {origin.endpoint_id} is non-routable",
            )
        if not destination.routable:
            return _fail(
                RouteStatus.NON_ROUTABLE_CONNECTOR,
                destination.failure_detail or f"Destination {destination.endpoint_id} is non-routable",
            )
        if not origin.allows_egress:
            return _fail(
                RouteStatus.EGRESS_NOT_PERMITTED,
                f"Origin {origin.endpoint_id} is ingress-only and does not permit egress",
            )
        if not destination.allows_ingress:
            return _fail(
                RouteStatus.INGRESS_NOT_PERMITTED,
                f"Destination {destination.endpoint_id} is egress-only and does not permit ingress",
            )
        if origin.node_id is None or origin.node_id not in self.graph:
            return _fail(
                RouteStatus.ORIGIN_NOT_FOUND,
                f"Origin node {origin.node_id} not found in physical road graph",
            )
        if destination.node_id is None or destination.node_id not in self.graph:
            return _fail(
                RouteStatus.DESTINATION_NOT_FOUND,
                f"Destination node {destination.node_id} not found in physical road graph",
            )
        return None

    def find_shortest_path(
        self,
        origin: Union[int, RoutingEndpoint],
        destination: Union[int, RoutingEndpoint],
    ) -> RoadRouteResult:
        """Find minimum-distance feasible directed path preserving parallel edge keys."""
        t0 = time.perf_counter()
        orig_ep = RoutingEndpoint.from_graph_node(origin) if isinstance(origin, int) else origin
        dest_ep = RoutingEndpoint.from_graph_node(destination) if isinstance(destination, int) else destination

        invalid_res = self._validate_endpoints(orig_ep, dest_ep)
        if invalid_res is not None:
            invalid_res.runtime_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return invalid_res

        src = int(orig_ep.node_id)  # type: ignore[arg-type]
        dst = int(dest_ep.node_id)  # type: ignore[arg-type]
        cfg_dict = asdict(self.config)

        if src == dst:
            return RoadRouteResult(
                origin_id=orig_ep.endpoint_id,
                destination_id=dest_ep.endpoint_id,
                origin_node=src,
                destination_node=dst,
                status=RouteStatus.SUCCESS.value,
                ordered_nodes=[src],
                ordered_edges=[],
                total_distance_m=0.0,
                edge_count=0,
                node_count=1,
                algorithm=self.ALGORITHM_NAME,
                routing_config=cfg_dict,
                warnings=[],
                failure_reason=None,
                runtime_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            )

        enforce_turns = bool(self.turn_index is not None and self.turn_index.config.enforce_turn_restrictions)
        has_via_ways = bool(enforce_turns and self.turn_index is not None and self.turn_index.has_via_way_restrictions)

        # Deterministic state-space Dijkstra over directed MultiDiGraph without copying the graph.
        # State is (node_id, incoming_osm_way_id, via_way_progress) when turn restrictions are enforced.
        start_state: Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]] = (src, None, ())
        dist: Dict[Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]], float] = {start_state: 0.0}
        prev: Dict[
            Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]],
            Tuple[Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]], int, Dict[str, Any], float],
        ] = {}
        visited: Set[Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]]] = set()
        # Heap items: (cumulative_dist, node_id, incoming_way_id_sort_key, state_tuple)
        pq: List[Tuple[float, int, int, Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]]]] = [(0.0, src, -1, start_state)]
        warnings_set: Set[str] = set()
        blocked_count = 0
        unsupported_seen: Set[int] = set()

        adj = self.graph.adj
        found_state: Optional[Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]]] = None

        while pq:
            d_u, u, _, u_state = heapq.heappop(pq)
            if u_state in visited:
                continue
            visited.add(u_state)
            if u == dst:
                found_state = u_state
                break

            _, prev_way_id, u_progress = u_state

            # Deterministic neighbor iteration
            for v, key_dict in adj[u].items():
                # Group minimum-length eligible edge per distinct next_way_id when turn restrictions are enforced
                best_by_next_way: Dict[Optional[int], Tuple[float, int, Dict[str, Any]]] = {}
                for k in sorted(key_dict.keys()):
                    edata = key_dict[k]
                    eligible, _ = is_edge_eligible(edata, self.config)
                    if not eligible:
                        continue
                    valid_len, length_m, len_err = validate_edge_length(edata, self.config)
                    if not valid_len or length_m is None:
                        if len_err and len(warnings_set) < 20:
                            warnings_set.add(f"Skipped edge ({u}->{v}, key={k}): {len_err}")
                        continue

                    curr_way_id: Optional[int] = edata.get("osm_way_id") if enforce_turns else None
                    if enforce_turns and self.turn_index is not None:
                        allowed, _ = self.turn_index.is_transition_allowed(u, prev_way_id, curr_way_id)
                        if not allowed:
                            blocked_count += 1
                            continue
                        if u_progress:
                            vw_allowed, _ = self.turn_index.is_via_way_transition_allowed(curr_way_id, u_progress)
                            if not vw_allowed:
                                blocked_count += 1
                                continue

                    next_key = curr_way_id if enforce_turns else None
                    cand_tuple = (length_m, k, edata)
                    prev_best = best_by_next_way.get(next_key)
                    if prev_best is None or (cand_tuple[0], cand_tuple[1]) < (prev_best[0], prev_best[1]):
                        best_by_next_way[next_key] = cand_tuple

                for next_way_id, (edge_len, best_k, best_edata) in best_by_next_way.items():
                    next_progress = (
                        self.turn_index.advance_via_way_progress(prev_way_id, next_way_id, u_progress)
                        if has_via_ways and self.turn_index is not None
                        else ()
                    )
                    v_state: Tuple[int, Optional[int], Tuple[Tuple[int, int], ...]] = (v, next_way_id, next_progress)
                    if v_state in visited:
                        continue
                    new_dist = d_u + edge_len
                    if v_state not in dist or new_dist < dist[v_state]:
                        dist[v_state] = new_dist
                        prev[v_state] = (u_state, best_k, best_edata, edge_len)
                        way_sort = next_way_id if next_way_id is not None else -1
                        heapq.heappush(pq, (new_dist, v, way_sort, v_state))

        runtime_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        if found_state is None:
            return RoadRouteResult(
                origin_id=orig_ep.endpoint_id,
                destination_id=dest_ep.endpoint_id,
                origin_node=src,
                destination_node=dst,
                status=RouteStatus.UNREACHABLE.value,
                ordered_nodes=[],
                ordered_edges=[],
                total_distance_m=0.0,
                edge_count=0,
                node_count=0,
                algorithm=self.ALGORITHM_NAME,
                routing_config=cfg_dict,
                warnings=sorted(warnings_set),
                failure_reason=f"No feasible bus-accessible directed path from {src} to {dst}",
                runtime_ms=runtime_ms,
                turn_restrictions_enforced=enforce_turns,
                blocked_transitions_count=blocked_count,
                unsupported_restrictions_encountered=[],
            )

        # Reconstruct node and exact MultiDiGraph edge sequences
        rev_nodes: List[int] = [dst]
        rev_edges: List[RoutedEdgeSegment] = []
        curr_state = found_state
        while curr_state != start_state:
            u_state_prev, k_prev, edata_prev, len_prev = prev[curr_state]
            u_prev = u_state_prev[0]
            v_curr = curr_state[0]
            if self.turn_index is not None:
                unsupported_seen.update(self.turn_index.get_unsupported_at(v_curr, edata_prev.get("osm_way_id")))
                unsupported_seen.update(self.turn_index.get_unsupported_at(u_prev, edata_prev.get("osm_way_id")))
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
        total_dist = round(sum(e.length_m for e in ordered_edges), 3)

        if unsupported_seen:
            warnings_set.add(
                f"Path traverses {len(unsupported_seen)} unsupported via-way/conditional restriction(s): {sorted(unsupported_seen)}"
            )

        return RoadRouteResult(
            origin_id=orig_ep.endpoint_id,
            destination_id=dest_ep.endpoint_id,
            origin_node=src,
            destination_node=dst,
            status=RouteStatus.SUCCESS.value,
            ordered_nodes=ordered_nodes,
            ordered_edges=ordered_edges,
            total_distance_m=total_dist,
            edge_count=len(ordered_edges),
            node_count=len(ordered_nodes),
            algorithm=self.ALGORITHM_NAME,
            routing_config=cfg_dict,
            warnings=sorted(warnings_set),
            failure_reason=None,
            runtime_ms=runtime_ms,
            turn_restrictions_enforced=enforce_turns,
            blocked_transitions_count=blocked_count,
            unsupported_restrictions_encountered=sorted(unsupported_seen),
        )


# =============================================================================
# Representative Real Terminal-Pair Validation
# =============================================================================

def run_road_router_validation(
    pbf_path: Union[str, Path] = "dataset/processed/bengaluru_roads.osm.pbf",
    terminal_csv: Union[str, Path] = "outputs/terminal_access_results.csv",
    output_path: Union[str, Path] = "outputs/road_router_validation.json",
) -> Dict[str, Any]:
    """Validate DirectedRoadRouter on representative real Bengaluru terminal pairs."""
    from routeranker.road_graph import RoadGraphBuilder

    proc = psutil.Process(os.getpid())
    builder = RoadGraphBuilder()
    graph, _, _, _ = builder.build_from_pbf(pbf_path)
    router = DirectedRoadRouter(graph)

    with open(terminal_csv, "r", encoding="utf-8") as f:
        rows_by_id = {r["stop_id"]: r for r in csv.DictReader(f)}

    # Build endpoints from real Task 3.4 outputs
    ep_bsk = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20623"], graph)  # Banashankari Bus Station (verified)
    ep_btm = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20686"], graph)  # Kuvempunagara Bus Station BTM (verified)
    ep_kbs = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20921_PF14"], graph)  # KBS Majestic (POTENTIAL_ACCESS, non-routable)
    ep_bsf = RoutingEndpoint.from_terminal_csv_row(rows_by_id["30211"], graph)  # BSF Yelahanka (NO_ACCESS_EVIDENCE, non-routable)

    # Identify an actual ingress-only verified terminal connector (allows_egress=False)
    ingress_only_ep: Optional[RoutingEndpoint] = None
    for r in rows_by_id.values():
        if r["routable"] == "True":
            ep_cand = RoutingEndpoint.from_terminal_csv_row(r, graph)
            if not ep_cand.allows_egress and ep_cand.allows_ingress:
                ingress_only_ep = ep_cand
                break

    # Identify a disconnected graph node outside the largest SCC
    largest_scc = max(nx.strongly_connected_components(graph), key=len)
    isolated_node: Optional[int] = None
    for n in graph.nodes():
        if n not in largest_scc and graph.out_degree(n) == 0:
            isolated_node = int(n)
            break

    pairs_to_test: List[Tuple[str, RoutingEndpoint, RoutingEndpoint]] = [
        ("verified_bidirectional_fwd_bsk_to_btm", ep_bsk, ep_btm),
        ("verified_bidirectional_rev_btm_to_bsk", ep_btm, ep_bsk),
        ("non_routable_potential_access_kbs", ep_bsk, ep_kbs),
        ("non_routable_no_access_bsf", ep_bsk, ep_bsf),
    ]

    if ingress_only_ep is not None:
        pairs_to_test.append(("ingress_only_as_destination_allowed", ep_bsk, ingress_only_ep))
        pairs_to_test.append(("ingress_only_as_origin_rejected", ingress_only_ep, ep_bsk))

    if isolated_node is not None:
        pairs_to_test.append(
            ("physically_disconnected_unreachable", ep_bsk, RoutingEndpoint.from_graph_node(isolated_node))
        )

    validation_cases = []
    for label, orig, dest in pairs_to_test:
        res = router.find_shortest_path(orig, dest)
        validation_cases.append(
            {
                "case_label": label,
                "origin_id": res.origin_id,
                "destination_id": res.destination_id,
                "origin_node": res.origin_node,
                "destination_node": res.destination_node,
                "status": res.status,
                "total_distance_m": res.total_distance_m,
                "edge_count": res.edge_count,
                "node_count": res.node_count,
                "runtime_ms": res.runtime_ms,
                "failure_reason": res.failure_reason,
                "sample_first_edge": asdict(res.ordered_edges[0]) if res.ordered_edges else None,
                "sample_last_edge": asdict(res.ordered_edges[-1]) if res.ordered_edges else None,
            }
        )

    peak_mem = round(proc.memory_info().rss / (1024 * 1024), 2)
    output_data = {
        "graph_nodes": graph.number_of_nodes(),
        "graph_edges": graph.number_of_edges(),
        "algorithm": DirectedRoadRouter.ALGORITHM_NAME,
        "peak_memory_mb": peak_mem,
        "cases": validation_cases,
    }

    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    with open(out_p, "w", encoding="utf-8") as f:
        json.dump(output_data, f, indent=2)

    logger.info(f"Saved road router validation to {out_p}")
    return output_data


def run_turn_aware_validation(
    pbf_path: Union[str, Path] = "dataset/processed/bengaluru_roads.osm.pbf",
    terminal_csv: Union[str, Path] = "outputs/terminal_access_results.csv",
    audit_output_path: Union[str, Path] = "outputs/turn_restriction_audit.json",
    validation_output_path: Union[str, Path] = "outputs/turn_aware_router_validation.json",
) -> Dict[str, Any]:
    """Compare Task 3.5.1 node-based routing against Task 3.5.2 turn-aware routing."""
    from routeranker.road_graph import RoadGraphBuilder
    from routeranker.turn_restrictions import (
        export_turn_restriction_audit,
        load_turn_restrictions_from_pbf,
    )

    proc = psutil.Process(os.getpid())
    turn_index = load_turn_restrictions_from_pbf(pbf_path)
    audit = export_turn_restriction_audit(turn_index, audit_output_path)

    builder = RoadGraphBuilder()
    graph, _, _, _ = builder.build_from_pbf(pbf_path)

    router_baseline = DirectedRoadRouter(graph, turn_index=None)
    router_turn_aware = DirectedRoadRouter(graph, turn_index=turn_index)

    with open(terminal_csv, "r", encoding="utf-8") as f:
        rows_by_id = {r["stop_id"]: r for r in csv.DictReader(f)}

    ep_bsk = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20623"], graph)
    ep_btm = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20686"], graph)
    ep_dep6 = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20741"], graph)
    ep_dep16 = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20746"], graph)
    ep_kbs = RoutingEndpoint.from_terminal_csv_row(rows_by_id["20921_PF14"], graph)

    # Find an isolated node for unreachable comparison
    largest_scc = max(nx.strongly_connected_components(graph), key=len)
    isolated_node = next(int(n) for n in graph.nodes() if n not in largest_scc and graph.out_degree(n) == 0)

    pairs = [
        ("bsk_to_btm", ep_bsk, ep_btm),
        ("btm_to_bsk", ep_btm, ep_bsk),
        ("bsk_to_depot6_indiranagara", ep_bsk, ep_dep6),
        ("depot16_to_depot6", ep_dep16, ep_dep6),
        ("bsk_to_kbs_non_routable", ep_bsk, ep_kbs),
        ("bsk_to_isolated_unreachable", ep_bsk, RoutingEndpoint.from_graph_node(isolated_node)),
    ]

    comparisons = []
    for label, orig, dest in pairs:
        r_base = router_baseline.find_shortest_path(orig, dest)
        r_turn = router_turn_aware.find_shortest_path(orig, dest)
        comparisons.append(
            {
                "case_label": label,
                "origin_id": r_turn.origin_id,
                "destination_id": r_turn.destination_id,
                "baseline_status": r_base.status,
                "baseline_distance_m": r_base.total_distance_m,
                "baseline_edges": r_base.edge_count,
                "baseline_runtime_ms": r_base.runtime_ms,
                "turn_aware_status": r_turn.status,
                "turn_aware_distance_m": r_turn.total_distance_m,
                "turn_aware_edges": r_turn.edge_count,
                "turn_aware_runtime_ms": r_turn.runtime_ms,
                "distance_delta_m": round(r_turn.total_distance_m - r_base.total_distance_m, 3),
                "blocked_transitions_count": r_turn.blocked_transitions_count,
                "unsupported_restrictions_encountered": r_turn.unsupported_restrictions_encountered,
                "warnings": r_turn.warnings,
            }
        )

    peak_mem = round(proc.memory_info().rss / (1024 * 1024), 2)
    validation = {
        "turn_restriction_summary": audit["summary"],
        "peak_memory_mb": peak_mem,
        "comparisons": comparisons,
    }
    out_v = Path(validation_output_path)
    out_v.parent.mkdir(parents=True, exist_ok=True)
    with open(out_v, "w", encoding="utf-8") as f:
        json.dump(validation, f, indent=2)
    logger.info(f"Saved turn-aware router validation to {out_v}")
    return validation


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    data = run_turn_aware_validation()
    print(json.dumps(data, indent=2))

