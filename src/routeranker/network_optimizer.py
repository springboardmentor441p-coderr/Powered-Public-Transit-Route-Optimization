"""Controlled network optimization and scenario comparison engine (Task 3.8).

Generates, evaluates, and ranks restriction-aware alternative road corridors for
selected GTFS route patterns without modifying the baseline network or claiming
global optimality, passenger-demand gains, or travel-time improvements.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple
import uuid

import networkx as nx
import numpy as np

from routeranker.batch_integrator import atomic_write_json
from routeranker.candidate_filter import compute_pairwise_overlap
from routeranker.config import DiversePathConfig, RoadRouterConfig
from routeranker.diverse_path_generator import DiversePathGenerator
from routeranker.k_shortest_paths import KPathCandidate
from routeranker.network_evaluator import NetworkEvaluator
from routeranker.road_router import DirectedRoadRouter, RoutedEdgeSegment, RouteStatus, RoutingEndpoint
from routeranker.turn_restrictions import TurnRestrictionIndex


@dataclass(frozen=True)
class RankingCriteria:
    """Transparent, configurable weights for ranking feasible alternative paths."""

    detour_weight: float = 0.60
    diversity_weight: float = 0.40
    max_detour_ratio: float = 1.50


@dataclass
class AlternativeProposal:
    """Single evaluated, restriction-compliant alternative road path."""

    rank: int
    candidate_id: str
    ordered_nodes: List[int]
    osm_way_ids: List[int]
    distance_m: float
    detour_ratio: float
    symmetric_overlap_with_baseline: float
    unique_corridor_distance_m: float
    turn_restrictions_enforced: bool
    restriction_compliant: bool
    score: float
    ordered_edges: List[RoutedEdgeSegment] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass
class RouteOptimizationResult:
    """Comparison of baseline route vs. ranked feasible alternatives for one pattern."""

    pattern_id: str
    route_id: str
    route_short_name: str
    baseline_distance_m: float
    baseline_edge_count: int
    baseline_preserved: bool
    status: str  # "ALTERNATIVES_FOUND", "BASELINE_ONLY", "INFEASIBLE"
    alternatives: List[AlternativeProposal] = field(default_factory=list)
    best_alternative_id: Optional[str] = None
    baseline_ordered_nodes: List[int] = field(default_factory=list)
    baseline_ordered_edges: List[RoutedEdgeSegment] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    failure_reason: Optional[str] = None


@dataclass
class OptimizationScenario:
    """Versioned optimization scenario persisted as JSON (FastAPI-ready)."""

    scenario_id: str
    scenario_name: str
    baseline_reference: str
    selected_pattern_ids: List[str]
    ranking_criteria: Dict[str, Any]
    proposals: List[Dict[str, Any]]
    evaluation_metrics: Dict[str, Any]
    changes_from_baseline: Dict[str, Any]
    warnings: List[str]
    limitations: List[str]
    created_at_utc: str
    status: str  # "CREATED", "EVALUATED", "FAILED"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ControlledNetworkOptimizer:
    """Generates and ranks restriction-aware corridor alternatives for selected patterns."""

    def __init__(
        self,
        graph: nx.MultiDiGraph,
        turn_index: Optional[TurnRestrictionIndex] = None,
        router_config: Optional[RoadRouterConfig] = None,
        diverse_config: Optional[DiversePathConfig] = None,
        ranking_criteria: Optional[RankingCriteria] = None,
    ) -> None:
        self.graph = graph
        self.turn_index = turn_index
        self.router_config = router_config or RoadRouterConfig()
        self.ranking_criteria = ranking_criteria or RankingCriteria()
        self.diverse_config = diverse_config or DiversePathConfig(
            target_candidate_count=3,
            max_detour_ratio=self.ranking_criteria.max_detour_ratio,
            use_geodesic_astar=True,
        )
        self.router = DirectedRoadRouter(graph=graph, config=self.router_config, turn_index=turn_index)
        self.diverse_gen = DiversePathGenerator(
            graph=graph,
            router_config=self.router_config,
            diverse_config=self.diverse_config,
            turn_index=turn_index,
        )

    def _score_alternative(self, detour_ratio: float, overlap_ratio: float) -> float:
        """Lower score is better: balances minimal detour with maximal corridor diversity."""
        w_d = self.ranking_criteria.detour_weight
        w_v = self.ranking_criteria.diversity_weight
        return round(w_d * (detour_ratio - 1.0) + w_v * overlap_ratio, 6)

    def optimize_od_pair(
        self,
        pattern_id: str,
        route_id: str,
        route_short_name: str,
        origin: RoutingEndpoint,
        destination: RoutingEndpoint,
    ) -> RouteOptimizationResult:
        """Evaluate baseline O-D path and generate/rank feasible turn-compliant alternatives."""
        base_res = self.router.find_shortest_path(origin, destination)
        if base_res.status != RouteStatus.SUCCESS.value or base_res.total_distance_m <= 0.0:
            return RouteOptimizationResult(
                pattern_id=pattern_id,
                route_id=route_id,
                route_short_name=route_short_name,
                baseline_distance_m=base_res.total_distance_m,
                baseline_edge_count=base_res.edge_count,
                baseline_preserved=True,
                status="INFEASIBLE",
                warnings=base_res.warnings,
                failure_reason=base_res.failure_reason or base_res.status,
            )

        div_res = self.diverse_gen.generate_diverse_paths(origin, destination)
        if not div_res.retained_candidates:
            return RouteOptimizationResult(
                pattern_id=pattern_id,
                route_id=route_id,
                route_short_name=route_short_name,
                baseline_distance_m=base_res.total_distance_m,
                baseline_edge_count=base_res.edge_count,
                baseline_preserved=True,
                status="BASELINE_ONLY",
                baseline_ordered_nodes=base_res.ordered_nodes,
                baseline_ordered_edges=base_res.ordered_edges,
                warnings=base_res.warnings + div_res.warnings,
                failure_reason=div_res.failure_reason,
            )

        proposals: List[AlternativeProposal] = []
        base_cand = KPathCandidate(
            candidate_id=f"{pattern_id}_BASELINE",
            origin_id=origin.endpoint_id,
            destination_id=destination.endpoint_id,
            rank=0,
            ordered_nodes=base_res.ordered_nodes,
            ordered_edges=base_res.ordered_edges,
            osm_way_ids=[],
            total_distance_m=base_res.total_distance_m,
            edge_count=base_res.edge_count,
            node_count=base_res.node_count,
            detour_ratio=1.0,
            algorithm=base_res.algorithm,
            turn_restrictions_enforced=base_res.turn_restrictions_enforced,
            restriction_completeness_status="BASELINE",
            unsupported_restrictions_encountered=base_res.unsupported_restrictions_encountered,
            warnings=base_res.warnings,
            runtime_ms=base_res.runtime_ms,
            validity_status="BASELINE",
        )
        for cand in div_res.retained_candidates:
            # Measure physical corridor overlap against baseline
            ov = compute_pairwise_overlap(base_cand, cand, policy="UNDIRECTED_NODE_PAIR")
            sym_ov = ov.symmetric_overlap_ratio
            uniq_b = ov.unique_distance_b_m
            detour = round(cand.total_distance_m / base_res.total_distance_m, 4)
            if detour > self.ranking_criteria.max_detour_ratio + 1e-6:
                continue
            score = self._score_alternative(detour, sym_ov)
            proposals.append(
                AlternativeProposal(
                    rank=0,
                    candidate_id=cand.candidate_id,
                    ordered_nodes=cand.ordered_nodes,
                    osm_way_ids=cand.osm_way_ids,
                    distance_m=cand.total_distance_m,
                    detour_ratio=detour,
                    symmetric_overlap_with_baseline=round(sym_ov, 4),
                    unique_corridor_distance_m=round(uniq_b, 2),
                    turn_restrictions_enforced=cand.turn_restrictions_enforced,
                    restriction_compliant=len(cand.unsupported_restrictions_encountered) == 0,
                    score=score,
                    ordered_edges=cand.ordered_edges,
                    warnings=cand.warnings,
                )
            )

        proposals.sort(key=lambda p: (p.score, p.distance_m, p.candidate_id))
        for idx, prop in enumerate(proposals, start=1):
            prop.rank = idx

        status = "ALTERNATIVES_FOUND" if len(proposals) > 1 else "BASELINE_ONLY"
        return RouteOptimizationResult(
            pattern_id=pattern_id,
            route_id=route_id,
            route_short_name=route_short_name,
            baseline_distance_m=base_res.total_distance_m,
            baseline_edge_count=base_res.edge_count,
            baseline_preserved=True,
            status=status,
            alternatives=proposals,
            best_alternative_id=proposals[0].candidate_id if proposals else None,
            baseline_ordered_nodes=base_res.ordered_nodes,
            baseline_ordered_edges=base_res.ordered_edges,
            warnings=sorted(set(base_res.warnings + div_res.warnings)),
        )


class ScenarioManager:
    """Creates, evaluates, compares, and persists optimization scenarios as JSON."""

    def __init__(
        self,
        storage_dir: Path = Path("outputs/network_evaluation/scenarios"),
        evaluator: Optional[NetworkEvaluator] = None,
    ) -> None:
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.evaluator = evaluator or NetworkEvaluator()

    def _scenario_path(self, scenario_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", scenario_id):
            raise ValueError(f"Invalid scenario_id format: '{scenario_id}'.")
        resolved = (self.storage_dir / f"{scenario_id}.json").resolve()
        if not resolved.is_relative_to(self.storage_dir.resolve()):
            raise ValueError("Invalid scenario path.")
        return resolved

    def create_scenario(
        self,
        scenario_name: str,
        selected_pattern_ids: List[str],
        baseline_reference: str = "Task_3_6_6_Restriction_Aware_Revalidation",
        ranking_criteria: Optional[RankingCriteria] = None,
        scenario_id: Optional[str] = None,
    ) -> OptimizationScenario:
        sid = scenario_id or f"SCN_{uuid.uuid4().hex[:8]}"
        crit = ranking_criteria or RankingCriteria()
        scn = OptimizationScenario(
            scenario_id=sid,
            scenario_name=scenario_name,
            baseline_reference=baseline_reference,
            selected_pattern_ids=list(selected_pattern_ids),
            ranking_criteria=asdict(crit),
            proposals=[],
            evaluation_metrics={},
            changes_from_baseline={},
            warnings=["Operational status remains NOT_OPERATIONALLY_VALIDATED."],
            limitations=[
                "Local corridor-level optimization only; does not claim global network optimality.",
                "No passenger demand or travel-time model is used.",
            ],
            created_at_utc=datetime.now(timezone.utc).isoformat(),
            status="CREATED",
        )
        atomic_write_json(self._scenario_path(sid), scn.to_dict())
        return scn

    def evaluate_scenario(
        self,
        scenario_id: str,
        optimization_results: List[RouteOptimizationResult],
        baseline_pattern_records: Optional[List[Dict[str, Any]]] = None,
    ) -> OptimizationScenario:
        scn_dict = self.get_scenario(scenario_id)
        detour_ratios: List[float] = []
        overlap_ratios: List[float] = []
        dist_deltas_m: List[float] = []
        alt_found_cnt = 0

        for r in optimization_results:
            if r.status == "ALTERNATIVES_FOUND":
                alt_found_cnt += 1
            for a in r.alternatives:
                if a.detour_ratio > 1.0 or a.symmetric_overlap_with_baseline < 1.0:
                    detour_ratios.append(a.detour_ratio)
                    overlap_ratios.append(a.symmetric_overlap_with_baseline)
            # Compare best non-identical alternative (rank 2 if rank 1 is baseline) or rank 1
            non_base = [a for a in r.alternatives if a.symmetric_overlap_with_baseline < 0.9999]
            if non_base:
                dist_deltas_m.append(round(non_base[0].distance_m - r.baseline_distance_m, 2))

        eval_report = self.evaluator.evaluate_from_records(
            pattern_records=baseline_pattern_records or [],
            alternative_detour_ratios=detour_ratios or None,
            alternative_overlap_ratios=overlap_ratios or None,
        )

        scn_dict["proposals"] = [asdict(r) for r in optimization_results]
        scn_dict["evaluation_metrics"] = eval_report.to_dict()
        scn_dict["changes_from_baseline"] = {
            "patterns_evaluated": len(optimization_results),
            "patterns_with_diverse_alternatives": alt_found_cnt,
            "mean_best_alternative_detour_ratio": round(float(np.mean(detour_ratios)), 4) if detour_ratios else None,
            "mean_corridor_overlap_with_baseline": round(float(np.mean(overlap_ratios)), 4) if overlap_ratios else None,
            "mean_best_alternative_distance_delta_m": round(float(np.mean(dist_deltas_m)), 2) if dist_deltas_m else None,
            "baseline_network_mutated": False,
        }
        scn_dict["status"] = "EVALUATED"
        atomic_write_json(self._scenario_path(scenario_id), scn_dict)
        return OptimizationScenario(**scn_dict)

    def get_scenario(self, scenario_id: str) -> Dict[str, Any]:
        p = self._scenario_path(scenario_id)
        if not p.exists():
            raise FileNotFoundError(f"Scenario not found: {scenario_id}")
        return json.loads(p.read_text(encoding="utf-8"))

    def list_scenarios(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for p in sorted(self.storage_dir.glob("*.json")):
            data = json.loads(p.read_text(encoding="utf-8"))
            out.append(
                {
                    "scenario_id": data["scenario_id"],
                    "scenario_name": data["scenario_name"],
                    "status": data["status"],
                    "created_at_utc": data["created_at_utc"],
                    "selected_patterns_count": len(data.get("selected_pattern_ids") or []),
                }
            )
        return out

    def compare_scenarios(self, scenario_a_id: str, scenario_b_id: str) -> Dict[str, Any]:
        a = self.get_scenario(scenario_a_id)
        b = self.get_scenario(scenario_b_id)
        ca = a.get("changes_from_baseline") or {}
        cb = b.get("changes_from_baseline") or {}
        return {
            "scenario_a": {"scenario_id": a["scenario_id"], "scenario_name": a["scenario_name"], "summary": ca},
            "scenario_b": {"scenario_id": b["scenario_id"], "scenario_name": b["scenario_name"], "summary": cb},
            "delta_patterns_with_alternatives": (cb.get("patterns_with_diverse_alternatives") or 0)
            - (ca.get("patterns_with_diverse_alternatives") or 0),
        }
