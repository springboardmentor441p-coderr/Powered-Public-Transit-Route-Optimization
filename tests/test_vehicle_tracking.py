"""Tests for Milestone 4.5 AVL Adapter, Vehicle Storage, Road Matching, Route Association, and API."""

import asyncio
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import httpx
import networkx as nx
import pytest

from routeranker.api.main import create_app
from routeranker.api.services.application_service import ApplicationService
from routeranker.ingestion.avl_adapter import (
    AuthorizedBmtcAvlAdapter,
    GtfsRtVehiclePositionsAdapter,
)
from routeranker.ingestion.schemas import DataMode, ProviderStatus, QualityFlag, VehiclePosition
from routeranker.vehicles import (
    InMemoryVehicleStore,
    RouteAssociationStatus,
    RouteStopAssociator,
    VehicleMatchStatus,
    VehicleRoadMatcher,
    VehicleTrackingService,
)


def _sample_road_graph() -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    # Eastbound one-way bus road 1 -> 2 at (12.9716, 77.5940 -> 77.5952)
    g.add_node(1, lat=12.9716, lon=77.5940)
    g.add_node(2, lat=12.9716, lon=77.5952)
    g.add_edge(1, 2, osm_way_id=501, length_m=130.0, oneway=True, bus_accessible=True)

    # Parallel divided carriageway at (12.9600, 77.5800) - 5m apart
    g.add_node(3, lat=12.96000, lon=77.5795)
    g.add_node(4, lat=12.96000, lon=77.5805)
    g.add_node(5, lat=12.96004, lon=77.5795)
    g.add_node(6, lat=12.96004, lon=77.5805)
    g.add_edge(3, 4, osm_way_id=601, length_m=108.0, oneway=True, bus_accessible=True)
    g.add_edge(5, 6, osm_way_id=602, length_m=108.0, oneway=True, bus_accessible=True)
    return g


def _sample_gtfs_meta():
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
    return patterns, stops


# ---------------------------------------------------------------------------
# 1. AVL Adapter Tests (Mocked HTTP, No Credentials)
# ---------------------------------------------------------------------------


def test_avl_adapters_disabled_when_unconfigured():
    r1 = asyncio.run(GtfsRtVehiclePositionsAdapter(feed_url=None).fetch_vehicle_positions())
    r2 = asyncio.run(AuthorizedBmtcAvlAdapter(base_url=None, api_key=None).fetch_vehicle_positions())
    for res in (r1, r2):
        assert res.status == ProviderStatus.DISABLED
        assert res.data_mode == DataMode.UNAVAILABLE
        assert res.observations == []


def test_gtfs_rt_json_valid_missing_optional_and_invalid_filtered():
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "entity": [
                    {
                        "id": "e1",
                        "vehicle": {
                            "vehicle": {"id": "KA01F1001"},
                            "trip": {"route_id": "1030", "trip_id": "T1"},
                            "position": {"latitude": 12.9716, "longitude": 77.5946, "bearing": 90.0, "speed": 7.5},
                            "timestamp": 1796550000,
                        },
                    },
                    {
                        "id": "e2_missing_opt",
                        "vehicle": {
                            "vehicle": {"id": "KA01F1002"},
                            "position": {"latitude": 12.9720, "longitude": 77.5950},
                        },
                    },
                    {
                        "id": "e3_invalid_coords",
                        "vehicle": {
                            "vehicle": {"id": "BAD"},
                            "position": {"latitude": 99.0, "longitude": 77.5},
                        },
                    },
                ]
            },
        )

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = GtfsRtVehiclePositionsAdapter(
                feed_url="https://example.invalid/gtfs-rt", api_key="secret-token", client=client
            )
            return await adapter.fetch_vehicle_positions()

    res = asyncio.run(_run())
    assert res.status == ProviderStatus.OK
    assert len(res.observations) == 2
    assert res.observations[0].vehicle_id == "KA01F1001"
    assert res.observations[1].route_id is None
    assert res.observations[1].bearing_deg is None


def test_avl_http_error_timeout_and_secret_masking():
    def err_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="Bad Gateway")

    def timeout_handler(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    async def _call(handler):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await AuthorizedBmtcAvlAdapter(
                base_url="https://avl.example.invalid",
                api_key="super-secret-avl-key",
                client=client,
            ).fetch_vehicle_positions()

    e_res = asyncio.run(_call(err_handler))
    assert e_res.status == ProviderStatus.ERROR
    assert "super-secret-avl-key" not in (e_res.message or "")

    t_res = asyncio.run(_call(timeout_handler))
    assert t_res.status == ProviderStatus.UNAVAILABLE


# ---------------------------------------------------------------------------
# 2. Storage, Road Matching & Route Association Tests
# ---------------------------------------------------------------------------


def test_vehicle_storage_out_of_order_dedup_and_retention():
    store = InMemoryVehicleStore(retention_hours=2)
    g = _sample_road_graph()
    pats, stops = _sample_gtfs_meta()
    matcher = VehicleRoadMatcher(graph=g, freshness_ttl_sec=600)
    assoc_eng = RouteStopAssociator(pattern_meta=pats, stops_by_id=stops, freshness_ttl_sec=600)

    t1 = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)
    t0 = t1 - timedelta(minutes=5)
    t_old = t1 - timedelta(hours=5)

    for ts in (t1, t0, t1, t_old):  # includes out-of-order t0, duplicate t1, expired t_old
        pos = VehiclePosition(
            observed_at_utc=ts,
            source_provider="unit_test_fixture",
            data_mode=DataMode.SIMULATED_NOT_LIVE,
            vehicle_id="V1",
            route_id="1030",
            trip_id="T1",
            latitude=12.9716,
            longitude=77.5945,
            bearing_deg=90.0,
        )
        m = matcher.match(pos, now_utc=t1)
        a, n = assoc_eng.associate_and_progress(pos, now_utc=t1)
        store.save_position(pos, m, a, n)

    latest = store.get_latest("V1")
    assert latest is not None
    assert latest.position.observed_at_utc == t1  # out-of-order t0 did not overwrite t1
    assert len(store.get_history("V1")) == 3  # duplicate t1 ignored

    removed = store.prune_expired(now_utc=t1)
    assert removed == 1
    assert len(store.get_history("V1")) == 2


def test_vehicle_road_matching_and_graph_immutability():
    g = _sample_road_graph()
    n_before, e_before = g.number_of_nodes(), g.number_of_edges()
    matcher = VehicleRoadMatcher(graph=g, freshness_ttl_sec=120)
    now = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)

    # Exact eastbound match on 1:2:0
    ok = VehiclePosition(
        observed_at_utc=now,
        source_provider="test",
        data_mode=DataMode.SIMULATED_NOT_LIVE,
        vehicle_id="V1",
        latitude=12.9716,
        longitude=77.5946,
        bearing_deg=90.0,
    )
    assert matcher.match(ok, now_utc=now).status == VehicleMatchStatus.MATCHED

    # Direction mismatch (westbound 270° on eastbound one-way) -> UNMATCHED
    wrong_dir = ok.model_copy(update={"bearing_deg": 270.0})
    assert matcher.match(wrong_dir, now_utc=now).status == VehicleMatchStatus.UNMATCHED

    # Parallel divided carriageway ambiguity -> AMBIGUOUS
    ambig = ok.model_copy(update={"latitude": 12.96002, "longitude": 77.5800})
    assert matcher.match(ambig, now_utc=now).status == VehicleMatchStatus.AMBIGUOUS

    # Stale position -> STALE_POSITION
    stale = ok.model_copy(update={"observed_at_utc": now - timedelta(seconds=600)})
    assert matcher.match(stale, now_utc=now).status == VehicleMatchStatus.STALE_POSITION

    assert (g.number_of_nodes(), g.number_of_edges()) == (n_before, e_before)


def test_route_association_and_deviation():
    pats, stops = _sample_gtfs_meta()
    assoc_eng = RouteStopAssociator(pattern_meta=pats, stops_by_id=stops, freshness_ttl_sec=120)
    now = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)

    # Missing route & trip -> UNKNOWN (never proximity-inferred)
    no_route = VehiclePosition(
        observed_at_utc=now,
        source_provider="test",
        data_mode=DataMode.SIMULATED_NOT_LIVE,
        vehicle_id="V1",
        latitude=12.9716,
        longitude=77.5940,
    )
    a0, n0 = assoc_eng.associate_and_progress(no_route, now_utc=now)
    assert a0.status == RouteAssociationStatus.UNKNOWN
    assert n0.available is False

    # Valid route + trip near S1 -> next stop is S2
    on_route = no_route.model_copy(update={"route_id": "1030", "trip_id": "T1", "bearing_deg": 90.0})
    a1, n1 = assoc_eng.associate_and_progress(on_route, now_utc=now)
    assert a1.status == RouteAssociationStatus.MATCHED_BY_TRIP
    assert n1.available is True
    assert n1.next_stop_id == "S2"

    # Far deviation (>500m) -> ROUTE_DEVIATION
    off_route = on_route.model_copy(update={"latitude": 13.0500, "longitude": 77.7000})
    a2, n2 = assoc_eng.associate_and_progress(off_route, now_utc=now)
    assert a2.status == RouteAssociationStatus.ROUTE_DEVIATION
    assert n2.available is False


# ---------------------------------------------------------------------------
# 3. FastAPI Vehicle Endpoints Tests
# ---------------------------------------------------------------------------


def test_vehicle_api_endpoints_unavailable_and_populated():
    svc = ApplicationService(load_graph=False)
    pats, stops = _sample_gtfs_meta()
    app = create_app(service=svc)

    with TestClient(app) as client:
        svc.vehicle_service = VehicleTrackingService(
            matcher=VehicleRoadMatcher(graph=_sample_road_graph(), freshness_ttl_sec=120),
            associator=RouteStopAssociator(pattern_meta=pats, stops_by_id=stops, freshness_ttl_sec=120),
            store=InMemoryVehicleStore(),
            freshness_ttl_sec=120,
        )
        st = client.get("/api/v1/vehicles/status")
        assert st.status_code == 200
        assert st.json()["provider_status"] == "DISABLED"
        assert st.json()["data_mode"] == "UNAVAILABLE"

        assert client.get("/api/v1/vehicles/MISSING").status_code == 404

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
                    speed_mps=6.0,
                )
            ],
            now_utc=now,
        )

        r_list = client.get("/api/v1/vehicles")
        assert r_list.status_code == 200
        assert r_list.json()["pagination"]["total_items"] == 1

        r_det = client.get("/api/v1/vehicles/KA01F1030")
        assert r_det.status_code == 200
        assert r_det.json()["matching_status"] == "MATCHED"

        r_geo = client.get("/api/v1/vehicles/geojson")
        assert r_geo.status_code == 200
        feat = r_geo.json()["features"][0]
        assert feat["geometry"]["coordinates"] == [77.5945, 12.9716]  # WGS84 [lon, lat]

        r_hist = client.get("/api/v1/vehicles/KA01F1030/history")
        assert r_hist.status_code == 200
        assert r_hist.json()["pagination"]["total_items"] == 1

        r_up = client.get("/api/v1/vehicles/KA01F1030/upcoming-stops")
        assert r_up.status_code == 200
        assert r_up.json()["next_stop_id"] == "S2"

