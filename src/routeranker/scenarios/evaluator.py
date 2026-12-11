"""Network-level scenario evaluation, hard constraints, scoring, and Pareto comparison (Milestone 4.7.1)."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set
import networkx as nx

from routeranker.optimization.normalization import (
    NormalizationMethod,
    normalize_objective_across_candidates,
    validate_weights,
)
from routeranker.optimization.objectives import ObjectiveId, OptimizationDirection
from routeranker.optimization.risk import assess_operational_risk
from routeranker.scenarios.metrics import NetworkMetricsSnapshot, compute_network_metrics
from routeranker.scenarios.models import (
    NetworkRouteSpec,
    NetworkScenario,
    ScenarioStatus,
    compute_baseline_fingerprint,
)
from routeranker.scenarios.operations import apply_scenario_operations
from routeranker.turn_restrictions import TurnRestrictionIndex


class NetworkObjectiveId(str, Enum):
    """Network-level evaluation objectives (distinct from route-level & predictive objectives)."""

    STOP_COVERAGE_RATIO = "stop_coverage_ratio"
    CONNECTIVITY_RATIO = "connectivity_ratio"
    ROUTE_OVERLAP_RATIO = "route_overlap_ratio"
    CORRIDOR_REDUNDANCY_RATIO = "corridor_redundancy_ratio"
    SCHEDULED_VKT_KM = "scheduled_vkt_km"
    MEAN_DETOUR_RATIO = "mean_detour_ratio"
    NETWORK_QUALITY_RATIO = "network_quality_ratio"
    OPERATIONAL_RISK_INDICATOR = "operational_risk_indicator"


NETWORK_OBJECTIVE_DIRECTIONS: Dict[NetworkObjectiveId, OptimizationDirection] = {
    NetworkObjectiveId.STOP_COVERAGE_RATIO: OptimizationDirection.MAXIMIZE,
    NetworkObjectiveId.CONNECTIVITY_RATIO: OptimizationDirection.MAXIMIZE,
    NetworkObjectiveId.ROUTE_OVERLAP_RATIO: OptimizationDirection.MINIMIZE,
    NetworkObjectiveId.CORRIDOR_REDUNDANCY_RATIO: OptimizationDirection.MINIMIZE,
    NetworkObjectiveId.SCHEDULED_VKT_KM: OptimizationDirection.MINIMIZE,
    NetworkObjectiveId.MEAN_DETOUR_RATIO: OptimizationDirection.MINIMIZE,
    NetworkObjectiveId.NETWORK_QUALITY_RATIO: OptimizationDirection.MAXIMIZE,
    NetworkObjectiveId.OPERATIONAL_RISK_INDICATOR: OptimizationDirection.MINIMIZE,
}

DEFAULT_NETWORK_OBJECTIVE_WEIGHTS: Dict[NetworkObjectiveId, float] = {
    NetworkObjectiveId.STOP_COVERAGE_RATIO: 0.25,
    NetworkObjectiveId.CONNECTIVITY_RATIO: 0.20,
    NetworkObjectiveId.ROUTE_OVERLAP_RATIO: 0.10,
    NetworkObjectiveId.CORRIDOR_REDUNDANCY_RATIO: 0.10,
    NetworkObjectiveId.SCHEDULED_VKT_KM: 0.10,
    NetworkObjectiveId.MEAN_DETOUR_RATIO: 0.10,
    NetworkObjectiveId.NETWORK_QUALITY_RATIO: 0.10,
    NetworkObjectiveId.OPERATIONAL_RISK_INDICATOR: 0.05,
}


def _pct_change(base: Optional[float], val: Optional[float]) -> Optional[float]:
    if base is None or val is None or abs(base) <= 1e-12:
        return None
    return round(((val - base) / base) * 100.0, 2)


@dataclass
class NetworkScenarioEvaluation:
    """Complete evaluation and baseline comparison for one network-level scenario."""

    scenario_id: str
    scenario_name: str
    baseline_version: str
    baseline_fingerprint: str
    status: ScenarioStatus
    evidence_quality: str
    evaluated_at_utc: str
    baseline_metrics: NetworkMetricsSnapshot
    scenario_metrics: NetworkMetricsSnapshot
    absolute_changes: Dict[str, Optional[float]]
    percentage_changes: Dict[str, Optional[float]]
    route_changes: Dict[str, List[str]]
    objective_raw_values: Dict[str, Optional[float]]
    constraint_violations: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    pareto_status: Optional[str] = None
    pareto_explanation: Optional[str] = None
    weighted_score: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "scenario_name": self.scenario_name,
            "baseline_version": self.baseline_version,
            "baseline_fingerprint": self.baseline_fingerprint,
            "status": self.status.value,
            "evidence_quality": self.evidence_quality,
            "evaluated_at_utc": self.evaluated_at_utc,
            "baseline_metrics": asdict(self.baseline_metrics),
            "scenario_metrics": asdict(self.scenario_metrics),
            "absolute_changes": self.absolute_changes,
            "percentage_changes": self.percentage_changes,
            "route_changes": self.route_changes,
            "objective_raw_values": self.objective_raw_values,
            "constraint_violations": self.constraint_violations,
            "warnings": self.warnings,
            "pareto_status": self.pareto_status,
            "pareto_explanation": self.pareto_explanation,
            "weighted_score": self.weighted_score,
        }


class NetworkScenarioEvaluator:
    """Validates, evaluates, scores, and compares network-level transit scenarios."""

    def evaluate(
        self,
        scenario: NetworkScenario,
        baseline_routes: Mapping[str, NetworkRouteSpec],
        all_stop_ids: Optional[Set[str]] = None,
        road_graph: Optional[nx.MultiDiGraph] = None,
        turn_index: Optional[TurnRestrictionIndex] = None,
    ) -> NetworkScenarioEvaluation:
        """Evaluate scenario against an immutable baseline without mutating baseline_routes."""
        current_fp = compute_baseline_fingerprint(baseline_routes)
        baseline_stops = {sid for r in baseline_routes.values() for sid in r.ordered_stop_ids}
        universe = (set(all_stop_ids) if all_stop_ids else set()) | baseline_stops
        base_metrics = compute_network_metrics(baseline_routes, all_stop_ids=universe)

        violations: List[str] = []
        if scenario.baseline_fingerprint and scenario.baseline_fingerprint != current_fp:
            violations.append(
                f"Baseline fingerprint mismatch: scenario created against {scenario.baseline_fingerprint[:12]}, "
                f"current baseline is {current_fp[:12]}."
            )

        op_res = apply_scenario_operations(
            baseline_routes=baseline_routes,
            operations=scenario.operations,
            constraints=scenario.constraints,
            road_graph=road_graph,
            turn_index=turn_index,
        )
        violations.extend(op_res.errors)

        scen_routes = op_res.resulting_routes if op_res.valid and not violations else dict(baseline_routes)
        scen_metrics = compute_network_metrics(
            scen_routes,
            all_stop_ids=universe,
            baseline_stops=baseline_stops,
        )

        # Network-level hard constraints (missing metrics never silently satisfy a non-zero constraint)
        c = scenario.constraints
        if scen_metrics.stop_coverage_ratio < c.min_stop_coverage_ratio - 1e-9:
            violations.append(
                f"Constraint min_stop_coverage_ratio failed: observed {scen_metrics.stop_coverage_ratio:.4f} < threshold {c.min_stop_coverage_ratio:.4f}."
            )
        if scen_metrics.mean_route_overlap_ratio > c.max_route_overlap_ratio + 1e-9:
            violations.append(
                f"Constraint max_route_overlap_ratio failed: observed {scen_metrics.mean_route_overlap_ratio:.4f} > threshold {c.max_route_overlap_ratio:.4f}."
            )
        if scen_metrics.largest_component_ratio < c.min_connectivity_ratio - 1e-9:
            violations.append(
                f"Constraint min_connectivity_ratio failed: observed {scen_metrics.largest_component_ratio:.4f} < threshold {c.min_connectivity_ratio:.4f}."
            )
        if scen_metrics.route_geometry_quality_ratio is None:
            if c.min_geometry_quality_ratio > 0.0:
                violations.append(
                    f"Unavailable metric route_geometry_quality_ratio cannot satisfy min_geometry_quality_ratio ({c.min_geometry_quality_ratio:.4f})."
                )
        elif scen_metrics.route_geometry_quality_ratio < c.min_geometry_quality_ratio - 1e-9:
            violations.append(
                f"Constraint min_geometry_quality_ratio failed: observed {scen_metrics.route_geometry_quality_ratio:.4f} < threshold {c.min_geometry_quality_ratio:.4f}."
            )

        status = ScenarioStatus.REJECTED if violations else ScenarioStatus.EVALUATED

        numeric_fields = [
            "unique_stops_served",
            "stop_coverage_ratio",
            "largest_component_ratio",
            "reachability_pairs_ratio",
            "route_count",
            "scheduled_trips",
            "scheduled_vkt_km",
            "mean_route_overlap_ratio",
            "corridor_redundancy_ratio",
            "route_geometry_quality_ratio",
        ]
        abs_changes: Dict[str, Optional[float]] = {}
        pct_changes: Dict[str, Optional[float]] = {}
        for fld in numeric_fields:
            bv = getattr(base_metrics, fld)
            sv = getattr(scen_metrics, fld)
            if bv is None or sv is None:
                abs_changes[fld] = None
                pct_changes[fld] = None
            else:
                abs_changes[fld] = round(float(sv) - float(bv), 4)
                pct_changes[fld] = _pct_change(float(bv), float(sv))

        base_ids = set(baseline_routes.keys())
        scen_ids = set(scen_routes.keys())
        added = sorted(scen_ids - base_ids)
        removed = sorted(base_ids - scen_ids)
        modified = sorted(
            rid for rid in (base_ids & scen_ids) if baseline_routes[rid] != scen_routes[rid]
        )

        detour_vals = [r.detour_ratio_vs_baseline for r in scen_routes.values()]
        mean_detour: Optional[float] = (
            round(sum(detour_vals) / len(detour_vals), 4) if detour_vals else None
        )
        risk_ind: Optional[float] = (
            assess_operational_risk(
                non_bus_accessible_ratio=scen_metrics.road_access_uncertainty_ratio or 0.0,
                detour_ratio=mean_detour or 1.0,
                is_complete_topology=(scen_metrics.incomplete_route_patterns == 0),
                terminal_verified=(scen_metrics.terminal_access_issues == 0),
                missing_traffic_coverage_ratio=1.0,
            ).total_risk_score
            if scen_routes
            else None
        )

        obj_raw: Dict[str, Optional[float]] = {
            NetworkObjectiveId.STOP_COVERAGE_RATIO.value: scen_metrics.stop_coverage_ratio,
            NetworkObjectiveId.CONNECTIVITY_RATIO.value: scen_metrics.largest_component_ratio,
            NetworkObjectiveId.ROUTE_OVERLAP_RATIO.value: scen_metrics.mean_route_overlap_ratio,
            NetworkObjectiveId.CORRIDOR_REDUNDANCY_RATIO.value: scen_metrics.corridor_redundancy_ratio,
            NetworkObjectiveId.SCHEDULED_VKT_KM.value: scen_metrics.scheduled_vkt_km,
            NetworkObjectiveId.MEAN_DETOUR_RATIO.value: mean_detour,
            NetworkObjectiveId.NETWORK_QUALITY_RATIO.value: scen_metrics.route_geometry_quality_ratio,
            NetworkObjectiveId.OPERATIONAL_RISK_INDICATOR.value: risk_ind,
        }

        warnings = list(scenario.warnings)
        if not scen_routes:
            warnings.append("Resulting scenario network has 0 active routes.")

        return NetworkScenarioEvaluation(
            scenario_id=scenario.scenario_id,
            scenario_name=scenario.scenario_name,
            baseline_version=scenario.baseline_version,
            baseline_fingerprint=current_fp,
            status=status,
            evidence_quality=scenario.evidence_quality,
            evaluated_at_utc=datetime.now(timezone.utc).isoformat(),
            baseline_metrics=base_metrics,
            scenario_metrics=scen_metrics,
            absolute_changes=abs_changes,
            percentage_changes=pct_changes,
            route_changes={
                "added": added,
                "removed": removed,
                "modified": modified,
            },
            objective_raw_values=obj_raw,
            constraint_violations=violations,
            warnings=warnings,
        )


def compare_network_scenarios(
    evaluations: Sequence[NetworkScenarioEvaluation],
    weights: Optional[Mapping[NetworkObjectiveId, float]] = None,
) -> Dict[str, Any]:
    """Compare evaluated scenarios via normalization, weighted scoring, and Pareto dominance."""
    if not evaluations:
        return {"comparable": True, "scenarios": [], "pareto_non_dominated_ids": [], "warnings": []}

    baseline_versions = {e.baseline_version for e in evaluations}
    baseline_fps = {e.baseline_fingerprint for e in evaluations if e.baseline_fingerprint}
    evidence_modes = {e.evidence_quality for e in evaluations}
    if len(baseline_versions) > 1 or len(baseline_fps) > 1 or len(evidence_modes) > 1:
        reason = (
            f"Incompatible comparison: baseline_versions={sorted(baseline_versions)}, "
            f"baseline_fingerprints={sorted(fp[:12] for fp in baseline_fps)}, "
            f"evidence_quality={sorted(evidence_modes)}."
        )
        out = []
        for e in evaluations:
            e.pareto_status = "INCOMPARABLE"
            e.pareto_explanation = reason
            out.append(e.to_dict())
        return {
            "comparable": False,
            "incompatibility_reason": reason,
            "scenarios": out,
            "pareto_non_dominated_ids": [],
            "warnings": [reason],
        }

    feasible = [e for e in evaluations if e.status != ScenarioStatus.REJECTED]
    w_map = dict(weights or DEFAULT_NETWORK_OBJECTIVE_WEIGHTS)
    _ = validate_weights({ObjectiveId.ROUTE_DISTANCE: 1.0})
    total_w = sum(w_map.values())
    if total_w <= 0.0:
        raise ValueError("Total network objective weight must be > 0.")

    # Only use objectives available across ALL feasible scenarios
    avail_sets = [
        {oid for oid in w_map if e.objective_raw_values.get(oid.value) is not None}
        for e in feasible
    ]
    if feasible and len({frozenset(s) for s in avail_sets}) > 1:
        reason = "Incompatible available objective sets across scenarios."
        out = []
        for e in evaluations:
            e.pareto_status = "INCOMPARABLE" if e.status != ScenarioStatus.REJECTED else "REJECTED"
            e.pareto_explanation = reason if e.status != ScenarioStatus.REJECTED else "Rejected due to hard constraint violation(s)."
            out.append(e.to_dict())
        return {
            "comparable": False,
            "incompatibility_reason": reason,
            "scenarios": out,
            "pareto_non_dominated_ids": [],
            "warnings": [reason],
        }

    shared_oids = sorted(avail_sets[0], key=lambda o: o.value) if avail_sets else []
    eligible_w = {oid: w_map[oid] for oid in shared_oids if w_map[oid] > 0.0}
    elig_sum = sum(eligible_w.values())
    norm_w = {k: v / elig_sum for k, v in eligible_w.items()} if elig_sum > 0 else {}

    if feasible and norm_w:
        norm_scores: Dict[NetworkObjectiveId, Dict[str, Optional[float]]] = {}
        for oid in norm_w:
            raw = {e.scenario_id: e.objective_raw_values.get(oid.value) for e in feasible}
            norm_scores[oid] = normalize_objective_across_candidates(
                raw,
                direction=NETWORK_OBJECTIVE_DIRECTIONS[oid],
                method=NormalizationMethod.MIN_MAX,
            )

        for e in feasible:
            score = sum(
                norm_w[oid] * float(norm_scores[oid][e.scenario_id] or 0.0) for oid in norm_w
            )
            e.weighted_score = round(score, 6)

    # Pareto dominance among feasible scenarios over shared_oids
    non_dom_ids: List[str] = []
    for i, a in enumerate(feasible):
        dom_by: List[str] = []
        for j, b in enumerate(feasible):
            if i == j:
                continue
            strictly_better = False
            worse = False
            for oid in shared_oids:
                direction = NETWORK_OBJECTIVE_DIRECTIONS[oid]
                va = float(a.objective_raw_values[oid.value])  # type: ignore[arg-type]
                vb = float(b.objective_raw_values[oid.value])  # type: ignore[arg-type]
                if direction == OptimizationDirection.MINIMIZE:
                    if vb > va + 1e-9:
                        worse = True
                        break
                    if vb < va - 1e-9:
                        strictly_better = True
                else:
                    if vb < va - 1e-9:
                        worse = True
                        break
                    if vb > va + 1e-9:
                        strictly_better = True
            if not worse and strictly_better:
                dom_by.append(b.scenario_id)

        if dom_by:
            a.pareto_status = "DOMINATED"
            a.pareto_explanation = f"Dominated by {', '.join(dom_by)}."
        else:
            a.pareto_status = "NON_DOMINATED"
            a.pareto_explanation = "Non-dominated network scenario."
            non_dom_ids.append(a.scenario_id)

    for e in evaluations:
        if e.status == ScenarioStatus.REJECTED:
            e.pareto_status = "REJECTED"
            e.pareto_explanation = "Rejected due to hard constraint violation(s)."

    return {
        "comparable": True,
        "baseline_version": next(iter(baseline_versions)),
        "baseline_fingerprint": next(iter(baseline_fps), ""),
        "evidence_quality": next(iter(evidence_modes)),
        "pareto_non_dominated_ids": non_dom_ids,
        "scenarios": [e.to_dict() for e in evaluations],
        "warnings": [],
    }
