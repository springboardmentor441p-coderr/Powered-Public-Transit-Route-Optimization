"""Tests for Milestone 4.2 Traffic Intelligence, Road-Segment Matching, Storage, and FastAPI Routes."""

import asyncio
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import httpx
import networkx as nx
import pytest

from routeranker.api.main import create_app
from routeranker.api.services.application_service import ApplicationService
from routeranker.ingestion.schemas import DataMode, ProviderStatus, QualityFlag, TrafficObservation
from routeranker.ingestion.traffic_adapter import TomTomFlowTrafficAdapter
from routeranker.traffic import (
    InMemoryTrafficStore,
    MatchConfidence,
    RoadSegmentMatcher,
    TrafficService,
)


def _sample_graph() -> nx.MultiDiGraph:
    """Small synthetic Bengaluru-area MultiDiGraph for read-only matching tests."""
    g = nx.MultiDiGraph()
    # Way 101: Eastbound edge 1 -> 2 near (12.9716, 77.5946)
    g.add_node(1, lat=12.9716, lon=77.5940)
    g.add_node(2, lat=12.9716, lon=77.5952)
    g.add_edge(1, 2, osm_way_id=101, length_m=130.0, oneway=False, bus_accessible=True)
    g.add_edge(2, 1, osm_way_id=101, length_m=130.0, oneway=False, bus_accessible=True)

    # Way 202: Isolated northbound one-way road near (12.9800, 77.6000)
    g.add_node(3, lat=12.9795, lon=77.6000)
    g.add_node(4, lat=12.9805, lon=77.6000)
    g.add_edge(3, 4, osm_way_id=202, length_m=111.0, oneway=True, bus_accessible=True)

    # Parallel divided carriageway near (12.9600, 77.5800) - 5m apart
    g.add_node(5, lat=12.96000, lon=77.5795)
    g.add_node(6, lat=12.96000, lon=77.5805)
    g.add_node(7, lat=12.96004, lon=77.5795)
    g.add_node(8, lat=12.96004, lon=77.5805)
    g.add_edge(5, 6, osm_way_id=301, length_m=108.0, oneway=True, bus_accessible=True)
    g.add_edge(7, 8, osm_way_id=302, length_m=108.0, oneway=True, bus_accessible=True)
    return g


# ---------------------------------------------------------------------------
# 1. TomTom Provider Tests (Mocked HTTP, No Real API Keys)
# ---------------------------------------------------------------------------


def test_tomtom_missing_api_key_returns_disabled_without_http():
    adapter = TomTomFlowTrafficAdapter(api_key=None)
    res = asyncio.run(adapter.fetch_traffic(12.9716, 77.5946))
    assert res.status == ProviderStatus.DISABLED
    assert res.data_mode == DataMode.UNAVAILABLE
    assert res.observations == []
    assert "TOMTOM_API_KEY" in (res.message or "")


def test_tomtom_valid_response_and_no_fabricated_confidence():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("unit") == "KMPH"
        return httpx.Response(
            200,
            json={
                "flowSegmentData": {
                    "frc": "FRC2",
                    "currentSpeed": 24,
                    "freeFlowSpeed": 48,
                    "currentTravelTime": 60,
                    "freeFlowTravelTime": 30,
                    # confidence omitted intentionally to verify no fabrication
                    "roadClosure": False,
                    "coordinates": {
                        "coordinate": [
                            {"latitude": 12.9716, "longitude": 77.5940},
                            {"latitude": 12.9716, "longitude": 77.5952},
                        ]
                    },
                }
            },
        )

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = TomTomFlowTrafficAdapter(api_key="dummy-key", client=client)
            return await adapter.fetch_traffic(12.9716, 77.5946)

    res = asyncio.run(_run())
    assert res.status == ProviderStatus.OK
    assert res.data_mode == DataMode.LIVE
    assert len(res.observations) == 1
    obs = res.observations[0]
    assert obs.current_speed_kmh == 24.0
    assert obs.free_flow_speed_kmh == 48.0
    assert obs.current_travel_time_sec == 60.0
    assert obs.free_flow_travel_time_sec == 30.0
    assert obs.congestion_ratio == pytest.approx(0.5)
    assert obs.confidence_score is None  # not fabricated!
    assert obs.road_closure is False
    assert obs.observed_at_utc.tzinfo == timezone.utc


def test_tomtom_error_timeout_malformed_missing_fields_and_invalid_coords():
    def http_err(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="Forbidden")

    def timeout_err(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout")

    def bad_json(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"{bad-json")

    def missing_fields(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"flowSegmentData": {"freeFlowSpeed": 40}})

    async def _call(handler):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await TomTomFlowTrafficAdapter(api_key="dummy", client=client).fetch_traffic(
                12.9716, 77.5946
            )

    assert asyncio.run(_call(http_err)).status == ProviderStatus.ERROR
    assert asyncio.run(_call(timeout_err)).status == ProviderStatus.UNAVAILABLE
    assert asyncio.run(_call(bad_json)).status == ProviderStatus.ERROR
    assert asyncio.run(_call(missing_fields)).status == ProviderStatus.ERROR

    bad_coord = asyncio.run(TomTomFlowTrafficAdapter(api_key="dummy").fetch_traffic(99.0, 77.5))
    assert bad_coord.status == ProviderStatus.ERROR


# ---------------------------------------------------------------------------
# 2. Road-Segment Association Tests (Read-Only MultiDiGraph)
# ---------------------------------------------------------------------------


def test_road_segment_matching_and_no_graph_mutation():
    g = _sample_graph()
    nodes_before, edges_before = g.number_of_nodes(), g.number_of_edges()
    matcher = RoadSegmentMatcher(graph=g)

    # Exact OSM way + Eastbound direction -> 1:2:0
    m1 = matcher.match(
        latitude=12.9716,
        longitude=77.5946,
        osm_way_id=101,
        segment_coordinates=[[77.5940, 12.9716], [77.5952, 12.9716]],
    )
    assert m1.matched is True
    assert m1.segment_id == "1:2:0"
    assert m1.match_confidence == MatchConfidence.EXACT_WAY_AND_DIRECTION

    # Proximity single edge on northbound one-way 202 (3:4:0)
    m2 = matcher.match(
        latitude=12.9800,
        longitude=77.6000,
        segment_coordinates=[[77.6000, 12.9795], [77.6000, 12.9805]],
    )
    assert m2.matched is True
    assert m2.segment_id == "3:4:0"
    assert m2.match_confidence == MatchConfidence.PROXIMITY_SINGLE_EDGE

    # Ambiguous parallel / divided carriageway -> must NOT assign arbitrary edge
    m3 = matcher.match(
        latitude=12.96002,
        longitude=77.5800,
        segment_coordinates=[[77.5795, 12.96002], [77.5805, 12.96002]],
    )
    assert m3.matched is False
    assert m3.segment_id is None
    assert m3.match_confidence == MatchConfidence.AMBIGUOUS_PARALLEL_OR_CARRIAGEWAY
    assert m3.candidate_count >= 2

    # Unmatched far coordinate
    m4 = matcher.match(latitude=13.1000, longitude=77.7000)
    assert m4.matched is False
    assert m4.match_confidence == MatchConfidence.UNMATCHED

    # Graph remains completely unmutated
    assert (g.number_of_nodes(), g.number_of_edges()) == (nodes_before, edges_before)


# ---------------------------------------------------------------------------
# 3. Traffic Service & Storage Tests (Freshness, Dedup, Error Handling)
# ---------------------------------------------------------------------------


def test_traffic_service_freshness_dedup_and_error_handling():
    g = _sample_graph()
    svc = TrafficService(
        matcher=RoadSegmentMatcher(graph=g),
        store=InMemoryTrafficStore(retention_hours=24),
        freshness_ttl_sec=300,
    )

    now = datetime(2026, 12, 5, 12, 0, 0, tzinfo=timezone.utc)
    fresh_obs = TrafficObservation(
        observed_at_utc=now - timedelta(seconds=30),
        source_provider="tomtom_flow_v4",
        data_mode=DataMode.LIVE,
        latitude=12.9800,
        longitude=77.6000,
        current_speed_kmh=28.0,
        free_flow_speed_kmh=40.0,
        segment_coordinates=[[77.6000, 12.9795], [77.6000, 12.9805]],
    )
    rec = svc.ingest_observation(fresh_obs, now_utc=now)
    assert rec.observation.quality_flag == QualityFlag.VALID
    assert rec.match.segment_id == "3:4:0"

    # Duplicate observation does not create a second record
    svc.ingest_observation(fresh_obs, now_utc=now)
    assert len(svc.list_observations(now_utc=now)) == 1

    # Stale observation after TTL (>300s) is flagged STALE, never treated as fresh live traffic
    later = now + timedelta(seconds=600)
    stale_list = svc.list_observations(now_utc=later)
    assert stale_list[0].observation.quality_flag == QualityFlag.STALE
    st_snap = svc.get_status(now_utc=later)
    assert st_snap.is_stale is True
    assert st_snap.data_mode == DataMode.HISTORICAL


# ---------------------------------------------------------------------------
# 4. FastAPI Traffic Endpoint Tests
# ---------------------------------------------------------------------------


def test_traffic_api_endpoints_disabled_and_populated(tmp_path):
    svc = ApplicationService(load_graph=False)
    # Inject small sample graph for matcher without loading 3.15M-edge PBF
    svc.traffic_service = TrafficService(
        matcher=RoadSegmentMatcher(graph=_sample_graph()),
        store=InMemoryTrafficStore(),
        freshness_ttl_sec=300,
    )

    app = create_app(service=svc)
    with TestClient(app) as client:
        # 1. Disabled status initially
        r_status = client.get("/api/v1/traffic/status")
        assert r_status.status_code == 200
        body = r_status.json()
        assert body["provider_status"] == "DISABLED"
        assert body["data_mode"] == "UNAVAILABLE"

        # 2. Empty observations & coverage
        r_obs0 = client.get("/api/v1/traffic/observations")
        assert r_obs0.status_code == 200
        assert r_obs0.json()["items"] == []

        r_seg404 = client.get("/api/v1/traffic/segments/3:4:0")
        assert r_seg404.status_code == 404

        # 3. Ingest one matched + one unmatched observation and verify pagination/segment/coverage
        now = datetime.now(timezone.utc)
        svc.traffic_service.ingest_observation(
            TrafficObservation(
                observed_at_utc=now,
                source_provider="tomtom_flow_v4",
                data_mode=DataMode.LIVE,
                latitude=12.9800,
                longitude=77.6000,
                current_speed_kmh=25.0,
                free_flow_speed_kmh=50.0,
                segment_coordinates=[[77.6000, 12.9795], [77.6000, 12.9805]],
            ),
            now_utc=now,
        )
        svc.traffic_service.ingest_observation(
            TrafficObservation(
                observed_at_utc=now,
                source_provider="tomtom_flow_v4",
                data_mode=DataMode.LIVE,
                latitude=13.1000,
                longitude=77.7000,
                current_speed_kmh=35.0,
            ),
            now_utc=now,
        )

        r_obs = client.get("/api/v1/traffic/observations?page=1&page_size=1")
        assert r_obs.status_code == 200
        j_obs = r_obs.json()
        assert j_obs["pagination"]["total_items"] == 2
        assert j_obs["pagination"]["total_pages"] == 2
        assert len(j_obs["items"]) == 1

        r_seg = client.get("/api/v1/traffic/segments/3:4:0")
        assert r_seg.status_code == 200
        assert r_seg.json()["observation_count"] == 1

        r_cov = client.get("/api/v1/traffic/coverage")
        assert r_cov.status_code == 200
        cov = r_cov.json()
        assert cov["total_observations"] == 2
        assert cov["matched_road_segments"] == 1
        assert cov["unmatched_observations"] == 1

