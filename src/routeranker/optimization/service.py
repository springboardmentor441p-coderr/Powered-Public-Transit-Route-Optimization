"""Predictive multi-objective route optimization orchestrator (Milestone 4.6)."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence
import uuid

from routeranker.ingestion.schemas import DataMode
from routeranker.optimization.multi_objective import MultiObjectiveRankingResult, compute_weighted_ranking
from routeranker.optimization.objectives import ObjectiveId
from routeranker.optimization.pareto import ParetoFrontierResult, evaluate_pareto_frontier
from routeranker.optimization.predictive_evaluator import (
    CandidateRouteInput,
    EvaluatedCandidateObjectives,
    PredictiveCandidateEvaluator,
)
from routeranker.optimization.profiles import OPTIMIZATION_PROFILES, OptimizationProfile


@dataclass(frozen=True)
class PredictiveOptimizationRequest:
    """Configuration for one predictive multi-objective optimization run."""

    origin_stop_id: str
    destination_stop_id: str
    candidate_count: int = 3
    forecast_horizon_minutes: int = 15
    profile: OptimizationProfile = OptimizationProfile.BALANCED
    custom_weights: Optional[Dict[ObjectiveId, float]] = None
    max_detour_ratio: float = 1.50
    route_id: Optional[str] = None
    require_live_evidence: bool = False


@dataclass
class PredictiveOptimizationResult:
    """Complete explainable predictive optimization outcome with baseline & evidence provenance."""

    optimization_id: str
    timestamp_utc: datetime
    profile: OptimizationProfile
    forecast_horizon_minutes: int
    evaluation_mode: str  # "PREDICTIVE_EVIDENCE_BACKED" | "STATIC_EVALUATION" | "LIMITED_EVIDENCE"
    production_evidence_backed: bool
    baseline: Optional[EvaluatedCandidateObjectives]
    ranking: MultiObjectiveRankingResult
    pareto: ParetoFrontierResult
    rejected_candidates: List[Dict[str, str]] = field(default_factory=list)
    missing_evidence: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


class PredictiveOptimizationService:
    """Evaluates, constrains, ranks, and compares candidate transit corridors."""

    def __init__(self, evaluator: Optional[PredictiveCandidateEvaluator] = None) -> None:
        self.evaluator = evaluator or PredictiveCandidateEvaluator()

    def optimize_candidates(
        self,
        request: PredictiveOptimizationRequest,
        baseline_candidate: Optional[CandidateRouteInput],
        candidates: Sequence[CandidateRouteInput],
        now_utc: Optional[datetime] = None,
    ) -> PredictiveOptimizationResult:
        now = now_utc or datetime.now(timezone.utc)
        if request.forecast_horizon_minutes not in (15, 30, 60):
            raise ValueError("forecast_horizon_minutes must be one of 15, 30, or 60.")

        profile_def = OPTIMIZATION_PROFILES[request.profile]
        weights = request.custom_weights if request.custom_weights is not None else profile_def.default_weights

        # Enforce hard routing constraints before evaluation (never merely penalize violations)
        feasible: List[CandidateRouteInput] = []
        rejected: List[Dict[str, str]] = []
        for c in candidates:
            if not c.restriction_compliant:
                rejected.append(
                    {"candidate_id": c.candidate_id, "reason": "Violates hard turn-restriction constraint."}
                )
                continue
            if c.detour_ratio > request.max_detour_ratio:
                rejected.append(
                    {
                        "candidate_id": c.candidate_id,
                        "reason": f"Detour ratio {c.detour_ratio:.3f} exceeds max_detour_ratio {request.max_detour_ratio:.3f}.",
                    }
                )
                continue
            feasible.append(c)

        feasible = feasible[: request.candidate_count]

        # Keep baseline evaluation separate from alternatives
        eval_baseline = (
            self.evaluator.evaluate_candidate(
                baseline_candidate, horizon_minutes=request.forecast_horizon_minutes, now_utc=now
            )
            if baseline_candidate is not None
            else None
        )

        evaluated = [
            self.evaluator.evaluate_candidate(
                c, horizon_minutes=request.forecast_horizon_minutes, now_utc=now
            )
            for c in feasible
        ]

        ranking = compute_weighted_ranking(evaluated, requested_weights=weights)
        pareto = evaluate_pareto_frontier(evaluated, objective_ids=list(weights.keys()))

        # Evidence transparency & static fallback detection
        missing_ev: List[str] = []
        for oid, reason in ranking.excluded_objectives.items():
            missing_ev.append(f"{oid.value}: {reason}")

        has_predictive = any(
            e.objectives[ObjectiveId.PREDICTED_TRAVEL_TIME].available
            or e.objectives[ObjectiveId.PASSENGER_DEMAND_SUITABILITY].available
            for e in evaluated
        )
        uses_sim = any(
            obj.data_mode == DataMode.SIMULATED_NOT_LIVE
            for e in evaluated
            for obj in e.objectives.values()
            if obj.available
        )

        if not evaluated:
            eval_mode = "LIMITED_EVIDENCE"
        elif has_predictive and not uses_sim:
            eval_mode = "PREDICTIVE_EVIDENCE_BACKED"
        elif has_predictive and uses_sim:
            eval_mode = "LIMITED_EVIDENCE"
        else:
            eval_mode = "STATIC_EVALUATION"

        warnings = list(ranking.warnings)
        if request.require_live_evidence and eval_mode != "PREDICTIVE_EVIDENCE_BACKED":
            warnings.append(
                "require_live_evidence=True requested, but live/validated predictive feeds are unavailable."
            )
        if eval_mode == "STATIC_EVALUATION":
            warnings.append(
                "Static evaluation mode: traffic, demand, and AVL telemetry are unavailable; ranking reflects graph distance and engineering risk only."
            )

        return PredictiveOptimizationResult(
            optimization_id=f"popt_{uuid.uuid4().hex[:12]}",
            timestamp_utc=now,
            profile=request.profile,
            forecast_horizon_minutes=request.forecast_horizon_minutes,
            evaluation_mode=eval_mode,
            production_evidence_backed=(eval_mode == "PREDICTIVE_EVIDENCE_BACKED"),
            baseline=eval_baseline,
            ranking=ranking,
            pareto=pareto,
            rejected_candidates=rejected,
            missing_evidence=missing_ev,
            warnings=warnings,
        )

