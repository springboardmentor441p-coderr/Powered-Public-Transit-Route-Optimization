"""Tests for multi-objective definitions, normalization, weight validation, and ranking (Milestone 4.6)."""

from datetime import datetime, timezone
import pytest

from routeranker.ingestion.schemas import DataMode, QualityFlag
from routeranker.optimization import (
    CandidateRouteInput,
    EvaluatedCandidateObjectives,
    NormalizationMethod,
    ObjectiveId,
    ObjectiveValue,
    OptimizationDirection,
    OptimizationProfile,
    OPTIMIZATION_PROFILES,
    assess_operational_risk,
    compute_weighted_ranking,
    normalize_objective_across_candidates,
    validate_weights,
)


def _obj(
    obj_id: ObjectiveId,
    raw: float | None,
    direction: OptimizationDirection = OptimizationDirection.MINIMIZE,
    available: bool = True,
    reason: str | None = None,
) -> ObjectiveValue:
    return ObjectiveValue(
        objective_id=obj_id,
        raw_value=raw,
        unit="unit",
        direction=direction,
        data_source="test",
        data_mode=DataMode.HISTORICAL,
        quality_status=QualityFlag.VALID if available else QualityFlag.UNAVAILABLE,
        observed_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        available=available,
        unavailable_reason=reason,
    )


def _eval_candidate(cid: str, objectives: dict[ObjectiveId, ObjectiveValue]) -> EvaluatedCandidateObjectives:
    return EvaluatedCandidateObjectives(
        candidate=CandidateRouteInput(
            candidate_id=cid,
            ordered_nodes=[1, 2],
            edges=[],
            distance_m=1000.0,
        ),
        objectives=objectives,
        risk_assessment=assess_operational_risk(),
        segments_with_predictions=0,
        segments_missing_predictions=0,
    )


def test_normalization_minimize_and_maximize() -> None:
    min_norm = normalize_objective_across_candidates(
        {"a": 100.0, "b": 200.0, "c": 300.0},
        direction=OptimizationDirection.MINIMIZE,
        method=NormalizationMethod.MIN_MAX,
    )
    assert min_norm["a"] == pytest.approx(0.0)
    assert min_norm["b"] == pytest.approx(0.5)
    assert min_norm["c"] == pytest.approx(1.0)

    max_norm = normalize_objective_across_candidates(
        {"a": 10.0, "b": 20.0, "c": 30.0},
        direction=OptimizationDirection.MAXIMIZE,
        method=NormalizationMethod.MIN_MAX,
    )
    # Higher raw value is better -> lower normalized cost
    assert max_norm["c"] == pytest.approx(0.0)
    assert max_norm["b"] == pytest.approx(0.5)
    assert max_norm["a"] == pytest.approx(1.0)


def test_normalization_reference_range_and_clipping() -> None:
    norm = normalize_objective_across_candidates(
        {"a": -10.0, "b": 50.0, "c": 150.0},
        direction=OptimizationDirection.MINIMIZE,
        method=NormalizationMethod.REFERENCE_RANGE,
        reference_range=(0.0, 100.0),
        clip=True,
    )
    assert norm["a"] == pytest.approx(0.0)
    assert norm["b"] == pytest.approx(0.5)
    assert norm["c"] == pytest.approx(1.0)


def test_normalization_constant_range_safe_zero() -> None:
    norm = normalize_objective_across_candidates(
        {"a": 42.0, "b": 42.0},
        direction=OptimizationDirection.MINIMIZE,
    )
    assert norm["a"] == 0.0
    assert norm["b"] == 0.0


def test_weight_validation_errors_and_normalization() -> None:
    with pytest.raises(ValueError, match="eligible objective weight"):
        validate_weights({})
    with pytest.raises(ValueError, match="negative"):
        validate_weights({ObjectiveId.ROUTE_DISTANCE: -0.1, ObjectiveId.OPERATIONAL_RISK: 1.0})
    with pytest.raises(ValueError, match="must be > 0"):
        validate_weights({ObjectiveId.ROUTE_DISTANCE: 0.0, ObjectiveId.OPERATIONAL_RISK: 0.0})

    normalized = validate_weights(
        {ObjectiveId.ROUTE_DISTANCE: 3.0, ObjectiveId.OPERATIONAL_RISK: 1.0}
    )
    assert normalized[ObjectiveId.ROUTE_DISTANCE] == pytest.approx(0.75)
    assert normalized[ObjectiveId.OPERATIONAL_RISK] == pytest.approx(0.25)


def test_missing_objective_never_substituted_and_weights_renormalized() -> None:
    c1 = _eval_candidate(
        "c1",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1000.0),
            ObjectiveId.OPERATIONAL_RISK: _obj(ObjectiveId.OPERATIONAL_RISK, 0.2),
            ObjectiveId.PREDICTED_TRAVEL_TIME: _obj(
                ObjectiveId.PREDICTED_TRAVEL_TIME,
                None,
                available=False,
                reason="No traffic forecast",
            ),
        },
    )
    c2 = _eval_candidate(
        "c2",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 2000.0),
            ObjectiveId.OPERATIONAL_RISK: _obj(ObjectiveId.OPERATIONAL_RISK, 0.4),
            ObjectiveId.PREDICTED_TRAVEL_TIME: _obj(
                ObjectiveId.PREDICTED_TRAVEL_TIME,
                None,
                available=False,
                reason="No traffic forecast",
            ),
        },
    )
    res = compute_weighted_ranking(
        [c2, c1],
        requested_weights={
            ObjectiveId.PREDICTED_TRAVEL_TIME: 0.5,
            ObjectiveId.ROUTE_DISTANCE: 0.3,
            ObjectiveId.OPERATIONAL_RISK: 0.2,
        },
    )
    assert ObjectiveId.PREDICTED_TRAVEL_TIME in res.excluded_objectives
    assert res.effective_weights[ObjectiveId.ROUTE_DISTANCE] == pytest.approx(0.6)
    assert res.effective_weights[ObjectiveId.OPERATIONAL_RISK] == pytest.approx(0.4)
    assert res.ranked_candidates[0].candidate_id == "c1"
    assert res.ranked_candidates[0].weighted_score == pytest.approx(0.0)
    assert res.ranked_candidates[1].weighted_score == pytest.approx(1.0)
    # Unavailable objective remains None, never 0.0
    assert res.ranked_candidates[0].objectives[ObjectiveId.PREDICTED_TRAVEL_TIME].raw_value is None


def test_weighted_score_and_maximize_direction_in_ranking() -> None:
    c1 = _eval_candidate(
        "high_demand",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1500.0),
            ObjectiveId.PASSENGER_DEMAND_SUITABILITY: _obj(
                ObjectiveId.PASSENGER_DEMAND_SUITABILITY,
                120.0,
                direction=OptimizationDirection.MAXIMIZE,
            ),
        },
    )
    c2 = _eval_candidate(
        "low_demand",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1000.0),
            ObjectiveId.PASSENGER_DEMAND_SUITABILITY: _obj(
                ObjectiveId.PASSENGER_DEMAND_SUITABILITY,
                20.0,
                direction=OptimizationDirection.MAXIMIZE,
            ),
        },
    )
    res = compute_weighted_ranking(
        [c1, c2],
        requested_weights={
            ObjectiveId.ROUTE_DISTANCE: 0.2,
            ObjectiveId.PASSENGER_DEMAND_SUITABILITY: 0.8,
        },
    )
    assert res.ranked_candidates[0].candidate_id == "high_demand"
    assert res.ranked_candidates[0].weighted_score == pytest.approx(0.2)
    assert res.ranked_candidates[1].weighted_score == pytest.approx(0.8)


def test_all_optimization_profiles_have_valid_weights() -> None:
    for profile in OptimizationProfile:
        pdef = OPTIMIZATION_PROFILES[profile]
        normed = validate_weights(pdef.default_weights)
        assert sum(normed.values()) == pytest.approx(1.0)


def test_nan_inf_and_all_unavailable_errors() -> None:
    with pytest.raises(ValueError, match="finite"):
        validate_weights({ObjectiveId.ROUTE_DISTANCE: float("nan")})
    with pytest.raises(ValueError, match="finite"):
        validate_weights({ObjectiveId.ROUTE_DISTANCE: float("inf")})
    with pytest.raises(ValueError, match="finite"):
        normalize_objective_across_candidates(
            {"a": float("nan")},
            direction=OptimizationDirection.MINIMIZE,
        )
    with pytest.raises(ValueError, match="finite"):
        normalize_objective_across_candidates(
            {"a": 10.0},
            direction=OptimizationDirection.MINIMIZE,
            method=NormalizationMethod.REFERENCE_RANGE,
            reference_range=(0.0, float("inf")),
        )

    c_unavail = _eval_candidate(
        "c_unavail",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(
                ObjectiveId.ROUTE_DISTANCE,
                None,
                available=False,
                reason="Missing",
            )
        },
    )
    with pytest.raises(ValueError, match="No requested objectives"):
        compute_weighted_ranking([c_unavail], requested_weights={ObjectiveId.ROUTE_DISTANCE: 1.0})


def test_partial_objective_availability_across_candidates() -> None:
    c_has = _eval_candidate(
        "c_has",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1000.0),
            ObjectiveId.PREDICTED_TRAVEL_TIME: _obj(ObjectiveId.PREDICTED_TRAVEL_TIME, 120.0),
        },
    )
    c_missing = _eval_candidate(
        "c_missing",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1200.0),
            ObjectiveId.PREDICTED_TRAVEL_TIME: _obj(
                ObjectiveId.PREDICTED_TRAVEL_TIME,
                None,
                available=False,
                reason="Partial segment coverage",
            ),
        },
    )
    res = compute_weighted_ranking(
        [c_has, c_missing],
        requested_weights={
            ObjectiveId.ROUTE_DISTANCE: 0.4,
            ObjectiveId.PREDICTED_TRAVEL_TIME: 0.6,
        },
    )
    assert ObjectiveId.PREDICTED_TRAVEL_TIME in res.excluded_objectives
    assert res.effective_weights == {ObjectiveId.ROUTE_DISTANCE: 1.0}
    assert res.ranked_candidates[0].candidate_id == "c_has"

