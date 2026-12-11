"""Network-level scenario modeling, operations, metrics, persistence, and comparison (Milestone 4.7.1)."""

from routeranker.scenarios.evaluator import (
    DEFAULT_NETWORK_OBJECTIVE_WEIGHTS,
    NETWORK_OBJECTIVE_DIRECTIONS,
    NetworkObjectiveId,
    NetworkScenarioEvaluation,
    NetworkScenarioEvaluator,
    compare_network_scenarios,
)
from routeranker.scenarios.metrics import NetworkMetricsSnapshot, compute_network_metrics
from routeranker.scenarios.models import (
    NetworkRouteSpec,
    NetworkScenario,
    NetworkScenarioConstraints,
    NetworkScenarioOperation,
    ScenarioOperationType,
    ScenarioStatus,
    compute_baseline_fingerprint,
)
from routeranker.scenarios.operations import OperationValidationResult, apply_scenario_operations
from routeranker.scenarios.storage import FileNetworkScenarioStore

__all__ = [
    "DEFAULT_NETWORK_OBJECTIVE_WEIGHTS",
    "FileNetworkScenarioStore",
    "NETWORK_OBJECTIVE_DIRECTIONS",
    "NetworkMetricsSnapshot",
    "NetworkObjectiveId",
    "NetworkRouteSpec",
    "NetworkScenario",
    "NetworkScenarioConstraints",
    "NetworkScenarioEvaluation",
    "NetworkScenarioEvaluator",
    "NetworkScenarioOperation",
    "OperationValidationResult",
    "ScenarioOperationType",
    "ScenarioStatus",
    "apply_scenario_operations",
    "compare_network_scenarios",
    "compute_baseline_fingerprint",
    "compute_network_metrics",
]
