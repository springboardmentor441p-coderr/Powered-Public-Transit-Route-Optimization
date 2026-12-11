"""Tests for Milestone 4.5 Arrival-Time (ETA) Prediction and Chronological Evaluation."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import networkx as nx
import pytest

from routeranker.api.main import create_app
from routeranker.api.services.application_service import ApplicationService
from routeranker.ingestion.schemas import DataMode, PredictionStatus, QualityFlag, TrafficObservation, VehiclePosition
from routeranker.models.arrival import (
    ArrivalTimePredictor,
    ETAEvaluationSample,
    ETAMethod,
    evaluate_eta_predictions,
)
from routeranker.models.traffic import ModelValidationStatus
from routeranker.traffic import InMemoryTrafficStore, RoadSegmentMatcher, TrafficService
from routeranker.vehicles import (
    InMemoryVehicleStore,
    RouteStopAssociator,
    VehicleRoadMatcher,
    VehicleTrackingService,
)


def _eta_setup():
    g = nx.MultiDiGraph()
    g.add_node(1, lat=12.9716, lon=77.5940)
    g.add_node(2, lat=12.9716, lon=77.5952)
    g.add_edge(1, 2, osm_way_id=501, length_m=130.0, oneway=True, bus_accessible=True)

    stops = {
        "S1": {"stop_id": "S1", "stop_name": "Majestic", "lat": 12.9716, "lon": 77.5940},
        "S2": {"stop_id": "S2", "stop_name": "Corp Circle", "lat": 12.9716, "lon": 77.5980},
        "S3": {"stop_id": "S3", "stop_name": "Richmond", "lat": 12.9716, "lon": 77.6020},
    }
    patterns = {
        "PAT_1030_0": {
            "pattern_id": "PAT_1030_0",
            "route_id": "1030",
            "direction_id": 0,
            "ordered_stop_ids": ["S1", "S2", "S3"],
        }
    }
    return g, patterns, stops


def test_eta_traffic_aware_static_fallback_and_stale_telemetry():
    g, pats, stops = _eta_setup()
    now = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)

    v_svc = VehicleTrackingService(
        matcher=VehicleRoadMatcher(graph=g, freshness_ttl_sec=120),
        associator=RouteStopAssociator(pattern_meta=pats, stops_by_id=stops, freshness_ttl_sec=120),
        store=InMemoryVehicleStore(),
        freshness_ttl_sec=120,
    )
    t_svc = TrafficService(
        matcher=RoadSegmentMatcher(graph=g),
        store=InMemoryTrafficStore(),
        freshness_ttl_sec=300,
    )
    predictor = ArrivalTimePredictor(stops_by_id=stops, assumed_static_speed_kmh=18.0, freshness_ttl_sec=120)

    rec = v_svc.ingest_positions(
        [
            VehiclePosition(
                observed_at_utc=now,
                source_provider="unit_test_fixture",
                data_mode=DataMode.SIMULATED_NOT_LIVE,
                vehicle_id="V1",
                route_id="1030",
                trip_id="T1",
                latitude=12.9716,
                longitude=77.5945,
                bearing_deg=90.0,
            )
        ],
        now_utc=now,
    )[0]

    # 1. Without traffic observations -> STATIC_ASSUMPTION_BASELINE (explicitly labeled)
    etas_static = predictor.predict_upcoming_stops(rec, traffic_service=t_svc, max_stops=5, now_utc=now)
    assert len(etas_static) == 2  # S2, S3
    assert etas_static[0].stop_id == "S2"
    assert etas_static[0].eta_method == ETAMethod.STATIC_ASSUMPTION_BASELINE
    assert etas_static[0].prediction_status == PredictionStatus.DEGRADED_FALLBACK
    assert etas_static[0].remaining_travel_time_sec < etas_static[1].remaining_travel_time_sec

    # 2. With fresh traffic observation on 1:2:0 -> TRAFFIC_AWARE
    t_svc.ingest_observation(
        TrafficObservation(
            observed_at_utc=now - timedelta(seconds=20),
            source_provider="tomtom_flow_v4",
            data_mode=DataMode.LIVE,
            latitude=12.9716,
            longitude=77.5946,
            current_speed_kmh=36.0,
            segment_coordinates=[[77.5940, 12.9716], [77.5952, 12.9716]],
        ),
        now_utc=now,
    )
    etas_traffic = predictor.predict_upcoming_stops(rec, traffic_service=t_svc, max_stops=5, now_utc=now)
    assert etas_traffic[0].eta_method == ETAMethod.TRAFFIC_AWARE
    assert etas_traffic[0].prediction_status == PredictionStatus.OK
    assert etas_traffic[0].remaining_travel_time_sec < etas_static[0].remaining_travel_time_sec

    # 3. Stale vehicle telemetry -> UNAVAILABLE
    etas_stale = predictor.predict_upcoming_stops(
        rec, traffic_service=t_svc, max_stops=5, now_utc=now + timedelta(seconds=600)
    )
    assert etas_stale[0].prediction_status == PredictionStatus.UNAVAILABLE
    assert etas_stale[0].eta_method == ETAMethod.UNAVAILABLE


def test_eta_evaluation_insufficient_and_chronological():
    empty_rep = evaluate_eta_predictions(samples=[], min_samples=20)
    assert empty_rep.validation_status == ModelValidationStatus.INSUFFICIENT_TRAINING_DATA

    base = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
    samples = [
        ETAEvaluationSample(
            route_id="1030",
            stop_id="S2",
            prediction_timestamp_utc=base + timedelta(minutes=i * 10),
            predicted_arrival_utc=base + timedelta(minutes=i * 10 + 5),
            actual_arrival_utc=base + timedelta(minutes=i * 10 + 5, seconds=(i % 4) * 15),
            forecast_horizon_minutes=5,
        )
        for i in range(30)
    ]
    rep = evaluate_eta_predictions(samples, min_samples=20)
    assert rep.validation_status == ModelValidationStatus.VALIDATED
    assert rep.overall_metrics is not None
    assert rep.overall_metrics.mae_sec >= 0.0
    assert rep.overall_metrics.p90_ae_sec >= rep.overall_metrics.median_ae_sec


def test_arrival_prediction_api_unavailable_and_populated():
    g, pats, stops = _eta_setup()
    svc = ApplicationService(load_graph=False)
    app = create_app(service=svc)

    with TestClient(app) as client:
        svc.vehicle_service = VehicleTrackingService(
            matcher=VehicleRoadMatcher(graph=g, freshness_ttl_sec=120),
            associator=RouteStopAssociator(pattern_meta=pats, stops_by_id=stops, freshness_ttl_sec=120),
            store=InMemoryVehicleStore(),
            freshness_ttl_sec=120,
        )
        svc.arrival_predictor = ArrivalTimePredictor(stops_by_id=stops, freshness_ttl_sec=120)
        # 1. Unavailable when no vehicles exist
        r0 = client.get("/api/v1/predictions/arrival")
        assert r0.status_code == 200
        assert r0.json()["data_mode"] == "UNAVAILABLE"
        assert r0.json()["items"] == []

        # 2. Ingest one vehicle and verify arrival predictions
        now = datetime.now(timezone.utc)
        svc.vehicle_service.ingest_positions(
            [
                VehiclePosition(
                    observed_at_utc=now,
                    source_provider="unit_test_fixture",
                    data_mode=DataMode.SIMULATED_NOT_LIVE,
                    vehicle_id="KA01F1030",
                    route_id="1030",
                    trip_id="T1030",
                    latitude=12.9716,
                    longitude=77.5945,
                    bearing_deg=90.0,
                )
            ],
            now_utc=now,
        )

        r1 = client.get("/api/v1/predictions/arrival/routes/1030")
        assert r1.status_code == 200
        body = r1.json()
        assert len(body["items"]) == 2
        assert body["items"][0]["stop_id"] == "S2"

