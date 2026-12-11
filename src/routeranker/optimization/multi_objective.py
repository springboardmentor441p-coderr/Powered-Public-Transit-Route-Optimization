"""Weighted multi-objective ranking with explicit normalization and excluded-objective reporting."""

from dataclasses import dataclass, field, replace
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from routeranker.optimization.normalization import (
    NormalizationMethod,
    normalize_objective_across_candidates,
    validate_weights,
)
from routeranker.optimization.objectives import OBJECTIVE_DIRECTIONS, ObjectiveId, ObjectiveValue
from routeranker.optimization.predictive_evaluator import EvaluatedCandidateObjectives


@dataclass(frozen=True)
class RankedCandidate:
    """Multi-objective scored candidate with full objective attribution."""

    rank: int
    candidate_id: str
    objectives: Dict[ObjectiveId, ObjectiveValue]
    applied_weights: Dict[ObjectiveId, float]
    excluded_objectives: Dict[ObjectiveId, str]
    weighted_score: float  # Lower is better ([0.0, 1.0] normalized cost)
    explanation: str


@dataclass(frozen=True)
class MultiObjectiveRankingResult:
    """Complete weighted ranking across a set of feasible candidates."""

    ranked_candidates: List[RankedCandidate]
    effective_weights: Dict[ObjectiveId, float]
    excluded_objectives: Dict[ObjectiveId, str]
    warnings: List[str] = field(default_factory=list)


def compute_weighted_ranking(
    evaluated: Sequence[EvaluatedCandidateObjectives],
    requested_weights: Mapping[ObjectiveId, float],
    normalization_method: NormalizationMethod = NormalizationMethod.MIN_MAX,
    reference_ranges: Optional[Mapping[ObjectiveId, Tuple[float, float]]] = None,
) -> MultiObjectiveRankingResult:
    """Normalize eligible objectives and compute transparent weighted cost scores."""
    validated_req = validate_weights(requested_weights)
    if not evaluated:
        return MultiObjectiveRankingResult(
            ranked_candidates=[],
            effective_weights={},
            excluded_objectives={},
        )

    # Determine objectives available across ALL candidates so weights remain comparable
    eligible_weights: Dict[ObjectiveId, float] = {}
    excluded: Dict[ObjectiveId, str] = {}
    warnings: List[str] = []

    for obj_id, w in validated_req.items():
        avail_all = all(
            obj_id in e.objectives and e.objectives[obj_id].available for e in evaluated
        )
        if avail_all:
            eligible_weights[obj_id] = w
        else:
            reasons = {
                e.objectives[obj_id].unavailable_reason or "Unavailable"
                for e in evaluated
                if obj_id in e.objectives and not e.objectives[obj_id].available
            }
            excluded[obj_id] = "; ".join(sorted(reasons)) or "Unavailable for one or more candidates."

    if not eligible_weights:
        raise ValueError("No requested objectives are available across all candidates.")

    # Renormalize eligible weights and record explicitly
    effective_weights = validate_weights(eligible_weights)
    if excluded:
        warnings.append(
            "Renormalized weights over available objectives; excluded: "
            + ", ".join(k.value for k in excluded.keys())
        )

    # Normalize each eligible objective across candidates
    norm_maps: Dict[ObjectiveId, Dict[str, Optional[float]]] = {}
    for obj_id in effective_weights:
        raw_map = {e.candidate.candidate_id: e.objectives[obj_id].raw_value for e in evaluated}
        ref_rng = reference_ranges.get(obj_id) if reference_ranges else None
        norm_maps[obj_id] = normalize_objective_across_candidates(
            raw_map,
            direction=OBJECTIVE_DIRECTIONS[obj_id],
            method=normalization_method,
            reference_range=ref_rng,
        )

    scored: List[Tuple[float, EvaluatedCandidateObjectives, Dict[ObjectiveId, ObjectiveValue]]] = []
    for e in evaluated:
        cid = e.candidate.candidate_id
        updated_objs: Dict[ObjectiveId, ObjectiveValue] = {}
        total_score = 0.0
        for obj_id, obj_val in e.objectives.items():
            if obj_id in effective_weights:
                norm_v = norm_maps[obj_id][cid]
                w = effective_weights[obj_id]
                contrib = round((norm_v or 0.0) * w, 6)
                total_score += contrib
                updated_objs[obj_id] = replace(
                    obj_val,
                    normalized_value=norm_v,
                    weight=w,
                    weighted_contribution=contrib,
                )
            else:
                updated_objs[obj_id] = obj_val
        scored.append((round(total_score, 6), e, updated_objs))

    scored.sort(key=lambda item: (item[0], item[1].candidate.distance_m, item[1].candidate.candidate_id))

    ranked: List[RankedCandidate] = []
    for idx, (score, e, objs) in enumerate(scored, start=1):
        parts = [
            f"{oid.value}={objs[oid].raw_value} {objs[oid].unit} (w={effective_weights[oid]:.2f})"
            for oid in effective_weights
        ]
        explanation = f"Rank #{idx} (score={score:.4f}): " + "; ".join(parts)
        ranked.append(
            RankedCandidate(
                rank=idx,
                candidate_id=e.candidate.candidate_id,
                objectives=objs,
                applied_weights=effective_weights,
                excluded_objectives=excluded,
                weighted_score=score,
                explanation=explanation,
            )
        )

    return MultiObjectiveRankingResult(
        ranked_candidates=ranked,
        effective_weights=effective_weights,
        excluded_objectives=excluded,
        warnings=warnings,
    )

