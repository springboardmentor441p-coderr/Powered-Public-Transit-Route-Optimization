"""Pareto-dominance evaluation across comparable objectives (Milestone 4.6)."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Sequence

from routeranker.optimization.objectives import ObjectiveId, OptimizationDirection
from routeranker.optimization.predictive_evaluator import EvaluatedCandidateObjectives


class ParetoStatus(str, Enum):
    """Pareto frontier classification."""

    NON_DOMINATED = "NON_DOMINATED"
    DOMINATED = "DOMINATED"
    INCOMPARABLE = "INCOMPARABLE"


@dataclass(frozen=True)
class ParetoCandidateResult:
    """Pareto dominance classification and explanation for one candidate."""

    candidate_id: str
    status: ParetoStatus
    dominated_by: List[str] = field(default_factory=list)
    dominating_objectives: List[str] = field(default_factory=list)
    explanation: str = ""


@dataclass(frozen=True)
class ParetoFrontierResult:
    """Complete Pareto frontier grouping."""

    non_dominated_ids: List[str]
    dominated_ids: List[str]
    incomparable_ids: List[str]
    results: Dict[str, ParetoCandidateResult]


def _check_pair_comparability(
    a: EvaluatedCandidateObjectives,
    b: EvaluatedCandidateObjectives,
    objective_ids: Sequence[ObjectiveId],
) -> tuple[bool, Optional[str]]:
    """Verify two candidates share identical available objectives, horizons, modes, and directions."""
    if a.forecast_horizon_minutes != b.forecast_horizon_minutes:
        return (
            False,
            f"Different forecast horizons ({a.forecast_horizon_minutes}m vs {b.forecast_horizon_minutes}m).",
        )

    avail_a = {
        oid
        for oid in objective_ids
        if oid in a.objectives and a.objectives[oid].available and a.objectives[oid].raw_value is not None
    }
    avail_b = {
        oid
        for oid in objective_ids
        if oid in b.objectives and b.objectives[oid].available and b.objectives[oid].raw_value is not None
    }
    if not avail_a or not avail_b:
        return False, "No available objectives to compare."
    if avail_a != avail_b:
        diff = sorted(o.value for o in (avail_a ^ avail_b))
        return False, f"Incompatible available objective sets (diff: {', '.join(diff)})."

    for oid in avail_a:
        oa = a.objectives[oid]
        ob = b.objectives[oid]
        if oa.direction != ob.direction:
            return False, f"Conflicting directions for {oid.value} ({oa.direction.value} vs {ob.direction.value})."
        if oa.data_mode != ob.data_mode:
            return False, f"Different evidence modes for {oid.value} ({oa.data_mode.value} vs {ob.data_mode.value})."

    return True, None


def _dominates(
    a: EvaluatedCandidateObjectives,
    b: EvaluatedCandidateObjectives,
    objective_ids: Sequence[ObjectiveId],
) -> tuple[bool, List[str]]:
    """Return `(True, strictly_better_obj_names)` if `a` Pareto-dominates `b` on compatible objectives."""
    comparable, _ = _check_pair_comparability(a, b, objective_ids)
    if not comparable:
        return False, []

    shared = [
        oid
        for oid in objective_ids
        if oid in a.objectives
        and oid in b.objectives
        and a.objectives[oid].available
        and b.objectives[oid].available
        and a.objectives[oid].raw_value is not None
        and b.objectives[oid].raw_value is not None
    ]
    if not shared:
        return False, []

    strictly_better: List[str] = []
    for oid in shared:
        va = float(a.objectives[oid].raw_value)  # type: ignore[arg-type]
        vb = float(b.objectives[oid].raw_value)  # type: ignore[arg-type]
        direction = a.objectives[oid].direction
        if direction == OptimizationDirection.MINIMIZE:
            if va > vb + 1e-9:
                return False, []
            if va < vb - 1e-9:
                strictly_better.append(oid.value)
        else:
            if va < vb - 1e-9:
                return False, []
            if va > vb + 1e-9:
                strictly_better.append(oid.value)

    return len(strictly_better) > 0, strictly_better


def evaluate_pareto_frontier(
    evaluated: Sequence[EvaluatedCandidateObjectives],
    objective_ids: Sequence[ObjectiveId],
) -> ParetoFrontierResult:
    """Classify candidates into NON_DOMINATED, DOMINATED, or INCOMPARABLE."""
    results: Dict[str, ParetoCandidateResult] = {}
    non_dom: List[str] = []
    dom: List[str] = []
    incomp: List[str] = []

    for i, cand in enumerate(evaluated):
        cid = cand.candidate.candidate_id
        incompat_reasons: List[str] = []
        has_comparable_peer = False
        for j, peer in enumerate(evaluated):
            if i == j:
                continue
            ok, reason = _check_pair_comparability(cand, peer, objective_ids)
            if ok:
                has_comparable_peer = True
            elif reason:
                incompat_reasons.append(reason)

        if len(evaluated) > 1 and not has_comparable_peer:
            incomp.append(cid)
            unique_reasons = sorted(set(incompat_reasons))
            results[cid] = ParetoCandidateResult(
                candidate_id=cid,
                status=ParetoStatus.INCOMPARABLE,
                explanation=" ".join(unique_reasons) or "No compatible peers for Pareto comparison.",
            )
            continue

        dominated_by: List[str] = []
        causing_objs: set[str] = set()
        for j, peer in enumerate(evaluated):
            if i == j:
                continue
            is_dom, objs = _dominates(peer, cand, objective_ids)
            if is_dom:
                dominated_by.append(peer.candidate.candidate_id)
                causing_objs.update(objs)

        if dominated_by:
            dom.append(cid)
            results[cid] = ParetoCandidateResult(
                candidate_id=cid,
                status=ParetoStatus.DOMINATED,
                dominated_by=dominated_by,
                dominating_objectives=sorted(causing_objs),
                explanation=(
                    f"Dominated by {', '.join(dominated_by)} on {', '.join(sorted(causing_objs))}."
                ),
            )
        else:
            non_dom.append(cid)
            results[cid] = ParetoCandidateResult(
                candidate_id=cid,
                status=ParetoStatus.NON_DOMINATED,
                explanation="Non-dominated Pareto frontier candidate.",
            )

    return ParetoFrontierResult(
        non_dominated_ids=non_dom,
        dominated_ids=dom,
        incomparable_ids=incomp,
        results=results,
    )

