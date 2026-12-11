"""Tests for Pareto frontier dominance and comparability (Milestone 4.6)."""

from datetime import datetime, timezone

from routeranker.ingestion.schemas import DataMode, QualityFlag
from routeranker.optimization import (
    CandidateRouteInput,
    EvaluatedCandidateObjectives,
    ObjectiveId,
    ObjectiveValue,
    OptimizationDirection,
    ParetoStatus,
    assess_operational_risk,
    evaluate_pareto_frontier,
)


def _obj(
    obj_id: ObjectiveId,
    raw: float | None,
    direction: OptimizationDirection = OptimizationDirection.MINIMIZE,
    available: bool = True,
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
        unavailable_reason=None if available else "Unavailable",
    )


def _cand(
    cid: str,
    objectives: dict[ObjectiveId, ObjectiveValue],
    horizon: int = 15,
) -> EvaluatedCandidateObjectives:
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
        forecast_horizon_minutes=horizon,
    )


def test_pareto_dominance_and_tradeoff_frontier() -> None:
    # A: fast & short (non-dominated)
    a = _cand(
        "A",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1000.0),
            ObjectiveId.OPERATIONAL_RISK: _obj(ObjectiveId.OPERATIONAL_RISK, 0.30),
        },
    )
    # B: longer but lower risk -> trades off distance vs risk (non-dominated)
    b = _cand(
        "B",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1200.0),
            ObjectiveId.OPERATIONAL_RISK: _obj(ObjectiveId.OPERATIONAL_RISK, 0.10),
        },
    )
    # C: strictly worse than A on both distance and risk (dominated by A)
    c = _cand(
        "C",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1300.0),
            ObjectiveId.OPERATIONAL_RISK: _obj(ObjectiveId.OPERATIONAL_RISK, 0.40),
        },
    )

    frontier = evaluate_pareto_frontier(
        [a, b, c],
        objective_ids=[ObjectiveId.ROUTE_DISTANCE, ObjectiveId.OPERATIONAL_RISK],
    )
    assert set(frontier.non_dominated_ids) == {"A", "B"}
    assert frontier.dominated_ids == ["C"]
    assert frontier.results["C"].status == ParetoStatus.DOMINATED
    assert frontier.results["C"].dominated_by == ["A", "B"]


def test_pareto_incomparable_when_objective_availability_differs() -> None:
    a = _cand(
        "A_time_only",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, None, available=False),
            ObjectiveId.PREDICTED_TRAVEL_TIME: _obj(ObjectiveId.PREDICTED_TRAVEL_TIME, 300.0),
        },
    )
    b = _cand(
        "B_dist_only",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1200.0),
            ObjectiveId.PREDICTED_TRAVEL_TIME: _obj(
                ObjectiveId.PREDICTED_TRAVEL_TIME,
                None,
                available=False,
            ),
        },
    )

    frontier = evaluate_pareto_frontier(
        [a, b],
        objective_ids=[ObjectiveId.ROUTE_DISTANCE, ObjectiveId.PREDICTED_TRAVEL_TIME],
    )
    assert frontier.results["A_time_only"].status == ParetoStatus.INCOMPARABLE
    assert frontier.results["B_dist_only"].status == ParetoStatus.INCOMPARABLE
    assert set(frontier.incomparable_ids) == {"A_time_only", "B_dist_only"}


def test_pareto_prevents_artificial_advantage_from_missing_objective() -> None:
    # B is shorter on distance, but missing travel time — must NOT dominate A
    a = _cand(
        "A_full",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1000.0),
            ObjectiveId.PREDICTED_TRAVEL_TIME: _obj(ObjectiveId.PREDICTED_TRAVEL_TIME, 200.0),
        },
    )
    b = _cand(
        "B_missing_time",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 900.0),
            ObjectiveId.PREDICTED_TRAVEL_TIME: _obj(ObjectiveId.PREDICTED_TRAVEL_TIME, None, available=False),
        },
    )
    frontier = evaluate_pareto_frontier(
        [a, b],
        objective_ids=[ObjectiveId.ROUTE_DISTANCE, ObjectiveId.PREDICTED_TRAVEL_TIME],
    )
    assert frontier.results["A_full"].status == ParetoStatus.INCOMPARABLE
    assert frontier.results["B_missing_time"].status == ParetoStatus.INCOMPARABLE
    assert "Incompatible available objective sets" in frontier.results["B_missing_time"].explanation


def test_pareto_missing_in_both_and_equal_candidates() -> None:
    # Missing same objective in both -> comparable on remaining shared objective
    a1 = _cand(
        "A1",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1000.0),
            ObjectiveId.PREDICTED_TRAVEL_TIME: _obj(ObjectiveId.PREDICTED_TRAVEL_TIME, None, available=False),
        },
    )
    a2 = _cand(
        "A2",
        {
            ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1000.0),
            ObjectiveId.PREDICTED_TRAVEL_TIME: _obj(ObjectiveId.PREDICTED_TRAVEL_TIME, None, available=False),
        },
    )
    frontier = evaluate_pareto_frontier(
        [a1, a2],
        objective_ids=[ObjectiveId.ROUTE_DISTANCE, ObjectiveId.PREDICTED_TRAVEL_TIME],
    )
    assert set(frontier.non_dominated_ids) == {"A1", "A2"}


def test_pareto_rejects_different_modes_horizons_and_directions() -> None:
    # Different evidence modes
    live_c = _cand(
        "live",
        {
            ObjectiveId.PREDICTED_TRAVEL_TIME: ObjectiveValue(
                objective_id=ObjectiveId.PREDICTED_TRAVEL_TIME,
                raw_value=120.0,
                unit="seconds",
                direction=OptimizationDirection.MINIMIZE,
                data_source="tomtom",
                data_mode=DataMode.LIVE,
                quality_status=QualityFlag.VALID,
                observed_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
                available=True,
            )
        },
    )
    fc_c = _cand(
        "forecast",
        {
            ObjectiveId.PREDICTED_TRAVEL_TIME: ObjectiveValue(
                objective_id=ObjectiveId.PREDICTED_TRAVEL_TIME,
                raw_value=140.0,
                unit="seconds",
                direction=OptimizationDirection.MINIMIZE,
                data_source="ml",
                data_mode=DataMode.FORECAST,
                quality_status=QualityFlag.VALID,
                observed_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
                available=True,
            )
        },
    )
    f_mode = evaluate_pareto_frontier([live_c, fc_c], [ObjectiveId.PREDICTED_TRAVEL_TIME])
    assert set(f_mode.incomparable_ids) == {"live", "forecast"}
    assert "Different evidence modes" in f_mode.results["live"].explanation

    # Different forecast horizons
    h15 = _cand("h15", {ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1000.0)}, horizon=15)
    h30 = _cand("h30", {ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 1200.0)}, horizon=30)
    f_hor = evaluate_pareto_frontier([h15, h30], [ObjectiveId.ROUTE_DISTANCE])
    assert set(f_hor.incomparable_ids) == {"h15", "h30"}
    assert "Different forecast horizons" in f_hor.results["h15"].explanation

    # Different objective directions
    d_min = _cand("d_min", {ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 100.0, OptimizationDirection.MINIMIZE)})
    d_max = _cand("d_max", {ObjectiveId.ROUTE_DISTANCE: _obj(ObjectiveId.ROUTE_DISTANCE, 200.0, OptimizationDirection.MAXIMIZE)})
    f_dir = evaluate_pareto_frontier([d_min, d_max], [ObjectiveId.ROUTE_DISTANCE])
    assert set(f_dir.incomparable_ids) == {"d_min", "d_max"}
    assert "Conflicting directions" in f_dir.results["d_min"].explanation

