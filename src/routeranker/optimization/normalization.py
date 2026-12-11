"""Objective normalization utilities before multi-objective weighted aggregation."""

from enum import Enum
import math
from typing import Dict, Mapping, Optional, Tuple

from routeranker.optimization.objectives import ObjectiveId, OptimizationDirection


class NormalizationMethod(str, Enum):
    """Supported normalization strategies converting heterogeneous units into [0.0, 1.0] cost."""

    MIN_MAX = "MIN_MAX"
    REFERENCE_RANGE = "REFERENCE_RANGE"


def normalize_objective_across_candidates(
    values_by_candidate: Mapping[str, Optional[float]],
    direction: OptimizationDirection,
    method: NormalizationMethod = NormalizationMethod.MIN_MAX,
    reference_range: Optional[Tuple[float, float]] = None,
    clip: bool = True,
) -> Dict[str, Optional[float]]:
    """Normalize available objective values onto a `[0.0, 1.0]` cost scale (`0.0 = best, 1.0 = worst`).

    - Preserves `None` for candidates where the objective is unavailable.
    - Handles constant ranges (`max == min`) safely by assigning `0.0` to all available candidates.
    - Clips values to `[0.0, 1.0]` when `clip=True` under `REFERENCE_RANGE`.
    """
    available_vals = [float(v) for v in values_by_candidate.values() if v is not None]
    if not available_vals:
        return {cid: None for cid in values_by_candidate}
    if any(not math.isfinite(v) for v in available_vals):
        raise ValueError("Objective values must be finite numbers.")

    if method == NormalizationMethod.REFERENCE_RANGE:
        if (
            reference_range is None
            or not math.isfinite(reference_range[0])
            or not math.isfinite(reference_range[1])
            or reference_range[1] < reference_range[0]
        ):
            raise ValueError("Valid finite (min, max) reference_range is required for REFERENCE_RANGE.")
        lo, hi = float(reference_range[0]), float(reference_range[1])
    else:
        lo, hi = float(min(available_vals)), float(max(available_vals))

    span = hi - lo
    out: Dict[str, Optional[float]] = {}
    for cid, val in values_by_candidate.items():
        if val is None:
            out[cid] = None
            continue
        if span <= 1e-12:
            out[cid] = 0.0
            continue
        if direction == OptimizationDirection.MINIMIZE:
            norm = (float(val) - lo) / span
        else:
            norm = (hi - float(val)) / span
        if clip:
            norm = max(0.0, min(1.0, norm))
        out[cid] = round(norm, 6)
    return out


def validate_weights(weights: Mapping[ObjectiveId, float]) -> Dict[ObjectiveId, float]:
    """Validate non-negative weights and normalize their sum to 1.0 across eligible objectives."""
    cleaned: Dict[ObjectiveId, float] = {}
    for obj_id, w in weights.items():
        fw = float(w)
        if not math.isfinite(fw):
            raise ValueError(f"Objective weight for {obj_id.value} must be finite: {w}")
        if fw < 0.0:
            raise ValueError(f"Objective weight for {obj_id.value} cannot be negative: {w}")
        if fw > 0.0:
            cleaned[obj_id] = fw
    total = sum(cleaned.values())
    if total <= 0.0:
        raise ValueError("At least one eligible objective weight must be > 0.")
    return {k: round(v / total, 6) for k, v in cleaned.items()}

