"""
tests/test_api.py
=================
Integration tests validating all RouteRanker v2.0 FastAPI REST API endpoints.
"""

import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

# Ensure project root is on sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.main import app

client = TestClient(app)


def test_health_endpoint():
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "healthy"
    assert data["version"] == "2.0.0"


def test_coverage_endpoint():
    res = client.get("/api/data/coverage")
    assert res.status_code == 200
    data = res.json()
    assert data["matched_rows_count"] == 28374
    assert data["unmatched_schedule_rows_count"] == 24
    assert data["total_routes"] == 125
    assert data["total_service_dates"] == 251
    assert data["zero_rides_count"] == 36
    assert len(data["snapshot_windows"]) == 8


def test_routes_list_endpoint():
    res = client.get("/api/routes")
    assert res.status_code == 200
    data = res.json()
    assert data["total_routes"] >= 100
    # Verify string route preserving prefixes
    routes = [r["route"] for r in data["routes"]]
    assert any(r.startswith("N") or r.startswith("X") or r.startswith("J") for r in routes)


def test_route_history_endpoint():
    res = client.get("/api/routes/20/history")
    assert res.status_code == 200
    data = res.json()
    assert data["route"] == "20"
    assert data["total_observations"] > 0
    assert len(data["history"]) > 0
    first_obs = data["history"][0]
    assert "rides" in first_obs
    assert "scheduled_trips" in first_obs


def test_rankings_endpoint():
    res = client.get("/api/rankings?daytype=W&sort_by=service_productivity_metric_rank")
    assert res.status_code == 200
    data = res.json()
    assert data["daytype"] == "W"
    assert data["eligible_routes_count"] > 0
    top1 = data["rankings"][0]
    assert top1["service_productivity_metric_rank"] == 1
    assert top1["boardings_per_scheduled_service_hour"] > 0


def test_routes_compare_endpoint():
    res = client.get("/api/routes/compare?routes=49&routes=X49")
    assert res.status_code == 200
    data = res.json()
    assert len(data["routes"]) == 2
    assert len(data["pairwise_overlaps"]) == 1
    ov = data["pairwise_overlaps"][0]
    assert ov["shared_stops_count"] > 0
    assert ov["smaller_route_overlap"] > 0


def test_forecasts_endpoint():
    res = client.get("/api/forecasts?route=20")
    assert res.status_code == 200
    data = res.json()
    assert data["route"] == "20"
    assert data["status"] in {"ok", "fallback", "insufficient_history"}
    assert "reason_code" in data
    assert data["model_version"] == "2.0.0"
    assert "issued_at" in data
    assert "latest_available_date" in data
    assert "release_delay_assumption" in data
    assert "mae" in data["pooled_metrics"]
    assert "wape" in data["pooled_metrics"]
    assert len(data["data_points"]) > 0
    pt0 = data["data_points"][0]
    assert "rides_28_days_before_available" in pt0
    assert "status" in pt0
    assert "reason_code" in pt0


def test_forecasts_as_of_date_prevents_future_leakage():
    res = client.get("/api/forecasts?route=20&as_of_date=2026-06-10&reporting_delay_days=1")
    assert res.status_code == 200
    data = res.json()
    assert data["latest_available_date"] == "2026-06-09"
    for pt in data["data_points"]:
        assert pt["service_date"] <= "2026-06-10"
        if pt["service_date"] == "2026-06-10":
            assert pt["actual_revealed"] is False
            assert pt["actual_rides"] is None


def test_replay_clock_lifecycle():
    create_res = client.post(
        "/api/replays",
        json={
            "route": "20",
            "experiment": "matched_service",
            "start_date": "2026-06-01",
            "end_date": "2026-07-31",
            "playback_speed": 2.0,
            "reporting_delay_days": 1,
        },
    )
    assert create_res.status_code == 200
    created = create_res.json()
    replay_id = created["replay_id"]
    assert created["status"] == "paused"
    assert created["virtual_date"] == "2026-06-01"
    assert created["latest_available_date"] == "2026-05-31"
    if created["target_day"] is not None:
        assert created["target_day"]["actual_revealed"] is False
        assert created["target_day"]["actual_rides"] is None

    # Advance 1 day to 2026-06-02 -> 2026-06-01 actual becomes revealed
    adv_res = client.post(f"/api/replays/{replay_id}/control", json={"action": "advance", "days": 1})
    assert adv_res.status_code == 200
    advanced = adv_res.json()
    assert advanced["virtual_date"] == "2026-06-02"
    assert advanced["latest_available_date"] == "2026-06-01"
    jun1 = next((p for p in advanced["timeline"] if p["service_date"] == "2026-06-01"), None)
    if jun1 is not None:
        assert jun1["actual_revealed"] is True
        assert jun1["actual_rides"] is not None
    if advanced["target_day"] is not None:
        assert advanced["target_day"]["actual_revealed"] is False
        assert advanced["target_day"]["actual_rides"] is None

    # Start & pause & reset
    start_res = client.post(f"/api/replays/{replay_id}/control", json={"action": "start"})
    assert start_res.status_code == 200
    assert start_res.json()["status"] == "running"

    get_res = client.get(f"/api/replays/{replay_id}")
    assert get_res.status_code == 200

    pause_res = client.post(f"/api/replays/{replay_id}/control", json={"action": "pause"})
    assert pause_res.status_code == 200
    assert pause_res.json()["status"] == "paused"

    reset_res = client.post(f"/api/replays/{replay_id}/control", json={"action": "reset"})
    assert reset_res.status_code == 200
    assert reset_res.json()["virtual_date"] == "2026-06-01"
    assert reset_res.json()["status"] == "paused"


def test_scenario_calculation_endpoint():
    payload = {
        "route": "20",
        "daytype": "W",
        "frequency_change_pct": 25.0,
    }
    res = client.post("/api/scenarios", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["route"] == "20"
    assert data["baseline"]["scheduled_trips"] > 0
    assert data["scenario"]["scheduled_trips"] > data["baseline"]["scheduled_trips"]
    assert len(data["missing_operational_constraints"]) == 5


def test_model_evaluation_endpoint():
    res = client.get("/api/models/evaluation")
    assert res.status_code == 200
    data = res.json()
    assert data["artifact_version"] == "2.0.0"
    assert "demand_only" in data and data["demand_only"] is not None
    assert "matched_service" in data and data["matched_service"] is not None
    assert "controlled_comparison" in data and data["controlled_comparison"] is not None
    assert "xgboost" in data["matched_service"]["models"]


def test_route_history_as_of_date_gating():
    res = client.get("/api/routes/20/history?as_of_date=2026-06-10&reporting_delay_days=1")
    assert res.status_code == 200
    data = res.json()
    assert data["latest_available_date"] == "2026-06-09"
    assert data["date_to"] <= "2026-06-09"
    assert all(item["service_date"] <= "2026-06-09" for item in data["history"])


def test_route_groups_endpoint():
    res = client.get("/api/route-groups")
    assert res.status_code == 200
    data = res.json()
    assert data["n_clusters"] == 5
    assert data["total_routes"] == 125
    assert sum(g["route_count"] for g in data["groups"]) == 125
    assert len(data["groups"]) == 5
    for g in data["groups"]:
        assert len(g["routes"]) == g["route_count"]
