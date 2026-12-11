"""API tests for POST /api/v1/optimization/predictive (Milestone 4.6)."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock
from fastapi.testclient import TestClient

from routeranker.api.main import create_app
from routeranker.api.services.application_service import ApplicationService
from routeranker.ingestion.schemas import DataMode, PredictionStatus
from routeranker.models.traffic import ModelValidationStatus
from routeranker.optimization import (
    DirectedEdgeSpec,
    PredictiveCandidateEvaluator,
    PredictiveOptimizationService,
)


def _build_mock_service() -> ApplicationService:
    svc = ApplicationService()
    svc.is_initialized = True
    svc.dataset_ready = True
    svc.stops_by_id = {
        "S1": SimpleNamespace(stop_id="S1", stop_name="Origin Stop", lat=12.9716, lon=77.5946),
        "S2": SimpleNamespace(stop_id="S2", stop_name="Dest Stop", lat=12.9816, lon=77.6046),
    }
    svc.run_optimization_sync = MagicMock(
        return_value={
            "baseline_distance_m": 1000.0,
            "alternatives": [
                {
                    "candidate_id": "alt_1",
                    "rank": 1,
                    "distance_m": 1050.0,
                    "detour_ratio": 1.05,
                    "symmetric_overlap_with_baseline": 0.9,
                    "restriction_compliant": True,
                    "node_count": 3,
                    "osm_way_ids": [101, 102],
                },
                {
                    "candidate_id": "alt_2",
                    "rank": 2,
                    "distance_m": 1300.0,
                    "detour_ratio": 1.30,
                    "symmetric_overlap_with_baseline": 0.4,
                    "restriction_compliant": True,
                    "node_count": 4,
                    "osm_way_ids": [201, 202],
                },
            ],
            "geojson": {
                "type": "FeatureCollection",
                "features": [],
            },
        }
    )
    return svc


def test_predictive_optimization_api_static_fallback_sync() -> None:
    svc = _build_mock_service()
    app = create_app(service=svc)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/optimization/predictive",
            json={
                "origin_stop_id": "S1",
                "destination_stop_id": "S2",
                "candidate_count": 2,
                "forecast_horizon_minutes": 15,
                "profile": "BALANCED",
                "max_detour_ratio": 1.5,
                "async_mode": False,
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["profile"] == "BALANCED"
    assert body["forecast_horizon_minutes"] == 15
    assert body["evaluation_mode"] == "STATIC_EVALUATION"
    assert body["production_evidence_backed"] is False
    assert body["baseline_distance_m"] == 1000.0
    assert len(body["candidates"]) == 2
    assert body["candidates"][0]["candidate_id"] == "alt_1"
    assert body["candidates"][0]["pareto_status"] in ("NON_DOMINATED", "DOMINATED", "INCOMPARABLE")


def test_predictive_optimization_api_validation_errors() -> None:
    svc = _build_mock_service()
    app = create_app(service=svc)
    with TestClient(app) as client:
        # Unknown stop -> 404
        r404 = client.post(
            "/api/v1/optimization/predictive",
            json={"origin_stop_id": "UNKNOWN", "destination_stop_id": "S2"},
        )
        assert r404.status_code == 404

        # Invalid custom objective key -> 422
        r422_key = client.post(
            "/api/v1/optimization/predictive",
            json={
                "origin_stop_id": "S1",
                "destination_stop_id": "S2",
                "custom_weights": {"not_an_objective": 1.0},
            },
        )
        assert r422_key.status_code == 422

        # Negative weight -> 422
        r422_neg = client.post(
            "/api/v1/optimization/predictive",
            json={
                "origin_stop_id": "S1",
                "destination_stop_id": "S2",
                "custom_weights": {"route_distance": -0.5},
            },
        )
        assert r422_neg.status_code == 422

        # Invalid horizon -> 422
        r422_horizon = client.post(
            "/api/v1/optimization/predictive",
            json={
                "origin_stop_id": "S1",
                "destination_stop_id": "S2",
                "forecast_horizon_minutes": 45,
            },
        )
        assert r422_horizon.status_code == 422


def test_predictive_optimization_api_async_job_flow() -> None:
    svc = _build_mock_service()
    app = create_app(service=svc)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/optimization/predictive",
            json={
                "origin_stop_id": "S1",
                "destination_stop_id": "S2",
                "async_mode": True,
            },
        )
        assert resp.status_code == 202
        job = resp.json()
        assert "job_id" in job
        job_resp = client.get(f"/api/v1/optimization/jobs/{job['job_id']}")
        assert job_resp.status_code == 200
        assert job_resp.json()["status"] in ("PENDING", "RUNNING", "COMPLETED")


def test_predictive_optimization_api_with_evidence_backed_forecast() -> None:
    svc = _build_mock_service()
    forecast_service = MagicMock()
    forecast_service.artifact = SimpleNamespace(
        validation_status=ModelValidationStatus.VALIDATED,
        supported_horizons=[15, 30, 60],
    )
    forecast_service.predict_travel_time.return_value = SimpleNamespace(
        prediction_status=PredictionStatus.OK,
        predicted_travel_time_sec=95.0,
        data_source="ml_forecast",
        data_mode=DataMode.FORECAST,
        prediction_timestamp_utc=datetime(2026, 6, 1, tzinfo=timezone.utc),
    )
    svc.predictive_optimizer = PredictiveOptimizationService(
        evaluator=PredictiveCandidateEvaluator(forecast_service=forecast_service)
    )
    orig_optimize = svc.predictive_optimizer.optimize_candidates

    def _with_edges(request, baseline_candidate, candidates, now_utc=None):
        enriched = [
            type(c)(
                candidate_id=c.candidate_id,
                ordered_nodes=c.ordered_nodes,
                edges=[DirectedEdgeSpec(u=1, v=2, key=0, length_m=c.distance_m)],
                distance_m=c.distance_m,
                detour_ratio=c.detour_ratio,
                baseline_overlap=c.baseline_overlap,
                restriction_compliant=c.restriction_compliant,
            )
            for c in candidates
        ]
        return orig_optimize(request=request, baseline_candidate=baseline_candidate, candidates=enriched, now_utc=now_utc)

    svc.predictive_optimizer.optimize_candidates = _with_edges

    app = create_app(service=svc)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/optimization/predictive",
            json={
                "origin_stop_id": "S1",
                "destination_stop_id": "S2",
                "profile": "FASTEST",
                "forecast_horizon_minutes": 15,
            },
        )
    assert resp.status_code == 200
    body = resp.json()
    assert body["evaluation_mode"] == "PREDICTIVE_EVIDENCE_BACKED"
    assert body["production_evidence_backed"] is True
    assert body["candidates"][0]["predicted_travel_time_sec"] == 95.0


def test_real_od_pipeline_propagates_directed_edges_end_to_end() -> None:
    """End-to-end O-D test with a real MultiDiGraph, real ControlledNetworkOptimizer, and TrafficService."""
    import networkx as nx
    from routeranker.ingestion.schemas import QualityFlag, TrafficObservation
    from routeranker.road_router import RoutingEndpoint
    from routeranker.traffic.matcher import MatchConfidence, RoadSegmentMatch
    from routeranker.traffic.service import TrafficService
    from routeranker.traffic.storage import InMemoryTrafficStore

    g = nx.MultiDiGraph()
    g.add_node(1, lat=12.9700, lon=77.5900)
    g.add_node(2, lat=12.9710, lon=77.5950)
    g.add_node(3, lat=12.9720, lon=77.6000)
    g.add_node(4, lat=12.9680, lon=77.5950)
    g.add_edge(1, 2, key=0, length_m=400.0, osm_way_id=10, bus_accessible=True, highway="primary", oneway=True)
    g.add_edge(2, 3, key=0, length_m=400.0, osm_way_id=20, bus_accessible=True, highway="primary", oneway=True)
    g.add_edge(1, 4, key=0, length_m=500.0, osm_way_id=30, bus_accessible=True, highway="secondary", oneway=True)
    g.add_edge(4, 3, key=0, length_m=500.0, osm_way_id=31, bus_accessible=True, highway="secondary", oneway=True)

    svc = ApplicationService()
    svc.is_initialized = True
    svc.dataset_ready = True
    svc.graph = g
    svc.stops_by_id = {
        "S1": SimpleNamespace(stop_id="S1", stop_name="Origin", lat=12.9700, lon=77.5900),
        "S3": SimpleNamespace(stop_id="S3", stop_name="Dest", lat=12.9720, lon=77.6000),
    }
    svc.resolver = MagicMock()
    svc.resolver.resolve_stop.side_effect = lambda sid: SimpleNamespace(
        routable=True,
        endpoint=RoutingEndpoint.from_graph_node(1 if sid == "S1" else 3, sid),
        rejection_reason=None,
        snap_status="SNAP_OK",
    )
    svc.ensure_routing_engine_loaded = MagicMock()

    app = create_app(service=svc)
    with TestClient(app) as client:
        # 1. Static evaluation with no traffic provider
        r_static = client.post(
            "/api/v1/optimization/predictive",
            json={"origin_stop_id": "S1", "destination_stop_id": "S3", "profile": "BALANCED"},
        )
        assert r_static.status_code == 200
        b_static = r_static.json()
        assert b_static["evaluation_mode"] == "STATIC_EVALUATION"
        assert b_static["production_evidence_backed"] is False
        assert len(b_static["candidates"]) >= 2

        # 2. Wire real TrafficService observations on exact (u, v, key) edges of both corridors
        store = InMemoryTrafficStore()
        traffic_svc = TrafficService(store=store, freshness_ttl_sec=1800)
        now_utc = datetime.now(timezone.utc)
        for u, v, k, spd in [(1, 2, 0, 18.0), (2, 3, 0, 18.0), (1, 4, 0, 36.0), (4, 3, 0, 36.0)]:
            obs = TrafficObservation(
                latitude=12.97 + u * 0.001,
                longitude=77.59 + v * 0.001,
                observed_at_utc=now_utc,
                current_speed_kmh=spd,
                free_flow_speed_kmh=40.0,
                congestion_ratio=0.5 if spd < 25.0 else 0.1,
                source_provider="tomtom",
                data_mode=DataMode.LIVE,
                quality_flag=QualityFlag.VALID,
            )
            store.save(
                obs,
                RoadSegmentMatch(
                    matched=True,
                    segment_id=f"{u}:{v}:{k}",
                    u_node_id=u,
                    v_node_id=v,
                    edge_key=k,
                    osm_way_id=10,
                    match_confidence=MatchConfidence.EXACT_WAY_AND_DIRECTION,
                    distance_to_edge_m=1.0,
                    bearing_diff_deg=0.0,
                    candidate_count=1,
                ),
            )
        svc.predictive_optimizer = PredictiveOptimizationService(
            evaluator=PredictiveCandidateEvaluator(traffic_service=traffic_svc)
        )
        r_pred = client.post(
            "/api/v1/optimization/predictive",
            json={"origin_stop_id": "S1", "destination_stop_id": "S3", "profile": "FASTEST"},
        )
        assert r_pred.status_code == 200
        b_pred = r_pred.json()
        assert b_pred["evaluation_mode"] == "PREDICTIVE_EVIDENCE_BACKED"
        assert b_pred["production_evidence_backed"] is True
        # Longer path (1000m @ 36km/h = 100s) beats congested shorter path (800m @ 18km/h = 160s) under FASTEST!
        assert b_pred["candidates"][0]["distance_m"] == 1000.0
        assert b_pred["candidates"][0]["predicted_travel_time_sec"] == 100.0
