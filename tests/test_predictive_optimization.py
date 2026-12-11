"""Tests for predictive multi-objective evaluation, constraints, and evidence provenance (Milestone 4.6)."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
import networkx as nx
import pytest

from routeranker.ingestion.schemas import (
    DataMode,
    PredictionStatus,
    QualityFlag,
    TrafficObservation,
    VehiclePosition,
)
from routeranker.models.demand import DemandTarget
from routeranker.models.traffic import ModelValidationStatus
from routeranker.optimization import (
    CandidateRouteInput,
    DirectedEdgeSpec,
    ObjectiveId,
    OptimizationProfile,
    PredictiveCandidateEvaluator,
    PredictiveOptimizationRequest,
    PredictiveOptimizationService,
    assess_operational_risk,
)
from routeranker.traffic.storage import InMemoryTrafficStore
from routeranker.traffic.matcher import MatchConfidence, RoadSegmentMatch
from routeranker.traffic.service import TrafficService


NOW = datetime(2026, 6, 1, 8, 30, tzinfo=timezone.utc)


def _cand(
    cid: str,
    distance_m: float = 1000.0,
    detour_ratio: float = 1.0,
    restriction_compliant: bool = True,
    edges: list[DirectedEdgeSpec] | None = None,
    route_id: str | None = "R-1",
) -> CandidateRouteInput:
    if edges is None:
        edges = [
            DirectedEdgeSpec(u=1, v=2, key=0, length_m=distance_m * 0.5, bus_accessible=True),
            DirectedEdgeSpec(u=2, v=3, key=0, length_m=distance_m * 0.5, bus_accessible=True),
        ]
    return CandidateRouteInput(
        candidate_id=cid,
        ordered_nodes=[1, 2, 3],
        edges=edges,
        distance_m=distance_m,
        detour_ratio=detour_ratio,
        restriction_compliant=restriction_compliant,
        route_id=route_id,
    )


def test_static_fallback_when_no_traffic_or_prediction_evidence() -> None:
    svc = PredictiveOptimizationService()
    req = PredictiveOptimizationRequest(
        origin_stop_id="S1",
        destination_stop_id="S2",
        profile=OptimizationProfile.BALANCED,
        forecast_horizon_minutes=15,
    )
    baseline = _cand("baseline", distance_m=1000.0)
    c1 = _cand("alt_1", distance_m=1100.0, detour_ratio=1.10)
    c2 = _cand("alt_2", distance_m=1350.0, detour_ratio=1.35)

    res = svc.optimize_candidates(req, baseline_candidate=baseline, candidates=[c1, c2], now_utc=NOW)
    assert res.evaluation_mode == "STATIC_EVALUATION"
    assert res.production_evidence_backed is False
    assert res.baseline is not None
    assert res.baseline.candidate.candidate_id == "baseline"
    assert res.ranking.ranked_candidates[0].candidate_id == "alt_1"
    assert ObjectiveId.PREDICTED_TRAVEL_TIME in res.ranking.excluded_objectives
    assert res.ranking.ranked_candidates[0].objectives[ObjectiveId.PREDICTED_TRAVEL_TIME].raw_value is None


def test_traffic_forecast_and_travel_time_evidence_backed() -> None:
    forecast_service = MagicMock()
    forecast_service.artifact = SimpleNamespace(
        validation_status=ModelValidationStatus.VALIDATED,
        supported_horizons=[15, 30, 60],
    )

    def _predict_tt(segment_id: str, segment_length_m: float, horizon_minutes: int, now_utc: datetime) -> SimpleNamespace:
        speed_mps = 10.0 if segment_id.startswith("1:2") else 5.0
        return SimpleNamespace(
            prediction_status=PredictionStatus.OK,
            predicted_travel_time_sec=segment_length_m / speed_mps,
            data_source="ml_forecast",
            data_mode=DataMode.FORECAST,
            prediction_timestamp_utc=now_utc,
        )

    forecast_service.predict_travel_time.side_effect = _predict_tt
    evaluator = PredictiveCandidateEvaluator(forecast_service=forecast_service)
    svc = PredictiveOptimizationService(evaluator=evaluator)

    c_fast = _cand(
        "fast",
        distance_m=1200.0,
        detour_ratio=1.2,
        edges=[DirectedEdgeSpec(u=1, v=2, key=0, length_m=1200.0)],
    )
    c_congested = _cand(
        "congested",
        distance_m=1000.0,
        detour_ratio=1.0,
        edges=[DirectedEdgeSpec(u=9, v=10, key=0, length_m=1000.0)],
    )
    req = PredictiveOptimizationRequest(
        origin_stop_id="S1",
        destination_stop_id="S2",
        profile=OptimizationProfile.FASTEST,
        forecast_horizon_minutes=30,
    )
    res = svc.optimize_candidates(req, baseline_candidate=c_congested, candidates=[c_fast, c_congested], now_utc=NOW)
    assert res.evaluation_mode == "PREDICTIVE_EVIDENCE_BACKED"
    assert res.production_evidence_backed is True
    assert res.ranking.ranked_candidates[0].candidate_id == "fast"
    fast_obj = res.ranking.ranked_candidates[0].objectives[ObjectiveId.PREDICTED_TRAVEL_TIME]
    assert fast_obj.available is True
    assert fast_obj.raw_value == pytest.approx(120.0)


def test_stale_traffic_excluded_and_simulated_rejected_by_default() -> None:
    store = InMemoryTrafficStore()
    traffic_service = TrafficService(store=store, freshness_ttl_sec=1800)

    stale_obs = TrafficObservation(
        latitude=12.9716,
        longitude=77.5946,
        observed_at_utc=NOW - timedelta(hours=3),
        current_speed_kmh=21.6,
        free_flow_speed_kmh=40.0,
        source_provider="tomtom",
        data_mode=DataMode.LIVE,
        quality_flag=QualityFlag.VALID,
    )
    match = RoadSegmentMatch(
        matched=True,
        segment_id="1:2:0",
        u_node_id=1,
        v_node_id=2,
        edge_key=0,
        osm_way_id=101,
        match_confidence=MatchConfidence.EXACT_WAY_AND_DIRECTION,
        distance_to_edge_m=1.0,
        bearing_diff_deg=0.0,
        candidate_count=1,
    )
    store.save(stale_obs, match)
    evaluator = PredictiveCandidateEvaluator(traffic_service=traffic_service)
    ev_stale = evaluator.evaluate_candidate(
        _cand("c", edges=[DirectedEdgeSpec(u=1, v=2, key=0, length_m=500.0)]),
        horizon_minutes=15,
        now_utc=NOW,
    )
    assert ev_stale.objectives[ObjectiveId.PREDICTED_TRAVEL_TIME].available is False

    # Simulated evidence rejected unless allow_simulated_evidence=True
    store2 = InMemoryTrafficStore()
    sim_traffic_service = TrafficService(store=store2, freshness_ttl_sec=1800)
    sim_obs = TrafficObservation(
        latitude=12.9716,
        longitude=77.5946,
        observed_at_utc=NOW,
        current_speed_kmh=32.4,  # 9.0 m/s
        free_flow_speed_kmh=45.0,
        source_provider="sim",
        data_mode=DataMode.SIMULATED_NOT_LIVE,
        quality_flag=QualityFlag.VALID,
    )
    store2.save(sim_obs, match)
    evaluator_sim_blocked = PredictiveCandidateEvaluator(traffic_service=sim_traffic_service)
    ev_sim_blocked = evaluator_sim_blocked.evaluate_candidate(
        _cand("c", edges=[DirectedEdgeSpec(u=1, v=2, key=0, length_m=900.0)]),
        horizon_minutes=15,
        now_utc=NOW,
    )
    assert ev_sim_blocked.objectives[ObjectiveId.PREDICTED_TRAVEL_TIME].available is False

    evaluator_sim_ok = PredictiveCandidateEvaluator(
        traffic_service=sim_traffic_service,
        allow_simulated_evidence=True,
    )
    ev_sim_ok = evaluator_sim_ok.evaluate_candidate(
        _cand("c", edges=[DirectedEdgeSpec(u=1, v=2, key=0, length_m=900.0)]),
        horizon_minutes=15,
        now_utc=NOW,
    )
    assert ev_sim_ok.objectives[ObjectiveId.PREDICTED_TRAVEL_TIME].available is True
    assert ev_sim_ok.objectives[ObjectiveId.PREDICTED_TRAVEL_TIME].raw_value == pytest.approx(100.0)


def test_demand_compatibility_and_vehicle_telemetry_integration() -> None:
    demand_svc = MagicMock()
    demand_svc.get_model_status.return_value = {
        "forecast_capable": True,
        "validation_status": ModelValidationStatus.VALIDATED.value,
    }
    demand_svc.historical_records = [SimpleNamespace(data_mode=DataMode.HISTORICAL)]

    def _demand_forecast(route_id: str, target: DemandTarget, horizon_minutes: int) -> SimpleNamespace:
        if route_id == "R-1":
            return SimpleNamespace(
                data_mode=DataMode.FORECAST,
                predicted_value=125.0,
                data_source="afcs_model",
                quality_flag=QualityFlag.VALID,
                prediction_timestamp_utc=NOW,
                confidence_note="validated",
            )
        return SimpleNamespace(
            data_mode=DataMode.UNAVAILABLE,
            predicted_value=None,
            data_source="afcs_model",
            quality_flag=QualityFlag.UNAVAILABLE,
            prediction_timestamp_utc=NOW,
            confidence_note="No demand records for route",
        )

    demand_svc.forecast.side_effect = _demand_forecast

    vehicle_svc = MagicMock()
    vehicle_svc.freshness_ttl_sec = 300
    vehicle_svc.adapter = SimpleNamespace(provider_name="bmtc_avl")
    matched_record = SimpleNamespace(
        position=VehiclePosition(
            vehicle_id="BUS-1",
            route_id="R-1",
            observed_at_utc=NOW,
            latitude=12.97,
            longitude=77.59,
            speed_mps=8.0,
            source_provider="bmtc_avl",
            data_mode=DataMode.LIVE,
            quality_flag=QualityFlag.VALID,
        ),
        road_match=SimpleNamespace(segment_id="1:2:0"),
    )
    vehicle_svc.store.list_latest.side_effect = lambda route_id: [matched_record] if route_id == "R-1" else []

    evaluator = PredictiveCandidateEvaluator(demand_service=demand_svc, vehicle_service=vehicle_svc)
    ev = evaluator.evaluate_candidate(_cand("c1", route_id="R-1"), horizon_minutes=15, now_utc=NOW)
    assert ev.objectives[ObjectiveId.PASSENGER_DEMAND_SUITABILITY].available is True
    assert ev.objectives[ObjectiveId.PASSENGER_DEMAND_SUITABILITY].raw_value == pytest.approx(125.0)
    assert ev.objectives[ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY].available is True
    assert ev.objectives[ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY].raw_value == pytest.approx(1.0)

    ev_other = evaluator.evaluate_candidate(_cand("c2", route_id="R-UNSEEN"), horizon_minutes=15, now_utc=NOW)
    assert ev_other.objectives[ObjectiveId.PASSENGER_DEMAND_SUITABILITY].available is False
    assert ev_other.objectives[ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY].available is False


def test_operational_risk_and_hard_constraint_enforcement() -> None:
    low_risk = assess_operational_risk(
        non_bus_accessible_ratio=0.0,
        detour_ratio=1.0,
        is_complete_topology=True,
        terminal_verified=True,
        missing_traffic_coverage_ratio=0.0,
    )
    high_risk = assess_operational_risk(
        non_bus_accessible_ratio=0.5,
        detour_ratio=1.45,
        is_complete_topology=False,
        terminal_verified=False,
        missing_traffic_coverage_ratio=1.0,
    )
    assert 0.0 <= low_risk.total_risk_score < high_risk.total_risk_score <= 1.0

    svc = PredictiveOptimizationService()
    req = PredictiveOptimizationRequest(
        origin_stop_id="S1",
        destination_stop_id="S2",
        max_detour_ratio=1.25,
    )
    bad_turn = _cand("bad_turn", restriction_compliant=False)
    bad_detour = _cand("bad_detour", detour_ratio=1.40)
    good = _cand("good", detour_ratio=1.10)

    res = svc.optimize_candidates(req, baseline_candidate=good, candidates=[bad_turn, bad_detour, good], now_utc=NOW)
    assert [c.candidate_id for c in res.ranking.ranked_candidates] == ["good"]
    assert len(res.rejected_candidates) == 2


def test_graph_immutability_and_deterministic_repeatability() -> None:
    graph = nx.MultiDiGraph()
    graph.add_edge(1, 2, key=0, length=500.0)
    graph.add_edge(2, 3, key=0, length=500.0)
    snapshot = (graph.number_of_nodes(), graph.number_of_edges(), dict(graph.edges[1, 2, 0]))

    svc = PredictiveOptimizationService()
    req = PredictiveOptimizationRequest(origin_stop_id="S1", destination_stop_id="S2")
    cands = [_cand("a", distance_m=1000.0), _cand("b", distance_m=1200.0, detour_ratio=1.2)]

    r1 = svc.optimize_candidates(req, baseline_candidate=cands[0], candidates=cands, now_utc=NOW)
    r2 = svc.optimize_candidates(req, baseline_candidate=cands[0], candidates=cands, now_utc=NOW)

    assert (graph.number_of_nodes(), graph.number_of_edges(), dict(graph.edges[1, 2, 0])) == snapshot
    assert [c.candidate_id for c in r1.ranking.ranked_candidates] == [c.candidate_id for c in r2.ranking.ranked_candidates]
    assert [c.weighted_score for c in r1.ranking.ranked_candidates] == [c.weighted_score for c in r2.ranking.ranked_candidates]
    assert r1.pareto.non_dominated_ids == r2.pareto.non_dominated_ids


def test_partial_traffic_coverage_marked_incomplete_and_unavailable() -> None:
    store = InMemoryTrafficStore()
    traffic_service = TrafficService(store=store, freshness_ttl_sec=1800)
    obs = TrafficObservation(
        latitude=12.9716,
        longitude=77.5946,
        observed_at_utc=NOW,
        current_speed_kmh=36.0,  # 10 m/s
        free_flow_speed_kmh=45.0,
        congestion_ratio=0.2,
        source_provider="tomtom",
        data_mode=DataMode.LIVE,
        quality_flag=QualityFlag.VALID,
    )
    match = RoadSegmentMatch(
        matched=True,
        segment_id="1:2:0",
        u_node_id=1,
        v_node_id=2,
        edge_key=0,
        osm_way_id=101,
        match_confidence=MatchConfidence.EXACT_WAY_AND_DIRECTION,
        distance_to_edge_m=1.0,
        bearing_diff_deg=0.0,
        candidate_count=1,
    )
    store.save(obs, match)

    evaluator = PredictiveCandidateEvaluator(traffic_service=traffic_service)
    cand = _cand(
        "partial",
        edges=[
            DirectedEdgeSpec(u=1, v=2, key=0, length_m=500.0),
            DirectedEdgeSpec(u=2, v=3, key=0, length_m=500.0),  # missing observation
        ],
    )
    ev = evaluator.evaluate_candidate(cand, horizon_minutes=15, now_utc=NOW)
    tt = ev.objectives[ObjectiveId.PREDICTED_TRAVEL_TIME]
    assert tt.available is False
    assert tt.raw_value is None
    assert tt.quality_status == QualityFlag.INCOMPLETE
    assert ev.segments_with_predictions == 1
    assert ev.segments_missing_predictions == 1
    assert ev.missing_segment_ids == ["2:3:0"]


def test_operational_risk_weight_and_boundary_validation() -> None:
    from routeranker.optimization.risk import OperationalRiskWeights

    with pytest.raises(ValueError, match="sum to 1.0"):
        OperationalRiskWeights(road_access_uncertainty=0.5, detour_excess=0.5, topology_or_terminal_gap=0.5, traffic_evidence_gap=0.0)
    with pytest.raises(ValueError, match="finite and non-negative"):
        OperationalRiskWeights(road_access_uncertainty=-0.1, detour_excess=0.6, topology_or_terminal_gap=0.25, traffic_evidence_gap=0.25)
    with pytest.raises(ValueError, match="finite"):
        assess_operational_risk(detour_ratio=float("nan"))

    extreme = assess_operational_risk(
        non_bus_accessible_ratio=2.0,
        detour_ratio=5.0,
        is_complete_topology=False,
        terminal_verified=False,
        missing_traffic_coverage_ratio=2.0,
        shape_deviation_m=1000.0,
    )
    assert extreme.total_risk_score == 1.0


def test_directed_edge_propagation_direction_and_parallel_keys() -> None:
    from routeranker.network_optimizer import ControlledNetworkOptimizer
    from routeranker.road_router import RoutingEndpoint

    g = nx.MultiDiGraph()
    g.add_node(1, lat=12.9700, lon=77.5900)
    g.add_node(2, lat=12.9710, lon=77.5950)
    g.add_node(3, lat=12.9720, lon=77.6000)
    # Parallel edges 1->2 with key=0 (faster/shorter) and key=1 (longer), plus reverse 2->1
    g.add_edge(1, 2, key=0, length_m=400.0, osm_way_id=10, bus_accessible=True, highway="primary", oneway=True)
    g.add_edge(1, 2, key=1, length_m=600.0, osm_way_id=11, bus_accessible=True, highway="secondary", oneway=True)
    g.add_edge(2, 1, key=0, length_m=100.0, osm_way_id=12, bus_accessible=True, highway="primary", oneway=True)
    g.add_edge(2, 3, key=0, length_m=400.0, osm_way_id=20, bus_accessible=True, highway="primary", oneway=True)
    # Alternative path via node 4
    g.add_node(4, lat=12.9680, lon=77.5950)
    g.add_edge(1, 4, key=0, length_m=500.0, osm_way_id=30, bus_accessible=True, highway="secondary", oneway=True)
    g.add_edge(4, 3, key=0, length_m=500.0, osm_way_id=31, bus_accessible=True, highway="secondary", oneway=True)

    opt = ControlledNetworkOptimizer(graph=g)
    res = opt.optimize_od_pair(
        pattern_id="P1",
        route_id="R1",
        route_short_name="R1",
        origin=RoutingEndpoint.from_graph_node(1, "S1"),
        destination=RoutingEndpoint.from_graph_node(3, "S3"),
    )
    assert res.baseline_ordered_edges
    assert [(e.source_node, e.target_node, e.edge_key) for e in res.baseline_ordered_edges] == [(1, 2, 0), (2, 3, 0)]
    assert len(res.alternatives) >= 2
    alt_edge_tuples = [
        [(e.source_node, e.target_node, e.edge_key) for e in a.ordered_edges]
        for a in res.alternatives
    ]
    assert all(len(edges) > 0 for edges in alt_edge_tuples)
    # Reverse edge (2, 1, 0) must never appear
    assert all((2, 1, 0) not in edges for edges in alt_edge_tuples)
    # Alternative via node 4 is distinct from baseline
    assert [(1, 4, 0), (4, 3, 0)] in alt_edge_tuples
