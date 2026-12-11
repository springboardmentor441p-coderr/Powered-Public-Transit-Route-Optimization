"""Atomic file-based persistence and recovery for network-level scenarios (Milestone 4.7.1)."""

from dataclasses import asdict
import json
import logging
from pathlib import Path
import re
import threading
from typing import Any, Dict, List, Optional, Tuple

from routeranker.batch_integrator import atomic_write_json
from routeranker.optimization.predictive_evaluator import DirectedEdgeSpec
from routeranker.optimization.profiles import OptimizationProfile
from routeranker.scenarios.evaluator import NetworkScenarioEvaluation
from routeranker.scenarios.metrics import NetworkMetricsSnapshot
from routeranker.scenarios.models import (
    NetworkRouteSpec,
    NetworkScenario,
    NetworkScenarioConstraints,
    NetworkScenarioOperation,
    ScenarioOperationType,
    ScenarioStatus,
)

logger = logging.getLogger("routeranker.scenarios.storage")


def _deserialize_route(data: Dict[str, Any]) -> NetworkRouteSpec:
    return NetworkRouteSpec(
        route_id=str(data["route_id"]),
        pattern_id=str(data["pattern_id"]),
        route_short_name=str(data.get("route_short_name", "")),
        ordered_stop_ids=[str(s) for s in data["ordered_stop_ids"]],
        ordered_nodes=[int(n) for n in data["ordered_nodes"]],
        edges=[
            DirectedEdgeSpec(
                u=int(e["u"]),
                v=int(e["v"]),
                key=int(e.get("key", 0)),
                length_m=float(e["length_m"]),
                bus_accessible=bool(e.get("bus_accessible", True)),
            )
            for e in data["edges"]
        ],
        distance_m=float(data["distance_m"]),
        scheduled_trips_per_day=float(data.get("scheduled_trips_per_day", 0.0)),
        is_complete_topology=bool(data.get("is_complete_topology", True)),
        terminal_verified=bool(data.get("terminal_verified", True)),
        restriction_compliant=bool(data.get("restriction_compliant", True)),
        shape_deviation_m=float(data.get("shape_deviation_m", 0.0)),
        detour_ratio_vs_baseline=float(data.get("detour_ratio_vs_baseline", 1.0)),
    )


def _deserialize_scenario(data: Dict[str, Any]) -> NetworkScenario:
    ops = [
        NetworkScenarioOperation(
            operation_id=str(op["operation_id"]),
            operation_type=ScenarioOperationType(op["operation_type"]),
            target_route_id=str(op["target_route_id"]),
            target_pattern_id=op.get("target_pattern_id"),
            replacement_route=_deserialize_route(op["replacement_route"]) if op.get("replacement_route") else None,
            modified_fields=op.get("modified_fields"),
            reason=str(op.get("reason", "")),
        )
        for op in (data.get("operations") or [])
    ]
    c_raw = data.get("constraints") or {}
    constraints = NetworkScenarioConstraints(
        max_detour_ratio=float(c_raw.get("max_detour_ratio", 1.50)),
        min_stop_coverage_ratio=float(c_raw.get("min_stop_coverage_ratio", 0.0)),
        max_route_overlap_ratio=float(c_raw.get("max_route_overlap_ratio", 1.0)),
        min_connectivity_ratio=float(c_raw.get("min_connectivity_ratio", 0.0)),
        min_geometry_quality_ratio=float(c_raw.get("min_geometry_quality_ratio", 0.0)),
        require_turn_restriction_compliance=bool(c_raw.get("require_turn_restriction_compliance", True)),
        require_terminal_access=bool(c_raw.get("require_terminal_access", True)),
    )
    return NetworkScenario(
        scenario_id=str(data["scenario_id"]),
        scenario_name=str(data["scenario_name"]),
        description=str(data.get("description", "")),
        baseline_version=str(data["baseline_version"]),
        baseline_fingerprint=str(data.get("baseline_fingerprint", "")),
        profile=OptimizationProfile(data.get("profile", "BALANCED")),
        operations=ops,
        constraints=constraints,
        status=ScenarioStatus(data.get("status", "DRAFT")),
        evidence_quality=str(data.get("evidence_quality", "SCHEDULE_AND_TOPOLOGY_DERIVED")),
        created_at_utc=str(data["created_at_utc"]),
        warnings=list(data.get("warnings") or []),
        limitations=list(data.get("limitations") or []),
        metadata=dict(data.get("metadata") or {}),
    )


def _deserialize_evaluation(data: Dict[str, Any]) -> NetworkScenarioEvaluation:
    return NetworkScenarioEvaluation(
        scenario_id=str(data["scenario_id"]),
        scenario_name=str(data["scenario_name"]),
        baseline_version=str(data["baseline_version"]),
        baseline_fingerprint=str(data.get("baseline_fingerprint", "")),
        status=ScenarioStatus(data["status"]),
        evidence_quality=str(data["evidence_quality"]),
        evaluated_at_utc=str(data["evaluated_at_utc"]),
        baseline_metrics=NetworkMetricsSnapshot(**data["baseline_metrics"]),
        scenario_metrics=NetworkMetricsSnapshot(**data["scenario_metrics"]),
        absolute_changes=dict(data["absolute_changes"]),
        percentage_changes=dict(data["percentage_changes"]),
        route_changes=dict(data["route_changes"]),
        objective_raw_values=dict(data["objective_raw_values"]),
        constraint_violations=list(data.get("constraint_violations") or []),
        warnings=list(data.get("warnings") or []),
        pareto_status=data.get("pareto_status"),
        pareto_explanation=data.get("pareto_explanation"),
        weighted_score=data.get("weighted_score"),
    )


class FileNetworkScenarioStore:
    """Thread-safe atomic JSON persistence for network scenarios and evaluations."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = Path(base_dir)
        self.scenarios_dir = self.base_dir / "scenarios"
        self.evaluations_dir = self.base_dir / "evaluations"
        self.scenarios_dir.mkdir(parents=True, exist_ok=True)
        self.evaluations_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.corrupt_files: List[str] = []

    def _validate_id(self, scenario_id: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", scenario_id):
            raise ValueError(f"Invalid scenario_id format: '{scenario_id}'.")

    def _scenario_path(self, scenario_id: str) -> Path:
        self._validate_id(scenario_id)
        resolved = (self.scenarios_dir / f"{scenario_id}.json").resolve()
        if not resolved.is_relative_to(self.scenarios_dir.resolve()):
            raise ValueError("Invalid scenario path.")
        return resolved

    def _evaluation_path(self, scenario_id: str) -> Path:
        self._validate_id(scenario_id)
        resolved = (self.evaluations_dir / f"{scenario_id}.json").resolve()
        if not resolved.is_relative_to(self.evaluations_dir.resolve()):
            raise ValueError("Invalid evaluation path.")
        return resolved

    def save_scenario(self, scenario: NetworkScenario, overwrite: bool = False) -> None:
        path = self._scenario_path(scenario.scenario_id)
        with self._lock:
            if not overwrite and path.exists():
                raise FileExistsError(f"Scenario '{scenario.scenario_id}' already exists.")
            payload = {
                "scenario_id": scenario.scenario_id,
                "scenario_name": scenario.scenario_name,
                "description": scenario.description,
                "baseline_version": scenario.baseline_version,
                "baseline_fingerprint": scenario.baseline_fingerprint,
                "profile": scenario.profile.value,
                "operations": [asdict(op) for op in scenario.operations],
                "constraints": asdict(scenario.constraints),
                "status": scenario.status.value,
                "evidence_quality": scenario.evidence_quality,
                "created_at_utc": scenario.created_at_utc,
                "warnings": scenario.warnings,
                "limitations": scenario.limitations,
                "metadata": scenario.metadata,
            }
            atomic_write_json(path, payload)

    def save_evaluation(self, evaluation: NetworkScenarioEvaluation) -> None:
        path = self._evaluation_path(evaluation.scenario_id)
        with self._lock:
            atomic_write_json(path, evaluation.to_dict())

    def load_all(self) -> Tuple[Dict[str, NetworkScenario], Dict[str, NetworkScenarioEvaluation]]:
        scenarios: Dict[str, NetworkScenario] = {}
        evaluations: Dict[str, NetworkScenarioEvaluation] = {}
        with self._lock:
            self.corrupt_files = []
            for p in sorted(self.scenarios_dir.glob("*.json")):
                try:
                    raw = json.loads(p.read_text(encoding="utf-8"))
                    scn = _deserialize_scenario(raw)
                    scenarios[scn.scenario_id] = scn
                except Exception as exc:
                    logger.warning("Skipping corrupt network scenario file %s: %s", p, exc)
                    self.corrupt_files.append(str(p))

            for p in sorted(self.evaluations_dir.glob("*.json")):
                try:
                    raw = json.loads(p.read_text(encoding="utf-8"))
                    ev = _deserialize_evaluation(raw)
                    evaluations[ev.scenario_id] = ev
                except Exception as exc:
                    logger.warning("Skipping corrupt network evaluation file %s: %s", p, exc)
                    self.corrupt_files.append(str(p))

        return scenarios, evaluations

