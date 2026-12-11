"""Network-level coverage, connectivity, structure, and quality metrics (Milestone 4.7.1)."""

from collections import Counter
from dataclasses import dataclass, field
from statistics import median
from typing import Dict, List, Mapping, Optional, Set, Tuple
import networkx as nx

from routeranker.scenarios.models import NetworkRouteSpec


@dataclass(frozen=True)
class NetworkMetricsSnapshot:
    """Auditable network-level structure and schedule-derived metrics (non-operational)."""

    # Coverage
    unique_stops_served: int
    stop_coverage_ratio: float
    route_coverage_count: int
    unserved_stops_count: int
    newly_served_stops: List[str] = field(default_factory=list)
    lost_stop_coverage: List[str] = field(default_factory=list)

    # Connectivity (over transit stop-route directed graph)
    weakly_connected_components: int = 0
    strongly_connected_components: int = 0
    largest_component_ratio: float = 0.0
    reachability_pairs_ratio: float = 0.0
    disconnected_route_segments_count: int = 0

    # Route structure (explicitly schedule-derived where applicable)
    route_count: int = 0
    pattern_count: int = 0
    scheduled_trips: float = 0.0
    scheduled_vkt_km: float = 0.0  # Schedule-derived VKT, NOT observed vehicle movement
    average_route_length_km: float = 0.0
    median_route_length_km: float = 0.0
    mean_route_overlap_ratio: float = 0.0
    corridor_redundancy_ratio: float = 0.0

    # Network quality (None when denominator is 0 / unavailable)
    incomplete_route_patterns: int = 0
    road_access_uncertainty_ratio: Optional[float] = None
    terminal_access_issues: int = 0
    turn_restriction_compliant_ratio: Optional[float] = None
    route_geometry_quality_ratio: Optional[float] = None
    unavailable_metrics: Dict[str, str] = field(default_factory=dict)

    # Provenance & notes
    schedule_metrics_note: str = (
        "scheduled_trips and scheduled_vkt_km are derived from static GTFS schedules, not observed operations."
    )


def compute_network_metrics(
    routes: Mapping[str, NetworkRouteSpec],
    all_stop_ids: Optional[Set[str]] = None,
    baseline_stops: Optional[Set[str]] = None,
) -> NetworkMetricsSnapshot:
    """Compute network coverage, connectivity, route structure, and quality indicators."""
    route_list = list(routes.values())
    served_stops: Set[str] = set()
    stop_graph = nx.DiGraph()
    edge_counts: Counter[Tuple[int, int, int]] = Counter()
    total_edge_traversals = 0
    disconnected_segs = 0

    lengths_km: List[float] = []
    sched_trips = 0.0
    sched_vkt_km = 0.0
    incomplete_cnt = 0
    terminal_issues = 0
    compliant_cnt = 0
    total_edges = 0
    non_bus_edges = 0

    for r in route_list:
        for sid in r.ordered_stop_ids:
            served_stops.add(sid)
            stop_graph.add_node(sid)
        for i in range(len(r.ordered_stop_ids) - 1):
            stop_graph.add_edge(r.ordered_stop_ids[i], r.ordered_stop_ids[i + 1])

        dist_km = r.distance_m / 1000.0
        lengths_km.append(dist_km)
        sched_trips += r.scheduled_trips_per_day
        sched_vkt_km += dist_km * r.scheduled_trips_per_day

        if not r.is_complete_topology:
            incomplete_cnt += 1
        if not r.terminal_verified:
            terminal_issues += 1
        if r.restriction_compliant:
            compliant_cnt += 1

        for i, e in enumerate(r.edges):
            total_edges += 1
            if not e.bus_accessible:
                non_bus_edges += 1
            edge_counts[(e.u, e.v, e.key)] += 1
            total_edge_traversals += 1
            if i < len(r.edges) - 1 and e.v != r.edges[i + 1].u:
                disconnected_segs += 1

    universe = set(all_stop_ids) if all_stop_ids is not None else set(served_stops)
    universe |= served_stops
    total_universe = len(universe)
    stop_cov_ratio = round(len(served_stops) / total_universe, 4) if total_universe > 0 else 0.0
    unserved_cnt = max(0, total_universe - len(universe & served_stops))

    newly_served = sorted(served_stops - baseline_stops) if baseline_stops is not None else []
    lost_cov = sorted(baseline_stops - served_stops) if baseline_stops is not None else []

    # Connectivity on directed transit stop graph
    n_nodes = stop_graph.number_of_nodes()
    if n_nodes > 0:
        wcc = nx.number_weakly_connected_components(stop_graph)
        sccs = list(nx.strongly_connected_components(stop_graph))
        scc_cnt = len(sccs)
        wcc_sizes = [len(c) for c in nx.weakly_connected_components(stop_graph)]
        largest_comp_ratio = round(max(wcc_sizes) / n_nodes, 4)
        if n_nodes > 1:
            reachable_pairs = sum(len(nx.descendants(stop_graph, u)) for u in stop_graph.nodes())
            reach_ratio = round(reachable_pairs / (n_nodes * (n_nodes - 1)), 4)
        else:
            reach_ratio = 1.0
    else:
        wcc = 0
        scc_cnt = 0
        largest_comp_ratio = 0.0
        reach_ratio = 0.0

    # Route overlap & corridor redundancy over exact directed (u, v, key) segments
    shared_edges = sum(1 for _, c in edge_counts.items() if c > 1)
    unique_edges = len(edge_counts)
    corridor_redundancy = (
        round((total_edge_traversals - unique_edges) / total_edge_traversals, 4)
        if total_edge_traversals > 0
        else 0.0
    )
    mean_overlap = round(shared_edges / unique_edges, 4) if unique_edges > 0 else 0.0

    n_routes = len(route_list)
    avg_len = round(sum(lengths_km) / n_routes, 4) if n_routes > 0 else 0.0
    med_len = round(float(median(lengths_km)), 4) if lengths_km else 0.0

    unavailable: Dict[str, str] = {}
    if total_edges > 0:
        road_unc: Optional[float] = round(non_bus_edges / total_edges, 4)
    else:
        road_unc = None
        unavailable["road_access_uncertainty_ratio"] = "No directed road edges in scenario."

    if n_routes > 0:
        turn_ratio: Optional[float] = round(compliant_cnt / n_routes, 4)
        geom_quality: Optional[float] = round((n_routes - incomplete_cnt) / n_routes, 4)
    else:
        turn_ratio = None
        geom_quality = None
        unavailable["turn_restriction_compliant_ratio"] = "No routes in scenario."
        unavailable["route_geometry_quality_ratio"] = "No routes in scenario."

    return NetworkMetricsSnapshot(
        unique_stops_served=len(served_stops),
        stop_coverage_ratio=stop_cov_ratio,
        route_coverage_count=n_routes,
        unserved_stops_count=unserved_cnt,
        newly_served_stops=newly_served,
        lost_stop_coverage=lost_cov,
        weakly_connected_components=wcc,
        strongly_connected_components=scc_cnt,
        largest_component_ratio=largest_comp_ratio,
        reachability_pairs_ratio=reach_ratio,
        disconnected_route_segments_count=disconnected_segs,
        route_count=n_routes,
        pattern_count=len({r.pattern_id for r in route_list}),
        scheduled_trips=round(sched_trips, 2),
        scheduled_vkt_km=round(sched_vkt_km, 2),
        average_route_length_km=avg_len,
        median_route_length_km=med_len,
        mean_route_overlap_ratio=mean_overlap,
        corridor_redundancy_ratio=corridor_redundancy,
        incomplete_route_patterns=incomplete_cnt,
        road_access_uncertainty_ratio=road_unc,
        terminal_access_issues=terminal_issues,
        turn_restriction_compliant_ratio=turn_ratio,
        route_geometry_quality_ratio=geom_quality,
        unavailable_metrics=unavailable,
    )
