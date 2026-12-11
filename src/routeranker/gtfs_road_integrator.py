"""GTFS route-pattern to physical road-network integration module (Milestone 3, Task 3.6.1).

Resolves GTFS stops to directed road-network endpoints using Task 3.3 snapping and
Task 3.4 terminal connector evidence, routes consecutive stop pairs via Task 3.5.1/3.5.2
turn-aware Dijkstra, generates segment-level diverse alternatives via Task 3.5.5,
verifies endpoint continuity, and compares reconstructed road geometry against GTFS shapes
in EPSG:32643 metres.
"""

from collections import defaultdict
import csv
from dataclasses import asdict, dataclass, field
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
from shapely import LineString, points

from routeranker.config import DiversePathConfig, GTFSIntegrationConfig, PipelineConfig
from routeranker.diverse_path_generator import DiversePathGenerator
from routeranker.road_router import (
    DirectedRoadRouter,
    RoadRouteResult,
    RoutedEdgeSegment,
    RouteStatus,
    RoutingEndpoint,
)
from routeranker.route_patterns import RoutePattern, extract_urban_route_patterns
from routeranker.stop_snapper import wgs84_to_utm43n
from routeranker.turn_restrictions import TurnRestrictionIndex

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class StopEndpointResolution:
    """Audit record for resolving a single GTFS stop to a road routing endpoint."""

    stop_id: str
    stop_name: str
    resolution_source: str  # "TERMINAL_CONNECTOR", "ROAD_SNAP", "UNRESOLVED"
    routable: bool
    endpoint: Optional[RoutingEndpoint]
    snap_status: Optional[str]
    snap_distance_m: Optional[float]
    directional_compatibility: Optional[str]
    terminal_classification: Optional[str]
    allows_egress: bool
    allows_ingress: bool
    rejection_reason: Optional[str]
    manual_review_required: bool = False
    has_valid_road_snap_but_unresolved_terminal: bool = False


@dataclass
class SegmentIntegrationResult:
    """Road routing and optional alternative generation result for one consecutive stop pair."""

    segment_index: int
    from_stop_id: str
    to_stop_id: str
    status: str
    origin_node: Optional[int]
    destination_node: Optional[int]
    baseline_distance_m: float
    baseline_edge_count: int
    ordered_nodes: List[int]
    ordered_edges: List[RoutedEdgeSegment]
    turn_restrictions_enforced: bool
    unsupported_restrictions_encountered: List[int]
    warnings: List[str]
    failure_reason: Optional[str]
    alternative_candidates_count: int = 0
    alternative_distances_m: List[float] = field(default_factory=list)
    alternative_max_overlap: Optional[float] = None


@dataclass
class ShapeComparisonResult:
    """Bidirectional, length-weighted comparison between road geometry and GTFS shape in EPSG:32643."""

    shape_id: Optional[str]
    status: str  # "COMPARED", "MISSING_SHAPE", "INCOMPLETE_ROUTE_SKIPPED"
    gtfs_shape_length_m: Optional[float]
    reconstructed_road_length_m: Optional[float]
    length_diff_m: Optional[float]
    length_ratio: Optional[float]
    relative_length_diff_pct: Optional[float]
    shape_coverage_by_road_pct: Optional[float]
    road_coverage_by_shape_pct: Optional[float]
    coverage_tolerance_m: float
    mean_deviation_m: Optional[float]
    median_deviation_m: Optional[float]
    p95_deviation_m: Optional[float]
    max_deviation_m: Optional[float]
    shape_to_road_mean_m: Optional[float] = None
    shape_to_road_median_m: Optional[float] = None
    shape_to_road_p95_m: Optional[float] = None
    shape_to_road_max_m: Optional[float] = None
    repeated_physical_distance_m: float = 0.0
    has_redundant_loop_or_backtrack: bool = False
    has_reversed_progression: bool = False
    has_large_gap: bool = False


@dataclass(frozen=True)
class RouteValidationStatus:
    """Explicit 7-dimension route validation model separating topology from operational approval."""

    topology_status: str  # "COMPLETE_TOPOLOGY", "INCOMPLETE_TOPOLOGY"
    endpoint_status: str  # "ALL_ENDPOINTS_ROUTABLE", "HAS_UNRESOLVED_ENDPOINTS"
    geometry_status: str  # "CONTINUOUS_GEOMETRY", "DISCONTINUOUS_OR_MISSING", "CONTINUOUS_WITH_BACKTRACK"
    shape_alignment_status: str  # "ALIGNED", "PARTIAL_OR_DETOUR_ALIGNMENT", "POOR_ALIGNMENT", "UNAVAILABLE"
    restriction_status: str  # "VIA_NODE_ENFORCED_NO_UNSUPPORTED_HIT", "VIA_NODE_ENFORCED_WITH_UNSUPPORTED_VIA_WAY", "DISABLED"
    operational_status: str  # Always "NOT_OPERATIONALLY_VALIDATED" until operational audit
    has_manual_review_endpoints: bool = False


@dataclass
class PatternIntegrationResult:
    """Complete physical road-network integration result for one GTFS RoutePattern."""

    pattern_id: str
    route_id: str
    route_short_name: str
    direction_id: Optional[str]
    trip_count: int
    stop_count: int
    integration_status: str  # "COMPLETE_ROUTE", "INCOMPLETE_ROUTE"
    is_complete_route: bool
    endpoint_continuity_ok: bool
    total_segments: int
    successful_segments: int
    failed_segments: int
    total_road_distance_m: float
    total_road_edges: int
    stop_resolutions: List[StopEndpointResolution]
    segment_results: List[SegmentIntegrationResult]
    failed_segment_details: List[Dict[str, Any]]
    unsupported_restrictions_encountered: List[int]
    shape_comparison: ShapeComparisonResult
    runtime_ms: float
    warnings: List[str] = field(default_factory=list)
    validation_status: Optional[RouteValidationStatus] = None


class StopEndpointResolver:
    """Resolves GTFS stop_ids to RoutingEndpoints using Task 3.3 and Task 3.4 evidence."""

    def __init__(
        self,
        snap_rows: Dict[str, Dict[str, str]],
        terminal_rows: Dict[str, Dict[str, str]],
        graph: nx.MultiDiGraph,
        config: Optional[GTFSIntegrationConfig] = None,
    ) -> None:
        self.snap_rows = snap_rows
        self.terminal_rows = terminal_rows
        self.graph = graph
        self.config = config or GTFSIntegrationConfig()

    @classmethod
    def from_csv_files(
        cls,
        graph: nx.MultiDiGraph,
        snap_csv: Union[str, Path] = "outputs/stop_snap_results.csv",
        terminal_csv: Union[str, Path] = "outputs/terminal_access_results.csv",
        config: Optional[GTFSIntegrationConfig] = None,
    ) -> "StopEndpointResolver":
        with open(snap_csv, "r", encoding="utf-8") as f:
            snap_rows = {r["stop_id"]: r for r in csv.DictReader(f)}
        with open(terminal_csv, "r", encoding="utf-8") as f:
            term_rows = {r["stop_id"]: r for r in csv.DictReader(f)}
        return cls(snap_rows=snap_rows, terminal_rows=term_rows, graph=graph, config=config)

    def resolve_stop(self, stop_id: str) -> StopEndpointResolution:
        """Resolve a single GTFS stop_id strictly from existing snapping/connector evidence."""
        snap = self.snap_rows.get(stop_id)
        term = self.terminal_rows.get(stop_id)
        stop_name = (
            (term or {}).get("stop_name")
            or (snap or {}).get("stop_name")
            or stop_id
        )

        # 1. Terminal / Depot / Unmatched connector evidence takes precedence when present
        if term is not None:
            ep = RoutingEndpoint.from_terminal_csv_row(term, self.graph)
            term_cls = term.get("access_classification")
            snap_stat = (snap or {}).get("matching_status") or term.get("prior_snap_status")
            snap_dist = (
                float(snap["snap_distance_m"])
                if snap and snap.get("snap_distance_m")
                else None
            )
            dir_compat = (snap or {}).get("directional_compatibility")

            term_manual_rev = term.get("manual_review_required") == "True"
            has_snap_but_unres_term = (
                not ep.routable
                and snap is not None
                and snap_stat in ("HIGH_CONFIDENCE", "MEDIUM_CONFIDENCE")
            )

            if ep.routable:
                return StopEndpointResolution(
                    stop_id=stop_id,
                    stop_name=stop_name,
                    resolution_source="TERMINAL_CONNECTOR",
                    routable=True,
                    endpoint=ep,
                    snap_status=snap_stat,
                    snap_distance_m=snap_dist,
                    directional_compatibility=dir_compat,
                    terminal_classification=term_cls,
                    allows_egress=ep.allows_egress,
                    allows_ingress=ep.allows_ingress,
                    rejection_reason=None,
                    manual_review_required=term_manual_rev,
                    has_valid_road_snap_but_unresolved_terminal=False,
                )

            # Optional fallback only if explicitly enabled for UNKNOWN_ACCESS roadside stops
            if (
                self.config.allow_unknown_terminal_roadside_fallback
                and term_cls == "UNKNOWN_ACCESS"
                and snap is not None
                and snap_stat in ("HIGH_CONFIDENCE", "MEDIUM_CONFIDENCE")
            ):
                pass  # Fall through to road snap below
            else:
                return StopEndpointResolution(
                    stop_id=stop_id,
                    stop_name=stop_name,
                    resolution_source="TERMINAL_CONNECTOR",
                    routable=False,
                    endpoint=ep,
                    snap_status=snap_stat,
                    snap_distance_m=snap_dist,
                    directional_compatibility=dir_compat,
                    terminal_classification=term_cls,
                    allows_egress=False,
                    allows_ingress=False,
                    rejection_reason=ep.failure_detail or f"Non-routable terminal ({term_cls})",
                    manual_review_required=True,
                    has_valid_road_snap_but_unresolved_terminal=has_snap_but_unres_term,
                )

        # 2. Roadside snapped stop evidence
        if snap is None:
            return StopEndpointResolution(
                stop_id=stop_id,
                stop_name=stop_name,
                resolution_source="UNRESOLVED",
                routable=False,
                endpoint=None,
                snap_status=None,
                snap_distance_m=None,
                directional_compatibility=None,
                terminal_classification=None,
                allows_egress=False,
                allows_ingress=False,
                rejection_reason=f"Stop {stop_id} missing from stop_snap_results.csv",
            )

        snap_stat = snap.get("matching_status", "UNMATCHED")
        snap_dist = float(snap["snap_distance_m"]) if snap.get("snap_distance_m") else None
        dir_compat = snap.get("directional_compatibility")

        if snap_stat == "UNMATCHED":
            return StopEndpointResolution(
                stop_id=stop_id,
                stop_name=stop_name,
                resolution_source="ROAD_SNAP",
                routable=False,
                endpoint=None,
                snap_status=snap_stat,
                snap_distance_m=snap_dist,
                directional_compatibility=dir_compat,
                terminal_classification=None,
                allows_egress=False,
                allows_ingress=False,
                rejection_reason=snap.get("confidence_reason") or "Stop is UNMATCHED (>100m from eligible road)",
            )

        if snap_stat == "LOW_CONFIDENCE" and not self.config.accept_low_confidence_snaps:
            return StopEndpointResolution(
                stop_id=stop_id,
                stop_name=stop_name,
                resolution_source="ROAD_SNAP",
                routable=False,
                endpoint=None,
                snap_status=snap_stat,
                snap_distance_m=snap_dist,
                directional_compatibility=dir_compat,
                terminal_classification=None,
                allows_egress=False,
                allows_ingress=False,
                rejection_reason=f"LOW_CONFIDENCE snap rejected by policy ({snap.get('confidence_reason')})",
            )

        if dir_compat == "INCOMPATIBLE" and not self.config.accept_incompatible_heading_snaps:
            return StopEndpointResolution(
                stop_id=stop_id,
                stop_name=stop_name,
                resolution_source="ROAD_SNAP",
                routable=False,
                endpoint=None,
                snap_status=snap_stat,
                snap_distance_m=snap_dist,
                directional_compatibility=dir_compat,
                terminal_classification=None,
                allows_egress=False,
                allows_ingress=False,
                rejection_reason="Directional compatibility INCOMPATIBLE rejected by policy",
            )

        edge_u = int(snap["edge_u"]) if snap.get("edge_u") else None
        edge_v = int(snap["edge_v"]) if snap.get("edge_v") else None
        t_param = float(snap["edge_t_param"]) if snap.get("edge_t_param") else 1.0

        # Non-destructive attachment node: NODE_U when t==0, else edge_v (ensures exact node continuity)
        attach_node = edge_u if t_param <= 1e-9 else edge_v
        if attach_node is None or attach_node not in self.graph:
            return StopEndpointResolution(
                stop_id=stop_id,
                stop_name=stop_name,
                resolution_source="ROAD_SNAP",
                routable=False,
                endpoint=None,
                snap_status=snap_stat,
                snap_distance_m=snap_dist,
                directional_compatibility=dir_compat,
                terminal_classification=None,
                allows_egress=False,
                allows_ingress=False,
                rejection_reason=f"Snapped graph node {attach_node} missing from physical road graph",
            )

        ep = RoutingEndpoint.from_graph_node(attach_node, endpoint_id=stop_id)
        needs_review = (snap_stat != "HIGH_CONFIDENCE") or (dir_compat == "UNKNOWN")
        return StopEndpointResolution(
            stop_id=stop_id,
            stop_name=stop_name,
            resolution_source="ROAD_SNAP",
            routable=True,
            endpoint=ep,
            snap_status=snap_stat,
            snap_distance_m=snap_dist,
            directional_compatibility=dir_compat,
            terminal_classification=None,
            allows_egress=True,
            allows_ingress=True,
            rejection_reason=None,
            manual_review_required=needs_review,
            has_valid_road_snap_but_unresolved_terminal=False,
        )


def _resample_linestring(line: LineString, step_m: float) -> np.ndarray:
    """Resample a LineString uniformly every step_m metres for length-weighted metrics."""
    total_len = float(line.length)
    if total_len <= 1e-6:
        c = list(line.coords)
        return np.array([c[0]], dtype=np.float64)
    n_pts = max(2, int(math.ceil(total_len / max(1.0, step_m))) + 1)
    dists = np.linspace(0.0, total_len, n_pts)
    pts = [line.interpolate(float(d)) for d in dists]
    return np.array([(p.x, p.y) for p in pts], dtype=np.float64)


def compare_route_to_shape(
    graph: nx.MultiDiGraph,
    ordered_nodes: List[int],
    shape_id: Optional[str],
    shape_points: Optional[List[Tuple[float, float]]],
    road_length_m: float,
    ordered_edges: Optional[List[RoutedEdgeSegment]] = None,
    tolerance_m: float = 25.0,
    resample_step_m: float = 10.0,
) -> ShapeComparisonResult:
    """Bidirectional, length-weighted comparison between road geometry and GTFS shape in EPSG:32643."""
    if not ordered_nodes or len(ordered_nodes) < 2:
        return ShapeComparisonResult(
            shape_id=shape_id,
            status="INCOMPLETE_ROUTE_SKIPPED",
            gtfs_shape_length_m=None,
            reconstructed_road_length_m=None,
            length_diff_m=None,
            length_ratio=None,
            relative_length_diff_pct=None,
            shape_coverage_by_road_pct=None,
            road_coverage_by_shape_pct=None,
            coverage_tolerance_m=tolerance_m,
            mean_deviation_m=None,
            median_deviation_m=None,
            p95_deviation_m=None,
            max_deviation_m=None,
        )

    if not shape_points or len(shape_points) < 2:
        return ShapeComparisonResult(
            shape_id=shape_id,
            status="MISSING_SHAPE",
            gtfs_shape_length_m=None,
            reconstructed_road_length_m=round(road_length_m, 2),
            length_diff_m=None,
            length_ratio=None,
            relative_length_diff_pct=None,
            shape_coverage_by_road_pct=None,
            road_coverage_by_shape_pct=None,
            coverage_tolerance_m=tolerance_m,
            mean_deviation_m=None,
            median_deviation_m=None,
            p95_deviation_m=None,
            max_deviation_m=None,
        )

    sh_lats = np.array([p[0] for p in shape_points], dtype=np.float64)
    sh_lons = np.array([p[1] for p in shape_points], dtype=np.float64)
    sh_e, sh_n = wgs84_to_utm43n(sh_lats, sh_lons)
    shape_line = LineString(np.column_stack([sh_e, sh_n]))
    shape_len = float(shape_line.length)

    rd_lats = np.array([float(graph.nodes[n]["lat"]) for n in ordered_nodes], dtype=np.float64)
    rd_lons = np.array([float(graph.nodes[n]["lon"]) for n in ordered_nodes], dtype=np.float64)
    rd_e, rd_n = wgs84_to_utm43n(rd_lats, rd_lons)
    road_line = LineString(np.column_stack([rd_e, rd_n]))

    # Length-weighted uniform resampling
    rd_samples = points(_resample_linestring(road_line, resample_step_m))
    sh_samples = points(_resample_linestring(shape_line, resample_step_m))

    rd_to_sh = np.array([shape_line.distance(pt) for pt in rd_samples], dtype=np.float64)
    sh_to_rd = np.array([road_line.distance(pt) for pt in sh_samples], dtype=np.float64)

    road_cov_pct = round(float(np.mean(rd_to_sh <= tolerance_m)) * 100.0, 2)
    shape_cov_pct = round(float(np.mean(sh_to_rd <= tolerance_m)) * 100.0, 2)

    # Detect repeated/backtracked physical spans along reconstructed edges
    repeated_dist = 0.0
    if ordered_edges:
        seen_spans: Set[Tuple[int, int]] = set()
        for e in ordered_edges:
            span = (e.source_node, e.target_node) if e.source_node <= e.target_node else (e.target_node, e.source_node)
            if span in seen_spans:
                repeated_dist += float(e.length_m)
            else:
                seen_spans.add(span)

    # Detect reversed progression along GTFS shape (> 50m backward jump)
    projs = [shape_line.project(pt) for pt in rd_samples]
    has_reversed = any((projs[i + 1] - projs[i]) < -50.0 for i in range(len(projs) - 1))

    len_diff = round(road_length_m - shape_len, 2)
    len_ratio = round(road_length_m / shape_len, 4) if shape_len > 0 else None
    rel_diff_pct = round((len_diff / shape_len) * 100.0, 2) if shape_len > 0 else None

    rd_max = float(np.max(rd_to_sh))
    sh_max = float(np.max(sh_to_rd))
    has_large_gap = (rd_max > 100.0) or (sh_max > 100.0)
    has_backtrack = (repeated_dist > 50.0) or (len_ratio is not None and len_ratio > 1.10)

    return ShapeComparisonResult(
        shape_id=shape_id,
        status="COMPARED",
        gtfs_shape_length_m=round(shape_len, 2),
        reconstructed_road_length_m=round(road_length_m, 2),
        length_diff_m=len_diff,
        length_ratio=len_ratio,
        relative_length_diff_pct=rel_diff_pct,
        shape_coverage_by_road_pct=shape_cov_pct,
        road_coverage_by_shape_pct=road_cov_pct,
        coverage_tolerance_m=tolerance_m,
        mean_deviation_m=round(float(np.mean(rd_to_sh)), 2),
        median_deviation_m=round(float(np.median(rd_to_sh)), 2),
        p95_deviation_m=round(float(np.percentile(rd_to_sh, 95)), 2),
        max_deviation_m=round(rd_max, 2),
        shape_to_road_mean_m=round(float(np.mean(sh_to_rd)), 2),
        shape_to_road_median_m=round(float(np.median(sh_to_rd)), 2),
        shape_to_road_p95_m=round(float(np.percentile(sh_to_rd, 95)), 2),
        shape_to_road_max_m=round(sh_max, 2),
        repeated_physical_distance_m=round(repeated_dist, 2),
        has_redundant_loop_or_backtrack=has_backtrack,
        has_reversed_progression=has_reversed,
        has_large_gap=has_large_gap,
    )


class GTFSRoadIntegrator:
    """Integrates GTFS ordered stop patterns onto the physical directed road network."""

    def __init__(
        self,
        graph: nx.MultiDiGraph,
        resolver: StopEndpointResolver,
        turn_index: Optional[TurnRestrictionIndex] = None,
        config: Optional[GTFSIntegrationConfig] = None,
    ) -> None:
        self.graph = graph
        self.resolver = resolver
        self.turn_index = turn_index
        self.config = config or GTFSIntegrationConfig()
        self.router = DirectedRoadRouter(graph=graph, turn_index=turn_index)
        self.diverse_gen = DiversePathGenerator(
            graph=graph,
            diverse_config=DiversePathConfig(
                target_candidate_count=3,
                max_detour_ratio=1.5,
                max_search_attempts=4,
                use_geodesic_astar=self.config.use_geodesic_astar,
            ),
            turn_index=turn_index,
        )

    def integrate_pattern(
        self,
        pattern: RoutePattern,
        shapes_map: Optional[Dict[str, List[Tuple[float, float]]]] = None,
    ) -> PatternIntegrationResult:
        """Resolve stops, route every consecutive stop pair, check continuity, and compare shapes."""
        t0 = time.perf_counter()
        shapes_map = shapes_map or {}

        resolutions = [self.resolver.resolve_stop(sid) for sid in pattern.ordered_stop_ids]
        res_by_stop = {r.stop_id: r for r in resolutions}

        segment_results: List[SegmentIntegrationResult] = []
        failed_details: List[Dict[str, Any]] = []
        all_unsup: Set[int] = set()
        warnings: List[str] = list(pattern.warnings)

        for idx in range(len(pattern.ordered_stop_ids) - 1):
            s_from = pattern.ordered_stop_ids[idx]
            s_to = pattern.ordered_stop_ids[idx + 1]
            r_from = res_by_stop[s_from]
            r_to = res_by_stop[s_to]

            if not r_from.routable or r_from.endpoint is None:
                reason = f"Origin stop {s_from} unresolved/non-routable: {r_from.rejection_reason}"
                seg = SegmentIntegrationResult(
                    segment_index=idx,
                    from_stop_id=s_from,
                    to_stop_id=s_to,
                    status="ORIGIN_STOP_UNRESOLVED",
                    origin_node=None,
                    destination_node=None,
                    baseline_distance_m=0.0,
                    baseline_edge_count=0,
                    ordered_nodes=[],
                    ordered_edges=[],
                    turn_restrictions_enforced=False,
                    unsupported_restrictions_encountered=[],
                    warnings=[],
                    failure_reason=reason,
                )
                segment_results.append(seg)
                failed_details.append({"segment_index": idx, "from": s_from, "to": s_to, "reason": reason})
                continue

            if not r_to.routable or r_to.endpoint is None:
                reason = f"Destination stop {s_to} unresolved/non-routable: {r_to.rejection_reason}"
                seg = SegmentIntegrationResult(
                    segment_index=idx,
                    from_stop_id=s_from,
                    to_stop_id=s_to,
                    status="DESTINATION_STOP_UNRESOLVED",
                    origin_node=r_from.endpoint.node_id,
                    destination_node=None,
                    baseline_distance_m=0.0,
                    baseline_edge_count=0,
                    ordered_nodes=[],
                    ordered_edges=[],
                    turn_restrictions_enforced=False,
                    unsupported_restrictions_encountered=[],
                    warnings=[],
                    failure_reason=reason,
                )
                segment_results.append(seg)
                failed_details.append({"segment_index": idx, "from": s_from, "to": s_to, "reason": reason})
                continue

            route_res: RoadRouteResult = self.router.find_shortest_path(r_from.endpoint, r_to.endpoint)
            if route_res.status != RouteStatus.SUCCESS.value:
                seg = SegmentIntegrationResult(
                    segment_index=idx,
                    from_stop_id=s_from,
                    to_stop_id=s_to,
                    status=route_res.status,
                    origin_node=route_res.origin_node,
                    destination_node=route_res.destination_node,
                    baseline_distance_m=0.0,
                    baseline_edge_count=0,
                    ordered_nodes=[],
                    ordered_edges=[],
                    turn_restrictions_enforced=route_res.turn_restrictions_enforced,
                    unsupported_restrictions_encountered=route_res.unsupported_restrictions_encountered,
                    warnings=route_res.warnings,
                    failure_reason=route_res.failure_reason,
                )
                segment_results.append(seg)
                failed_details.append(
                    {"segment_index": idx, "from": s_from, "to": s_to, "status": route_res.status, "reason": route_res.failure_reason}
                )
                continue

            all_unsup.update(route_res.unsupported_restrictions_encountered)

            alt_count = 0
            alt_dists: List[float] = []
            alt_max_ov: Optional[float] = None
            if (
                self.config.generate_segment_alternatives
                and route_res.total_distance_m >= self.config.min_segment_length_for_alternatives_m
            ):
                div_res = self.diverse_gen.generate_diverse_paths(r_from.endpoint, r_to.endpoint)
                alt_count = div_res.candidates_retained_count
                alt_dists = [c.total_distance_m for c in div_res.retained_candidates]
                if div_res.filtered_result and div_res.filtered_result.pairwise_metrics:
                    alt_max_ov = max(m.symmetric_overlap_ratio for m in div_res.filtered_result.pairwise_metrics)

            segment_results.append(
                SegmentIntegrationResult(
                    segment_index=idx,
                    from_stop_id=s_from,
                    to_stop_id=s_to,
                    status=route_res.status,
                    origin_node=route_res.origin_node,
                    destination_node=route_res.destination_node,
                    baseline_distance_m=route_res.total_distance_m,
                    baseline_edge_count=route_res.edge_count,
                    ordered_nodes=route_res.ordered_nodes,
                    ordered_edges=route_res.ordered_edges,
                    turn_restrictions_enforced=route_res.turn_restrictions_enforced,
                    unsupported_restrictions_encountered=route_res.unsupported_restrictions_encountered,
                    warnings=route_res.warnings,
                    failure_reason=None,
                    alternative_candidates_count=alt_count,
                    alternative_distances_m=alt_dists,
                    alternative_max_overlap=alt_max_ov,
                )
            )

        # Continuity verification across all segments
        succ_cnt = sum(1 for s in segment_results if s.status == RouteStatus.SUCCESS.value)
        fail_cnt = len(segment_results) - succ_cnt
        continuity_ok = fail_cnt == 0 and len(segment_results) > 0
        assembled_nodes: List[int] = []
        assembled_edges: List[RoutedEdgeSegment] = []
        total_dist = 0.0
        total_edges = 0

        if continuity_ok:
            for i, s in enumerate(segment_results):
                if i > 0 and segment_results[i - 1].destination_node != s.origin_node:
                    continuity_ok = False
                    warnings.append(
                        f"Continuity break between segment {i-1} (dest={segment_results[i-1].destination_node}) "
                        f"and segment {i} (orig={s.origin_node})"
                    )
                    break
                total_dist += s.baseline_distance_m
                total_edges += s.baseline_edge_count
                assembled_edges.extend(s.ordered_edges)
                if i == 0:
                    assembled_nodes.extend(s.ordered_nodes)
                else:
                    assembled_nodes.extend(s.ordered_nodes[1:])

        is_complete = (fail_cnt == 0) and continuity_ok and (len(segment_results) == len(pattern.ordered_stop_ids) - 1)
        status_str = "COMPLETE_ROUTE" if is_complete else "INCOMPLETE_ROUTE"

        # Shape comparison (strictly informational)
        sh_id = pattern.shape_ids[0] if pattern.shape_ids else None
        sh_pts = shapes_map.get(sh_id) if sh_id else None
        shape_cmp = compare_route_to_shape(
            graph=self.graph,
            ordered_nodes=assembled_nodes if is_complete else [],
            shape_id=sh_id,
            shape_points=sh_pts,
            road_length_m=total_dist,
            ordered_edges=assembled_edges if is_complete else None,
            tolerance_m=self.config.shape_coverage_tolerance_m,
            resample_step_m=self.config.shape_resample_step_m,
        )

        # Multi-dimensional validation status (separating topology from operational readiness)
        all_routable = all(r.routable for r in resolutions)
        has_manual_rev = any(r.manual_review_required for r in resolutions)
        if not is_complete or not continuity_ok:
            geom_status = "DISCONTINUOUS_OR_MISSING"
        elif shape_cmp.has_redundant_loop_or_backtrack:
            geom_status = "CONTINUOUS_WITH_BACKTRACK"
        else:
            geom_status = "CONTINUOUS_GEOMETRY"

        if shape_cmp.status != "COMPARED":
            shape_align_status = "UNAVAILABLE"
        elif (
            shape_cmp.length_ratio is not None
            and 0.90 <= shape_cmp.length_ratio <= 1.10
            and (shape_cmp.shape_coverage_by_road_pct or 0.0) >= 90.0
            and (shape_cmp.road_coverage_by_shape_pct or 0.0) >= 90.0
        ):
            shape_align_status = "ALIGNED"
        elif (shape_cmp.shape_coverage_by_road_pct or 0.0) >= 70.0:
            shape_align_status = "PARTIAL_OR_DETOUR_ALIGNMENT"
        else:
            shape_align_status = "POOR_ALIGNMENT"

        if self.turn_index is None or not self.turn_index.config.enforce_turn_restrictions:
            restr_status = "DISABLED"
        elif all_unsup:
            restr_status = "VIA_NODE_ENFORCED_WITH_UNSUPPORTED_VIA_WAY"
        else:
            restr_status = "VIA_NODE_ENFORCED_NO_UNSUPPORTED_HIT"

        val_status = RouteValidationStatus(
            topology_status="COMPLETE_TOPOLOGY" if is_complete else "INCOMPLETE_TOPOLOGY",
            endpoint_status="ALL_ENDPOINTS_ROUTABLE" if all_routable else "HAS_UNRESOLVED_ENDPOINTS",
            geometry_status=geom_status,
            shape_alignment_status=shape_align_status,
            restriction_status=restr_status,
            operational_status="NOT_OPERATIONALLY_VALIDATED",
            has_manual_review_endpoints=has_manual_rev,
        )

        return PatternIntegrationResult(
            pattern_id=pattern.pattern_id,
            route_id=pattern.route_id,
            route_short_name=pattern.route_short_name,
            direction_id=pattern.direction_id,
            trip_count=pattern.trip_count,
            stop_count=pattern.stop_count,
            integration_status=status_str,
            is_complete_route=is_complete,
            endpoint_continuity_ok=continuity_ok,
            total_segments=len(segment_results),
            successful_segments=succ_cnt,
            failed_segments=fail_cnt,
            total_road_distance_m=round(total_dist, 2),
            total_road_edges=total_edges,
            stop_resolutions=resolutions,
            segment_results=segment_results,
            failed_segment_details=failed_details,
            unsupported_restrictions_encountered=sorted(all_unsup),
            shape_comparison=shape_cmp,
            runtime_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            warnings=sorted(set(warnings)),
            validation_status=val_status,
        )


# =============================================================================
# Pilot Validation Runner
# =============================================================================

_PILOT_PATTERN_SELECTION = [
    ("PAT_1030_1_d91c4e1fad", "Small routable pattern (10 stops, 73 trips, dir=1, shape='143 DOWN')"),
    ("PAT_1007_0_81a726fc62", "Large routable pattern (31 stops, 85 trips, dir=0, shape='G-3 UP')"),
    ("PAT_1007_1_2196f53d88", "Distinct reverse direction on same route (33 stops, 72 trips, dir=1, shape='G-3 DOWN')"),
    ("PAT_1034_0_241c32ae1a", "Pattern with non-routable/unmatched stop ('35141', 13 stops, 13 trips)"),
]


def _load_shapes_for_patterns(gtfs_dir: Path, needed_shapes: Set[str]) -> Dict[str, List[Tuple[float, float]]]:
    raw: Dict[str, List[Tuple[int, float, float]]] = defaultdict(list)
    with open(gtfs_dir / "shapes.txt", "r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            sh = row["shape_id"]
            if sh in needed_shapes:
                raw[sh].append((int(row["shape_pt_sequence"]), float(row["shape_pt_lat"]), float(row["shape_pt_lon"])))
    out: Dict[str, List[Tuple[float, float]]] = {}
    for sh, pts in raw.items():
        pts.sort(key=lambda x: x[0])
        out[sh] = [(p[1], p[2]) for p in pts]
    return out


def run_pilot_integration(
    pbf_path: Union[str, Path] = "dataset/processed/bengaluru_roads.osm.pbf",
    output_pilot_path: Union[str, Path] = "outputs/route_pattern_pilot.json",
    output_validation_path: Union[str, Path] = "outputs/gtfs_road_integration_validation.json",
) -> Dict[str, Any]:
    """Run Task 3.6.1 pilot validation on 4 representative BMTC route patterns."""
    from routeranker.road_graph import RoadGraphBuilder
    from routeranker.turn_restrictions import load_turn_restrictions_from_pbf

    proc = psutil.Process(os.getpid())
    pipeline_cfg = PipelineConfig()
    patterns, pattern_summary = extract_urban_route_patterns(pipeline_cfg)
    pat_by_id = {p.pattern_id: p for p in patterns}

    pilot_patterns = []
    pilot_meta = []
    needed_shapes: Set[str] = set()
    for pid, rationale in _PILOT_PATTERN_SELECTION:
        if pid in pat_by_id:
            p = pat_by_id[pid]
            pilot_patterns.append(p)
            needed_shapes.update(p.shape_ids)
            pilot_meta.append(
                {
                    "pattern_id": p.pattern_id,
                    "route_id": p.route_id,
                    "route_short_name": p.route_short_name,
                    "direction_id": p.direction_id,
                    "stop_count": p.stop_count,
                    "trip_count": p.trip_count,
                    "shape_ids": p.shape_ids,
                    "selection_rationale": rationale,
                }
            )

    with open(output_pilot_path, "w", encoding="utf-8") as f:
        json.dump({"pilot_patterns": pilot_meta, "population_summary": pattern_summary}, f, indent=2)

    shapes_map = _load_shapes_for_patterns(pipeline_cfg.gtfs_dir, needed_shapes)
    turn_index = load_turn_restrictions_from_pbf(pbf_path)
    graph, _, _, _ = RoadGraphBuilder().build_from_pbf(pbf_path)

    resolver = StopEndpointResolver.from_csv_files(graph)
    integrator = GTFSRoadIntegrator(graph=graph, resolver=resolver, turn_index=turn_index)

    pilot_results = []
    for p in pilot_patterns:
        logger.info(f"Integrating pilot pattern {p.pattern_id} ({p.route_short_name}, {p.stop_count} stops)...")
        res = integrator.integrate_pattern(p, shapes_map=shapes_map)
        logger.info(
            f"Completed {p.pattern_id}: status={res.integration_status}, "
            f"segments={res.successful_segments}/{res.total_segments}, "
            f"dist={res.total_road_distance_m}m, time={res.runtime_ms}ms"
        )
        pilot_results.append(
            {
                "pattern_id": res.pattern_id,
                "route_id": res.route_id,
                "route_short_name": res.route_short_name,
                "direction_id": res.direction_id,
                "trip_count": res.trip_count,
                "stop_count": res.stop_count,
                "integration_status": res.integration_status,
                "is_complete_route": res.is_complete_route,
                "endpoint_continuity_ok": res.endpoint_continuity_ok,
                "total_segments": res.total_segments,
                "successful_segments": res.successful_segments,
                "failed_segments": res.failed_segments,
                "total_road_distance_m": res.total_road_distance_m,
                "total_road_edges": res.total_road_edges,
                "unsupported_restrictions_encountered": res.unsupported_restrictions_encountered,
                "shape_comparison": asdict(res.shape_comparison),
                "runtime_ms": res.runtime_ms,
                "warnings": res.warnings,
                "failed_segment_details": res.failed_segment_details,
                "unresolved_stops": [
                    {
                        "stop_id": sr.stop_id,
                        "stop_name": sr.stop_name,
                        "snap_status": sr.snap_status,
                        "terminal_classification": sr.terminal_classification,
                        "rejection_reason": sr.rejection_reason,
                    }
                    for sr in res.stop_resolutions
                    if not sr.routable
                ],
                "segments_with_alternatives": [
                    {
                        "segment_index": s.segment_index,
                        "from_stop_id": s.from_stop_id,
                        "to_stop_id": s.to_stop_id,
                        "baseline_distance_m": s.baseline_distance_m,
                        "alternative_candidates_count": s.alternative_candidates_count,
                        "alternative_distances_m": s.alternative_distances_m,
                        "alternative_max_overlap": s.alternative_max_overlap,
                    }
                    for s in res.segment_results
                    if s.alternative_candidates_count > 1
                ],
            }
        )

    peak_mem = round(proc.memory_info().rss / (1024 * 1024), 2)
    val_payload = {
        "pilot_count": len(pilot_results),
        "complete_routes": sum(1 for r in pilot_results if r["is_complete_route"]),
        "incomplete_routes": sum(1 for r in pilot_results if not r["is_complete_route"]),
        "peak_memory_mb": peak_mem,
        "results": pilot_results,
    }
    with open(output_validation_path, "w", encoding="utf-8") as f:
        json.dump(val_payload, f, indent=2)
    logger.info(f"Saved GTFS road integration validation to {output_validation_path}")
    return val_payload


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    data = run_pilot_integration()
    print(json.dumps(data, indent=2))

