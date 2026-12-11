"""FastAPI backend integration tests for RouteRanker (Phase 7)."""

import json
from pathlib import Path
from fastapi.testclient import TestClient
import networkx as nx
import pytest

from routeranker.api.main import create_app
from routeranker.api.services.application_service import ApplicationService
from routeranker.config import TurnRestrictionConfig
from routeranker.gtfs_road_integrator import StopEndpointResolver
from routeranker.network_evaluator import NetworkEvaluator
from routeranker.turn_restrictions import TurnRestrictionIndex


def _edge(g: nx.MultiDiGraph, u: int, v: int, wid: int, length_m: float = 100.0) -> int:
    if u not in g:
        g.add_node(u, lat=12.970 + u * 0.001, lon=77.570 + u * 0.001)
    if v not in g:
        g.add_node(v, lat=12.970 + v * 0.001, lon=77.570 + v * 0.001)
    return g.add_edge(u, v, length_m=length_m, highway="primary", osm_way_id=wid, oneway=True, bus_accessible=True)


def _build_api_fixture(tmp_path: Path) -> TestClient:
    out_dir = tmp_path / "outputs"
    reval_dir = out_dir / "restriction_aware_revalidation"
    eval_dir = out_dir / "network_evaluation"
    reval_dir.mkdir(parents=True)
    eval_dir.mkdir(parents=True)

    # Synthetic graph with 2 corridors between S1 (node 1) and S4 (node 4)
    g = nx.MultiDiGraph()
    _edge(g, 1, 2, 10, 100.0)
    _edge(g, 2, 3, 20, 100.0)
    _edge(g, 3, 4, 30, 100.0)
    _edge(g, 1, 5, 40, 140.0)
    _edge(g, 5, 6, 41, 140.0)
    _edge(g, 6, 4, 42, 140.0)

    snaps = {
        "S1": {"stop_id": "S1", "stop_name": "Stop 1", "stop_lat": "12.971", "stop_lon": "77.571", "matching_status": "HIGH_CONFIDENCE", "edge_u": "1", "edge_v": "2", "edge_t_param": "0.0", "directional_compatibility": "COMPATIBLE", "snap_distance_m": "2.0", "confidence_reason": "OK"},
        "S4": {"stop_id": "S4", "stop_name": "Stop 4", "stop_lat": "12.974", "stop_lon": "77.574", "matching_status": "HIGH_CONFIDENCE", "edge_u": "3", "edge_v": "4", "edge_t_param": "1.0", "directional_compatibility": "COMPATIBLE", "snap_distance_m": "2.0", "confidence_reason": "OK"},
        "S_BAD": {"stop_id": "S_BAD", "stop_name": "Bad Stop", "stop_lat": "12.975", "stop_lon": "77.575", "matching_status": "UNMATCHED", "edge_u": "", "edge_v": "", "edge_t_param": "0.0", "directional_compatibility": "UNMATCHED", "snap_distance_m": "150.0", "confidence_reason": "No road"},
    }
    with open(out_dir / "stop_snap_results.csv", "w", encoding="utf-8") as f:
        f.write("stop_id,stop_name,stop_lat,stop_lon,matching_status,edge_u,edge_v,edge_t_param,directional_compatibility,snap_distance_m,confidence_reason\n")
        for r in snaps.values():
            f.write(",".join(r[k] for k in ["stop_id", "stop_name", "stop_lat", "stop_lon", "matching_status", "edge_u", "edge_v", "edge_t_param", "directional_compatibility", "snap_distance_m", "confidence_reason"]) + "\n")

    with open(out_dir / "terminal_access_results.csv", "w", encoding="utf-8") as f:
        f.write("stop_id,access_classification,routable\n")

    reval_recs = [
        {
            "pattern_id": "PAT_1",
            "route_id": "R1",
            "route_short_name": "100",
            "direction_id": "0",
            "trip_count": 10,
            "stop_count": 2,
            "ordered_stop_ids": ["S1", "S4"],
            "integration_status": "COMPLETE_ROUTE",
            "is_complete_route": True,
            "reconstructed_distance_m": 300.0,
            "total_road_edges": 3,
            "ordered_edge_sequence": [[1, 2, 0, 10, 100.0], [2, 3, 0, 20, 100.0], [3, 4, 0, 30, 100.0]],
            "topology_status": "COMPLETE_TOPOLOGY",
            "endpoint_status": "ALL_ENDPOINTS_ROUTABLE",
            "geometry_status": "CONTINUOUS_GEOMETRY",
            "shape_alignment_status": "ALIGNED",
            "restriction_status": "VIA_NODE_ENFORCED_NO_UNSUPPORTED_HIT",
            "restriction_compliance_status": "RESTRICTION_COMPLIANT",
            "operational_status": "NOT_OPERATIONALLY_VALIDATED",
            "warnings": [],
            "failure_reasons": [],
            "shape_comparison": {"status": "COMPARED", "length_ratio": 1.0},
        },
        {
            "pattern_id": "PAT_2",
            "route_id": "R2",
            "route_short_name": "200",
            "direction_id": "0",
            "trip_count": 5,
            "stop_count": 2,
            "ordered_stop_ids": ["S1", "S_BAD"],
            "integration_status": "INCOMPLETE_ROUTE",
            "is_complete_route": False,
            "reconstructed_distance_m": 0.0,
            "total_road_edges": 0,
            "ordered_edge_sequence": [],
            "topology_status": "INCOMPLETE_TOPOLOGY",
            "endpoint_status": "HAS_UNRESOLVED_ENDPOINTS",
            "geometry_status": "DISCONTINUOUS_OR_MISSING",
            "shape_alignment_status": "UNAVAILABLE",
            "restriction_status": "VIA_NODE_ENFORCED_NO_UNSUPPORTED_HIT",
            "restriction_compliance_status": "NOT_EVALUATED",
            "operational_status": "NOT_OPERATIONALLY_VALIDATED",
            "warnings": [],
            "failure_reasons": ["UNMATCHED_STOP"],
            "shape_comparison": {"status": "INCOMPLETE_ROUTE_SKIPPED"},
        },
    ]
    with open(reval_dir / "pattern_revalidation_results.jsonl", "w", encoding="utf-8") as f:
        for r in reval_recs:
            f.write(json.dumps(r) + "\n")

    with open(reval_dir / "pattern_geometry.geojsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({"type": "Feature", "id": "PAT_1", "geometry": {"type": "LineString", "coordinates": [[77.571, 12.971], [77.574, 12.974]]}, "properties": {"pattern_id": "PAT_1", "route_id": "R1"}}) + "\n")
        f.write(json.dumps({"type": "Feature", "id": "PAT_2", "geometry": None, "properties": {"pattern_id": "PAT_2", "route_id": "R2"}}) + "\n")

    with open(reval_dir / "updated_pattern_quality_index.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({"pattern_id": "PAT_1", "updated_qc_decision": "ACCEPT_FOR_NETWORK_EVALUATION", "new_topology_status": "COMPLETE_TOPOLOGY"}) + "\n")
        f.write(json.dumps({"pattern_id": "PAT_2", "updated_qc_decision": "HOLD_FOR_REMEDIATION", "new_topology_status": "INCOMPLETE_TOPOLOGY"}) + "\n")

    ev_report = NetworkEvaluator().evaluate_from_records(
        reval_recs,
        qc_decisions={"PAT_1": "ACCEPT_FOR_NETWORK_EVALUATION", "PAT_2": "HOLD_FOR_REMEDIATION"},
        baseline_metrics={"stops_urban": 3, "average_routes_per_stop": 1.0, "average_route_circuity": 1.0, "median_route_circuity": 1.0, "weakly_connected_components": 1, "strongly_connected_components": 1, "giant_weakly_connected_component_ratio": 1.0},
        road_summary={"total_nodes": 6, "total_directed_edges": 6, "bus_accessible_edges": 6, "weakly_connected_components": 1, "strongly_connected_components": 6, "largest_scc_node_pct": 16.67},
        pattern_summary={"unique_routes_represented": 2, "total_trips_evaluated": 15, "total_unique_patterns": 2},
    )
    (eval_dir / "network_evaluation_summary.json").write_text(json.dumps(ev_report.to_dict()), encoding="utf-8")

    svc = ApplicationService(outputs_dir=out_dir, load_graph=False)
    svc.initialize()
    t_idx = TurnRestrictionIndex([], config=TurnRestrictionConfig(enforce_turn_restrictions=True, enforce_via_way_restrictions=True))
    svc.set_routing_components(g, t_idx, StopEndpointResolver(snaps, {}, g))

    app = create_app(service=svc)
    return TestClient(app)


class TestRouteRankerFastAPI:
    def test_health_dashboard_and_network_metrics(self, tmp_path: Path):
        with _build_api_fixture(tmp_path) as client:
            r_health = client.get("/api/v1/health", headers={"Origin": "http://localhost:3000"})
            assert r_health.status_code == 200
            assert r_health.headers.get("access-control-allow-origin") == "http://localhost:3000"
            assert r_health.json()["road_graph_ready"] is True

            r_dash = client.get("/api/v1/dashboard/summary")
            assert r_dash.status_code == 200
            d = r_dash.json()
            assert d["scheduled_vehicle_kilometres_per_day"] == 3.0
            assert d["quality_distribution"]["HOLD_FOR_REMEDIATION"] == 1
            assert d["quality_distribution"]["ACCEPT_FOR_NETWORK_EVALUATION"] == 1

            r_metrics = client.get("/api/v1/network/metrics")
            assert r_metrics.status_code == 200
            assert "service_and_coverage" in r_metrics.json()

    def test_pagination_bbox_geojson_and_route_endpoints(self, tmp_path: Path):
        with _build_api_fixture(tmp_path) as client:
            r_routes = client.get("/api/v1/network/routes?page=1&page_size=1")
            assert r_routes.status_code == 200
            assert r_routes.json()["pagination"]["total_pages"] == 2
            assert len(r_routes.json()["items"]) == 1

            r_stops_geo = client.get("/api/v1/network/stops/geojson?bbox=77.570,12.970,77.573,12.973")
            assert r_stops_geo.status_code == 200
            feats = r_stops_geo.json()["features"]
            assert len(feats) == 1
            assert feats[0]["geometry"]["coordinates"] == [77.571, 12.971]  # WGS84 [lon, lat]

            # Bad bbox -> structured error
            r_bad_bbox = client.get("/api/v1/network/stops?bbox=1,2,0,3")
            assert r_bad_bbox.status_code == 400
            assert r_bad_bbox.json()["error_code"] == "HTTP_400"

            # Route detail & GeoJSON & 404
            r_rt = client.get("/api/v1/routes/R1")
            assert r_rt.status_code == 200
            assert r_rt.json()["patterns"][0]["updated_qc_decision"] == "ACCEPT_FOR_NETWORK_EVALUATION"
            assert client.get("/api/v1/routes/R_MISSING").status_code == 404

            r_rt_geo = client.get("/api/v1/routes/R1/geojson")
            assert r_rt_geo.status_code == 200
            assert r_rt_geo.json()["features"][0]["geometry"]["type"] == "LineString"

    def test_optimization_and_scenario_workflow_and_errors(self, tmp_path: Path):
        with _build_api_fixture(tmp_path) as client:
            # Invalid / non-routable stop
            assert client.post("/api/v1/optimization/evaluate", json={"origin_stop_id": "NOPE", "destination_stop_id": "S4"}).status_code == 404
            assert client.post("/api/v1/optimization/evaluate", json={"origin_stop_id": "S1", "destination_stop_id": "S_BAD"}).status_code == 422

            # Valid sync optimization
            r_opt = client.post(
                "/api/v1/optimization/evaluate",
                json={"origin_stop_id": "S1", "destination_stop_id": "S4", "max_detour_ratio": 1.5, "target_candidates": 2},
            )
            assert r_opt.status_code == 200
            body = r_opt.json()
            assert body["baseline_distance_m"] == 300.0
            assert body["geojson"]["type"] == "FeatureCollection"

            # Async optimization job
            r_async = client.post(
                "/api/v1/optimization/evaluate",
                json={"origin_stop_id": "S1", "destination_stop_id": "S4", "async_mode": True},
            )
            assert r_async.status_code == 202
            job_id = r_async.json()["job_id"]
            r_job = client.get(f"/api/v1/optimization/jobs/{job_id}")
            assert r_job.status_code == 200

            # Scenario CRUD + evaluate + comparison
            r_create = client.post(
                "/api/v1/scenarios",
                json={"scenario_name": "API_Test_Scenario", "selected_pattern_ids": ["PAT_1"]},
            )
            assert r_create.status_code == 201
            scn_id = r_create.json()["scenario_id"]

            r_eval = client.post(f"/api/v1/scenarios/{scn_id}/evaluate", json={"async_mode": False})
            assert r_eval.status_code == 200
            assert r_eval.json()["status"] == "EVALUATED"

            r_cmp = client.get(f"/api/v1/scenarios/{scn_id}/comparison")
            assert r_cmp.status_code == 200
            assert r_cmp.json()["changes_from_baseline"]["patterns_evaluated"] == 1

