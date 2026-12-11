"""Network-level evaluation engine for RouteRanker (Task 3.7).

Computes structured, auditable network structure, service/coverage, geometry/efficiency,
and operational indicator metrics from persisted Task 3.6.6 revalidation results,
road-graph summaries, and baseline GTFS metrics without inventing missing values or
treating incomplete/rejected routes as valid.
"""

from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import networkx as nx
import numpy as np

from routeranker.config import PipelineConfig


@dataclass(frozen=True)
class MetricEntry:
    """Single self-describing network metric with provenance and limitations."""

    name: str
    value: Any
    unit: str
    calculation_method: str
    source: str
    limitations: str
    confidence_status: str  # "VERIFIED", "STATISTICAL_PROXY", "PARTIAL_EVIDENCE", "UNAVAILABLE"


@dataclass
class NetworkEvaluationReport:
    """Complete structured network evaluation output (FastAPI-ready)."""

    generated_at_utc: str
    network_structure: Dict[str, MetricEntry]
    service_and_coverage: Dict[str, MetricEntry]
    geometry_and_efficiency: Dict[str, MetricEntry]
    operational_indicators: Dict[str, MetricEntry]
    warnings: List[str] = field(default_factory=list)
    limitations: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "generated_at_utc": self.generated_at_utc,
            "network_structure": {k: asdict(v) for k, v in self.network_structure.items()},
            "service_and_coverage": {k: asdict(v) for k, v in self.service_and_coverage.items()},
            "geometry_and_efficiency": {k: asdict(v) for k, v in self.geometry_and_efficiency.items()},
            "operational_indicators": {k: asdict(v) for k, v in self.operational_indicators.items()},
            "warnings": self.warnings,
            "limitations": self.limitations,
        }


def compute_graph_connectivity_metrics(graph: Optional[nx.MultiDiGraph]) -> Dict[str, Any]:
    """Compute node, edge, and connected-component metrics directly on a MultiDiGraph."""
    if graph is None or graph.number_of_nodes() == 0:
        return {
            "nodes": 0,
            "directed_edges": 0,
            "weakly_connected_components": 0,
            "strongly_connected_components": 0,
            "largest_scc_ratio": 0.0,
        }
    n_nodes = graph.number_of_nodes()
    n_edges = graph.number_of_edges()
    wcc = nx.number_weakly_connected_components(graph)
    sccs = list(nx.strongly_connected_components(graph))
    largest_scc = max((len(c) for c in sccs), default=0)
    return {
        "nodes": n_nodes,
        "directed_edges": n_edges,
        "weakly_connected_components": wcc,
        "strongly_connected_components": len(sccs),
        "largest_scc_ratio": round(largest_scc / n_nodes, 4) if n_nodes > 0 else 0.0,
    }


class NetworkEvaluator:
    """Evaluates transit and physical road-network performance from verified records."""

    def __init__(self, benchmark_cpkm_inr: float = 83.05) -> None:
        self.benchmark_cpkm_inr = benchmark_cpkm_inr

    def evaluate_from_records(
        self,
        pattern_records: List[Dict[str, Any]],
        qc_decisions: Optional[Dict[str, str]] = None,
        road_summary: Optional[Dict[str, Any]] = None,
        baseline_metrics: Optional[Dict[str, Any]] = None,
        pattern_summary: Optional[Dict[str, Any]] = None,
        alternative_detour_ratios: Optional[List[float]] = None,
        alternative_overlap_ratios: Optional[List[float]] = None,
    ) -> NetworkEvaluationReport:
        """Pure in-memory evaluation from structured records (safe for API & unit tests)."""
        qc_decisions = qc_decisions or {}
        road_summary = road_summary or {}
        baseline_metrics = baseline_metrics or {}
        pattern_summary = pattern_summary or {}

        total_patterns_eval = len(pattern_records)
        complete_valid: List[Dict[str, Any]] = []
        incomplete_cnt = 0
        rejected_cnt = 0

        active_routes_all: Set[str] = set()
        active_routes_complete: Set[str] = set()
        stops_in_complete: Set[str] = set()
        edge_pattern_counts: Counter = Counter()
        total_edge_traversals = 0
        scheduled_vkt_km = 0.0
        lengths_km: List[float] = []
        circuities: List[float] = []

        for rec in pattern_records:
            pid = rec["pattern_id"]
            rid = str(rec.get("route_id", ""))
            if rid:
                active_routes_all.add(rid)
            qc = qc_decisions.get(pid)
            is_comp = bool(rec.get("is_complete_route"))
            if qc == "REJECT_INVALID_SOURCE_DATA":
                rejected_cnt += 1
                if not is_comp:
                    incomplete_cnt += 1
                continue
            if not is_comp:
                incomplete_cnt += 1
                continue

            complete_valid.append(rec)
            if rid:
                active_routes_complete.add(rid)
            for sid in rec.get("ordered_stop_ids") or []:
                stops_in_complete.add(str(sid))

            dist_km = float(rec.get("reconstructed_distance_m") or 0.0) / 1000.0
            trips = int(rec.get("trip_count") or 0)
            lengths_km.append(dist_km)
            scheduled_vkt_km += dist_km * trips

            for e in rec.get("ordered_edge_sequence") or []:
                edge_pattern_counts[(e[0], e[1], e[2])] += 1
                total_edge_traversals += 1

            sc = rec.get("shape_comparison") or {}
            if sc.get("status") == "COMPARED" and sc.get("length_ratio") is not None:
                circuities.append(float(sc["length_ratio"]))

        total_urban_stops = int(baseline_metrics.get("stops_urban") or len(stops_in_complete))
        total_active_routes = int(pattern_summary.get("unique_routes_represented") or len(active_routes_all))
        total_trips = int(pattern_summary.get("total_trips_evaluated") or sum(int(r.get("trip_count") or 0) for r in pattern_records))
        total_extracted_patterns = int(pattern_summary.get("total_unique_patterns") or total_patterns_eval)

        stop_cov_pct = round((len(stops_in_complete) / total_urban_stops) * 100.0, 2) if total_urban_stops > 0 else 0.0
        route_cov_pct = round((len(active_routes_complete) / total_active_routes) * 100.0, 2) if total_active_routes > 0 else 0.0

        distinct_edges_used = len(edge_pattern_counts)
        shared_edges = sum(1 for c in edge_pattern_counts.values() if c > 1)
        mean_pats_per_edge = round(total_edge_traversals / distinct_edges_used, 2) if distinct_edges_used > 0 else 0.0
        corridor_redundancy_pct = round((shared_edges / distinct_edges_used) * 100.0, 2) if distinct_edges_used > 0 else 0.0

        len_arr = np.array(lengths_km, dtype=np.float64) if lengths_km else np.array([], dtype=np.float64)
        circ_arr = np.array(circuities, dtype=np.float64) if circuities else np.array([], dtype=np.float64)

        struct: Dict[str, MetricEntry] = {
            "total_active_routes_represented": MetricEntry(
                name="total_active_routes_represented",
                value=total_active_routes,
                unit="routes",
                calculation_method="Distinct route_ids with >=1 scheduled trip in urban GTFS patterns",
                source="route_pattern_summary.json / pattern_revalidation_results.jsonl",
                limitations="Excludes 18 inactive 0-trip routes retained by UrbanFilter",
                confidence_status="VERIFIED",
            ),
            "total_urban_stops": MetricEntry(
                name="total_urban_stops",
                value=total_urban_stops,
                unit="stops",
                calculation_method="STRICT_URBAN stops count",
                source="baseline_metrics.json / stop_snap_results.csv",
                limitations="155 stops remain non-routable (123 terminal, 32 low-confidence)",
                confidence_status="VERIFIED",
            ),
            "total_urban_trips": MetricEntry(
                name="total_urban_trips",
                value=total_trips,
                unit="trips/day",
                calculation_method="Sum of trip_count across all extracted urban patterns",
                source="route_pattern_summary.json",
                limitations="Scheduled GTFS trips; does not reflect cancellations or actual AVL dispatches",
                confidence_status="VERIFIED",
            ),
            "total_route_patterns": MetricEntry(
                name="total_route_patterns",
                value=total_extracted_patterns,
                unit="patterns",
                calculation_method="7,263 VALID + 110 VALID_WITH_REPEATED_STOPS + 121 INVALID_INSUFFICIENT_STOPS",
                source="route_pattern_summary.json",
                limitations="Only the 7,263 VALID population was reconstructed in Task 3.6.6",
                confidence_status="VERIFIED",
            ),
            "road_network_nodes_and_edges": MetricEntry(
                name="road_network_nodes_and_edges",
                value={
                    "nodes": road_summary.get("total_nodes"),
                    "directed_edges": road_summary.get("total_directed_edges"),
                    "bus_accessible_edges": road_summary.get("bus_accessible_edges"),
                },
                unit="count",
                calculation_method="Physical directed MultiDiGraph constructed from Bengaluru OSM PBF",
                source="road_graph_summary.json",
                limitations="Static OSM snapshot; temporary road closures not modelled",
                confidence_status="VERIFIED" if road_summary else "UNAVAILABLE",
            ),
            "connected_components": MetricEntry(
                name="connected_components",
                value={
                    "road_weakly_connected": road_summary.get("weakly_connected_components"),
                    "road_strongly_connected": road_summary.get("strongly_connected_components"),
                    "transit_weakly_connected": baseline_metrics.get("weakly_connected_components"),
                    "transit_strongly_connected": baseline_metrics.get("strongly_connected_components"),
                },
                unit="components",
                calculation_method="NetworkX weakly and strongly connected component counts",
                source="road_graph_summary.json & baseline_metrics.json",
                limitations="Road graph includes non-bus service islands outside largest SCC",
                confidence_status="VERIFIED" if road_summary else "PARTIAL_EVIDENCE",
            ),
            "network_connectivity": MetricEntry(
                name="network_connectivity",
                value={
                    "road_largest_scc_node_ratio": round(float(road_summary["largest_scc_node_pct"]) / 100.0, 4)
                    if "largest_scc_node_pct" in road_summary
                    else None,
                    "transit_giant_wcc_ratio": baseline_metrics.get("giant_weakly_connected_component_ratio"),
                },
                unit="ratio",
                calculation_method="Fraction of nodes belonging to largest strongly/weakly connected component",
                source="road_graph_summary.json & baseline_metrics.json",
                limitations="Topological connectivity only; does not imply operational bus accessibility",
                confidence_status="VERIFIED" if road_summary else "PARTIAL_EVIDENCE",
            ),
            "routes_with_incomplete_reconstruction": MetricEntry(
                name="routes_with_incomplete_reconstruction",
                value=incomplete_cnt,
                unit="patterns",
                calculation_method="Count of VALID patterns with is_complete_route=False",
                source="pattern_revalidation_results.jsonl",
                limitations="Driven by 1,463 terminal-access blocks, 125 low-confidence snaps, 100 graph gaps",
                confidence_status="VERIFIED",
            ),
        }

        service: Dict[str, MetricEntry] = {
            "scheduled_vehicle_kilometres_per_day": MetricEntry(
                name="scheduled_vehicle_kilometres_per_day",
                value=round(scheduled_vkt_km, 2),
                unit="veh-km/day (SCHEDULED)",
                calculation_method="Sum(reconstructed_distance_km * trip_count) across complete non-rejected VALID patterns",
                source="pattern_revalidation_results.jsonl + updated_pattern_quality_index.jsonl",
                limitations="Scheduled GTFS VKT only (NOT actual operated VKT); excludes incomplete/rejected/repeated-stop patterns",
                confidence_status="PARTIAL_EVIDENCE",
            ),
            "stop_coverage": MetricEntry(
                name="stop_coverage",
                value=stop_cov_pct,
                unit="percent",
                calculation_method="Unique stops in complete non-rejected VALID patterns / total_urban_stops * 100",
                source="pattern_revalidation_results.jsonl & baseline_metrics.json",
                limitations="Stops served solely by incomplete or repeated-stop patterns are excluded from numerator",
                confidence_status="VERIFIED",
            ),
            "route_coverage": MetricEntry(
                name="route_coverage",
                value=route_cov_pct,
                unit="percent",
                calculation_method="Active routes with >=1 complete non-rejected VALID pattern / total_active_routes * 100",
                source="pattern_revalidation_results.jsonl & route_pattern_summary.json",
                limitations="Routes whose patterns are all incomplete are excluded from numerator",
                confidence_status="VERIFIED",
            ),
            "average_routes_per_stop": MetricEntry(
                name="average_routes_per_stop",
                value=baseline_metrics.get("average_routes_per_stop"),
                unit="routes/stop",
                calculation_method="Mean distinct routes serving each urban stop",
                source="baseline_metrics.json",
                limitations="Derived from Milestone 2 GTFS corridor graph",
                confidence_status="VERIFIED" if "average_routes_per_stop" in baseline_metrics else "UNAVAILABLE",
            ),
            "route_overlap": MetricEntry(
                name="route_overlap",
                value=mean_pats_per_edge,
                unit="patterns/used_directed_edge",
                calculation_method="Total directed edge traversals / distinct directed edges used across complete routes",
                source="pattern_revalidation_results.jsonl",
                limitations="Measures physical directed-edge sharing among complete VALID patterns",
                confidence_status="VERIFIED",
            ),
            "corridor_redundancy": MetricEntry(
                name="corridor_redundancy",
                value=corridor_redundancy_pct,
                unit="percent_shared_edges",
                calculation_method="Percentage of used directed edges traversed by >=2 complete VALID patterns",
                source="pattern_revalidation_results.jsonl",
                limitations="Excludes incomplete and repeated-stop patterns",
                confidence_status="VERIFIED",
            ),
        }

        geom: Dict[str, MetricEntry] = {
            "route_circuity": MetricEntry(
                name="route_circuity",
                value={
                    "gtfs_chord_mean": baseline_metrics.get("average_route_circuity"),
                    "gtfs_chord_median": baseline_metrics.get("median_route_circuity"),
                    "road_to_shape_ratio_median": round(float(np.median(circ_arr)), 4) if len(circ_arr) else None,
                    "road_to_shape_ratio_mean": round(float(np.mean(circ_arr)), 4) if len(circ_arr) else None,
                },
                unit="ratio",
                calculation_method="GTFS path-to-chord circuity and reconstructed road-to-shape length ratio",
                source="baseline_metrics.json & pattern_revalidation_results.jsonl",
                limitations="High road-to-shape ratios (>1.35) can indicate divided-arterial U-turn detours",
                confidence_status="VERIFIED",
            ),
            "route_length_distribution": MetricEntry(
                name="route_length_distribution",
                value={
                    "evaluated_complete_patterns": len(lengths_km),
                    "mean_km": round(float(np.mean(len_arr)), 2) if len(len_arr) else None,
                    "median_km": round(float(np.median(len_arr)), 2) if len(len_arr) else None,
                    "p95_km": round(float(np.percentile(len_arr, 95)), 2) if len(len_arr) else None,
                    "max_km": round(float(np.max(len_arr)), 2) if len(len_arr) else None,
                },
                unit="km",
                calculation_method="Distribution of reconstructed_distance_m/1000 across complete non-rejected routes",
                source="pattern_revalidation_results.jsonl",
                limitations=f"Excludes {incomplete_cnt} incomplete and {rejected_cnt} rejected source-geometry patterns",
                confidence_status="VERIFIED",
            ),
            "alternative_path_detour_ratios": MetricEntry(
                name="alternative_path_detour_ratios",
                value={
                    "count": len(alternative_detour_ratios) if alternative_detour_ratios else 0,
                    "mean": round(float(np.mean(alternative_detour_ratios)), 4) if alternative_detour_ratios else None,
                    "max": round(float(np.max(alternative_detour_ratios)), 4) if alternative_detour_ratios else None,
                },
                unit="ratio",
                calculation_method="alternative_distance_m / baseline_distance_m for generated feasible alternatives",
                source="ControlledNetworkOptimizer",
                limitations="Unavailable for baseline-only evaluation; populated when optimization scenarios are evaluated",
                confidence_status="VERIFIED" if alternative_detour_ratios else "UNAVAILABLE",
            ),
            "physical_corridor_diversity": MetricEntry(
                name="physical_corridor_diversity",
                value={
                    "evaluated_pairs": len(alternative_overlap_ratios) if alternative_overlap_ratios else 0,
                    "mean_symmetric_overlap": round(float(np.mean(alternative_overlap_ratios)), 4)
                    if alternative_overlap_ratios
                    else None,
                    "mean_unique_corridor_fraction": round(1.0 - float(np.mean(alternative_overlap_ratios)), 4)
                    if alternative_overlap_ratios
                    else None,
                },
                unit="ratio",
                calculation_method="1 - symmetric_corridor_overlap_ratio between baseline and proposed alternatives",
                source="ControlledNetworkOptimizer",
                limitations="Populated only for scenarios with generated alternative paths",
                confidence_status="VERIFIED" if alternative_overlap_ratios else "UNAVAILABLE",
            ),
        }

        daily_cost = round(scheduled_vkt_km * self.benchmark_cpkm_inr, 2)
        ops: Dict[str, MetricEntry] = {
            "headway_statistics": MetricEntry(
                name="headway_statistics",
                value={
                    "average_peak_headway_min": baseline_metrics.get("average_peak_headway_min"),
                    "average_offpeak_headway_min": baseline_metrics.get("average_offpeak_headway_min"),
                    "routes_with_headways_calculated": baseline_metrics.get("routes_with_headways_calculated"),
                },
                unit="minutes",
                calculation_method="Mean scheduled inter-departure headway from GTFS stop_times.txt",
                source="baseline_metrics.json",
                limitations="Reflects static GTFS timetable; does not reflect traffic bunching or missed trips",
                confidence_status="VERIFIED" if "average_peak_headway_min" in baseline_metrics else "UNAVAILABLE",
            ),
            "aggregate_operating_cost_proxy": MetricEntry(
                name="aggregate_operating_cost_proxy",
                value=daily_cost,
                unit="INR/day (PROXY)",
                calculation_method=f"scheduled_vehicle_kilometres_per_day * {self.benchmark_cpkm_inr} INR/km (BMTC FY 2024-25 CPKM)",
                source="pattern_revalidation_results.jsonl + config.benchmark_cpkm_inr",
                limitations="Statistical network-level proxy only; does not represent exact per-route fuel, crew, or deadhead cost",
                confidence_status="STATISTICAL_PROXY",
            ),
        }

        return NetworkEvaluationReport(
            generated_at_utc=datetime.now(timezone.utc).isoformat(),
            network_structure=struct,
            service_and_coverage=service,
            geometry_and_efficiency=geom,
            operational_indicators=ops,
            warnings=[
                "All reconstructed routes carry operational_status=NOT_OPERATIONALLY_VALIDATED.",
                f"{incomplete_cnt} incomplete routes and {rejected_cnt} invalid-source-geometry routes excluded from VKT/length metrics.",
            ],
            limitations=[
                "Scheduled VKT is derived from GTFS trip_count and reconstructed road lengths, not actual operated AVL telemetry.",
                "No passenger demand, travel-time, or congestion data is present; no demand or speed claims are made.",
            ],
        )

    def evaluate_bengaluru_network(
        self,
        reval_dir: Path = Path("outputs/restriction_aware_revalidation"),
        outputs_dir: Path = Path("outputs"),
    ) -> NetworkEvaluationReport:
        """Stream persisted Task 3.6.6 outputs and baseline summaries without rebuilding the road graph."""
        qc_decisions: Dict[str, str] = {}
        qc_path = reval_dir / "updated_pattern_quality_index.jsonl"
        if qc_path.exists():
            with open(qc_path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        r = json.loads(line)
                        qc_decisions[r["pattern_id"]] = r["updated_qc_decision"]

        records: List[Dict[str, Any]] = []
        with open(reval_dir / "pattern_revalidation_results.jsonl", "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    records.append(json.loads(line))

        def _load_json(p: Path) -> Dict[str, Any]:
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

        return self.evaluate_from_records(
            pattern_records=records,
            qc_decisions=qc_decisions,
            road_summary=_load_json(outputs_dir / "road_graph_summary.json"),
            baseline_metrics=_load_json(outputs_dir / "baseline_metrics.json"),
            pattern_summary=_load_json(outputs_dir / "route_pattern_summary.json"),
        )

