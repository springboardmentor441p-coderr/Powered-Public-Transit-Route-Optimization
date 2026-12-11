"""Predictive multi-objective route optimization package (Milestone 4.6)."""

from routeranker.optimization.multi_objective import (
    MultiObjectiveRankingResult,
    RankedCandidate,
    compute_weighted_ranking,
)
from routeranker.optimization.normalization import (
    NormalizationMethod,
    normalize_objective_across_candidates,
    validate_weights,
)
from routeranker.optimization.objectives import (
    OBJECTIVE_DIRECTIONS,
    OBJECTIVE_UNITS,
    ObjectiveId,
    ObjectiveValue,
    OptimizationDirection,
)
from routeranker.optimization.pareto import (
    ParetoCandidateResult,
    ParetoFrontierResult,
    ParetoStatus,
    evaluate_pareto_frontier,
)
from routeranker.optimization.predictive_evaluator import (
    CandidateRouteInput,
    DirectedEdgeSpec,
    EvaluatedCandidateObjectives,
    PredictiveCandidateEvaluator,
)
from routeranker.optimization.profiles import (
    OPTIMIZATION_PROFILES,
    OptimizationProfile,
    ProfileDefinition,
)
from routeranker.optimization.risk import (
    OperationalRiskAssessment,
    OperationalRiskWeights,
    RiskFactor,
    assess_operational_risk,
)
from routeranker.optimization.service import (
    PredictiveOptimizationRequest,
    PredictiveOptimizationResult,
    PredictiveOptimizationService,
)

__all__ = [
    "CandidateRouteInput",
    "DirectedEdgeSpec",
    "EvaluatedCandidateObjectives",
    "MultiObjectiveRankingResult",
    "NormalizationMethod",
    "OBJECTIVE_DIRECTIONS",
    "OBJECTIVE_UNITS",
    "OPTIMIZATION_PROFILES",
    "ObjectiveId",
    "ObjectiveValue",
    "OperationalRiskAssessment",
    "OperationalRiskWeights",
    "OptimizationDirection",
    "OptimizationProfile",
    "ParetoCandidateResult",
    "ParetoFrontierResult",
    "ParetoStatus",
    "PredictiveCandidateEvaluator",
    "PredictiveOptimizationRequest",
    "PredictiveOptimizationResult",
    "PredictiveOptimizationService",
    "ProfileDefinition",
    "RankedCandidate",
    "RiskFactor",
    "assess_operational_risk",
    "compute_weighted_ranking",
    "evaluate_pareto_frontier",
    "normalize_objective_across_candidates",
    "validate_weights",
]

