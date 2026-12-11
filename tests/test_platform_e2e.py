"""End-to-end platform integration tests for Milestone 4.8 (deterministic small fixtures)."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
import networkx as nx
from fastapi.testclient import TestClient

from routeranker.api.main import create_app
from routeranker.api.services.application_service import ApplicationService
from routeranker.config import TurnRestrictionConfig
from routeranker.ingestion.schemas import DataMode, QualityFlag, TrafficObservation
from routeranker.optimization import (
    CandidateRouteInput,
    DirectedEdgeSpec,
    ObjectiveId,
    PredictiveCandidateEvaluator,
)
from routeranker.road_router import RoutingEndpoint
from routeranker.scenarios import NetworkRouteSpec
from routeranker.traffic.matcher import MatchConfidence, RoadSegmentMatch
from routeranker.traffic.service import TrafficService
from routeranker.traffic.storage import InMemoryTrafficStore
from routeranker.turn_restrictions import TurnRestrictionIndex


def _build_deterministic_fixture(tmp_path: Path) -> tuple[ApplicationService, nx.MultiDiGraph]:
    g = nx.MultiDiGraph()
    g.add_node(1, lat=12.9700, lon=77.5900)
    g.add_node(2, lat=12.9710, lon=77.5950)
    g.add_node(3, lat=12.9720, lon=77.6000)
    g.add_node(4, lat=12.9680, lon=77.5950)
    g.add_node(5, lat=12.9730, lon=77.6050)
    g.add_edge(1, 2, key=0, length_m=400.0, osm_way_id=10, bus_accessible=True, highway="primary", oneway=True)
    g.add_edge(2, 3, key=0, length_m=400.0, osm_way_id=20, bus_accessible=True, highway="primary", oneway=True)
    g.add_edge(1, 4, key=0, length_m=500.0, osm_way_id=30, bus_accessible=True, highway="secondary", oneway=True)
    g.add_edge(4, 3, key=0, length_m=500.0, osm_way_id=31, bus_accessible=True, highway="secondary", oneway=True)
    g.add_edge(3, 5, key=0, length_m=600.0, osm_way_id=40, bus_accessible=True, highway="primary", oneway=True)

    turn_idx = TurnRestrictionIndex(restrictions=[], config=TurnRestrictionConfig(enforce_turn_restrictions=True))
    svc = ApplicationService(outputs_dir=tmp_path, load_graph=False)
    svc.is_initialized = True
    svc.dataset_ready = True
    svc.stops_by_id = {
        "S1": {"stop_id": "S1", "stop_name": "Origin", "lat": 12.9700, "lon": 77.5900, "routable": True},
        "S3": {"stop_id": "S3", "stop_name": "Mid", "lat": 12.9720, "lon": 77.6000, "routable": True},
        "S5": {"stop_id": "S5", "stop_name": "Ext", "lat": 12.9730, "lon": 77.6050, "routable": True},
    }
    svc.set_routing_components(
        graph=g,
        turn_index=turn_idx,
        resolver=MagicMock(
            resolve_stop=lambda sid: SimpleNamespace(
                routable=True,
                endpoint=RoutingEndpoint.from_graph_node({"S1": 1, "S3": 3, "S5": 5}[sid], sid),
                rejection_reason=None,
                snap_status="SNAP_OK",
            )
        ),
    )
    svc.network_baseline_routes = {
        "R1": NetworkRouteSpec(
            route_id="R1",
            pattern_id="R1_P1",
            route_short_name="R1",
            ordered_stop_ids=["S1", "S3"],
            ordered_nodes=[1, 2, 3],
            edges=[
                DirectedEdgeSpec(u=1, v=2, key=0, length_m=400.0),
                DirectedEdgeSpec(u=2, v=3, key=0, length_m=400.0),
            ],
            distance_m=800.0,
            scheduled_trips_per_day=10.0,
        )
    }
    return svc, g


def test_end_to_end_platform_flow_persistence_and_restart_recovery(tmp_path: Path) -> None:
    svc, _ = _build_deterministic_fixture(tmp_path)
    app = create_app(service=svc)

    with TestClient(app) as client:
        # 1. Health check & disabled external providers
        h = client.get("/api/v1/health")
        assert h.status_code == 200
        assert h.json()["dataset_ready"] is True
        assert h.json()["road_graph_ready"] is True
        assert client.get("/api/v1/traffic/status").json()["provider_status"] == "DISABLED"
        assert client.get("/api/v1/vehicles/status").json()["provider_status"] == "DISABLED"
        assert client.get("/api/v1/predictions/demand/models/status").json()["forecast_capable"] is False

        # 2. Predictive O-D optimization (static fallback when traffic disabled)
        r_opt = client.post(
            "/api/v1/optimization/predictive",
            json={"origin_stop_id": "S1", "destination_stop_id": "S3", "profile": "BALANCED"},
        )
        assert r_opt.status_code == 200
        assert r_opt.json()["evaluation_mode"] == "STATIC_EVALUATION"
        assert r_opt.json()["production_evidence_backed"] is False
        assert len(r_opt.json()["candidates"]) >= 2

        # 3. Network scenario create -> evaluate -> persist
        r_scn = client.post(
            "/api/v1/scenarios/network",
            json={
                "scenario_name": "E2E Feeder Extension",
                "baseline_version": "v_e2e",
                "operations": [
                    {
                        "operation_id": "OP1",
                        "operation_type": "ADD_ROUTE",
                        "target_route_id": "R2",
                        "replacement_route": {
                            "route_id": "R2",
                            "pattern_id": "R2_P1",
                            "route_short_name": "R2",
                            "ordered_stop_ids": ["S3", "S5"],
                            "ordered_nodes": [3, 5],
                            "edges": [{"u": 3, "v": 5, "key": 0, "length_m": 600.0, "bus_accessible": True}],
                            "distance_m": 600.0,
                            "scheduled_trips_per_day": 12.0,
                        },
                    }
                ],
            },
        )
        assert r_scn.status_code == 201
        sid = r_scn.json()["scenario_id"]

        r_eval = client.post(f"/api/v1/scenarios/network/{sid}/evaluate")
        assert r_eval.status_code == 200
        assert r_eval.json()["status"] == "EVALUATED"
        assert r_eval.json()["scenario_metrics"]["newly_served_stops"] == ["S5"]

    # 4. Simulate backend restart with fresh ApplicationService pointing to same outputs_dir
    svc_restarted, _ = _build_deterministic_fixture(tmp_path)
    svc_restarted.ensure_network_scenario_store()
    app2 = create_app(service=svc_restarted)
    with TestClient(app2) as client2:
        r_list = client2.get("/api/v1/scenarios/network")
        assert r_list.status_code == 200
        assert any(s["scenario_id"] == sid for s in r_list.json())

        r_get_eval = client2.get(f"/api/v1/scenarios/network/{sid}/evaluation")
        assert r_get_eval.status_code == 200
        assert r_get_eval.json()["scenario_id"] == sid

        r_cmp = client2.post("/api/v1/scenarios/network/compare", json={"scenario_ids": [sid]})
        assert r_cmp.status_code == 200
        assert r_cmp.json()["comparable"] is True


def test_negative_unavailable_and_stale_evidence_paths(tmp_path: Path) -> None:
    svc, _ = _build_deterministic_fixture(tmp_path)
    now = datetime(2026, 6, 1, 9, 0, tzinfo=timezone.utc)
    store = InMemoryTrafficStore()
    traffic_svc = TrafficService(store=store, freshness_ttl_sec=300)
    # Save stale observation (2 hours old)
    stale_obs = TrafficObservation(
        latitude=12.9705,
        longitude=77.5925,
        observed_at_utc=now - timedelta(hours=2),
        current_speed_kmh=25.0,
        source_provider="tomtom",
        data_mode=DataMode.LIVE,
        quality_flag=QualityFlag.VALID,
    )
    store.save(
        stale_obs,
        RoadSegmentMatch(
            matched=True,
            segment_id="1:2:0",
            u_node_id=1,
            v_node_id=2,
            edge_key=0,
            osm_way_id=10,
            match_confidence=MatchConfidence.EXACT_WAY_AND_DIRECTION,
            distance_to_edge_m=1.0,
            bearing_diff_deg=0.0,
            candidate_count=1,
        ),
    )

    evaluator = PredictiveCandidateEvaluator(
        traffic_service=traffic_svc,
        demand_service=svc.demand_service,
        vehicle_service=svc.vehicle_service,
    )
    cand = CandidateRouteInput(
        candidate_id="c1",
        ordered_nodes=[1, 2],
        edges=[DirectedEdgeSpec(u=1, v=2, key=0, length_m=400.0)],
        distance_m=400.0,
        route_id="R1",
    )
    ev = evaluator.evaluate_candidate(cand, horizon_minutes=15, now_utc=now)
    assert ev.objectives[ObjectiveId.PREDICTED_TRAVEL_TIME].available is False
    assert ev.objectives[ObjectiveId.PASSENGER_DEMAND_SUITABILITY].available is False
    assert ev.objectives[ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY].available is False
    assert ev.objectives[ObjectiveId.ROUTE_DISTANCE].available is True
