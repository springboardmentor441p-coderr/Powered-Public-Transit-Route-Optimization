"""Deterministic unit tests for terminal and depot access modelling (Milestone 3, Task 3.4).

Covers all 15 required validation scenarios:
1. Verified internal road
2. Verified entrance
3. Potential entrance without sufficient evidence
4. Restricted/private road
5. Disconnected internal road
6. Stop close to a road but without verified access
7. Existing unmatched stop with no access evidence
8. Multiple candidate entrances
9. One-way access road
10. Parallel road edges
11. Existing graph remains unchanged
12. Connector geometry and length
13. Projected CRS distance calculations
14. No duplicate connector records
15. Correct classification reconciliation
"""

import json
import math
from typing import Tuple

import networkx as nx
import pytest

from routeranker.config import TerminalAccessConfig
from routeranker.stop_snapper import utm43n_to_wgs84, wgs84_to_utm43n
from routeranker.terminal_access import (
    AccessClassification,
    EntranceNode,
    TerminalAccessModeler,
    TerminalStopCandidate,
    export_terminal_access_outputs,
)


def _offset_latlon(lat: float, lon: float, east_m: float, north_m: float) -> Tuple[float, float]:
    """Create exact metric offset in EPSG:32643 and convert back to WGS84."""
    e, n = wgs84_to_utm43n(lat, lon)
    la, lo = utm43n_to_wgs84(float(e) + east_m, float(n) + north_m)
    return float(la), float(lo)


def _add_edge(
    g: nx.MultiDiGraph,
    u: int,
    u_lat: float,
    u_lon: float,
    v: int,
    v_lat: float,
    v_lon: float,
    highway: str = "primary",
    osm_way_id: int = 1001,
    bus_accessible: bool = True,
    oneway: bool = False,
    access: str = None,
    bus: str = None,
    service: str = None,
) -> None:
    g.add_node(u, lat=u_lat, lon=u_lon)
    g.add_node(v, lat=v_lat, lon=v_lon)
    attrs = {
        "highway": highway,
        "osm_way_id": osm_way_id,
        "bus_accessible": bus_accessible,
        "oneway": oneway,
        "access": access,
        "bus": bus,
        "service": service,
        "length_m": 50.0,
    }
    g.add_edge(u, v, **attrs)
    if not oneway:
        rev_attrs = dict(attrs)
        rev_attrs["oneway"] = False
        g.add_edge(v, u, **rev_attrs)


def _make_stop(
    stop_id: str,
    name: str,
    lat: float,
    lon: float,
    snap_status: str = "UNMATCHED",
    is_terminal: bool = True,
) -> TerminalStopCandidate:
    return TerminalStopCandidate(
        stop_id=stop_id,
        stop_name=name,
        stop_lat=lat,
        stop_lon=lon,
        snap_status=snap_status,
        snap_distance_m=None,
        snap_osm_way_id=None,
        snap_edge_u=None,
        snap_edge_v=None,
        snap_edge_key=None,
        snap_highway=None,
        is_terminal_candidate=is_terminal,
    )


class TestTerminalAccessModeler:
    """Unit tests for TerminalAccessModeler."""

    BASE_LAT = 12.9778
    BASE_LON = 77.5727

    def test_1_verified_internal_road(self):
        """1. Connected internal service=bus road reaching a public road is VERIFIED_INTERNAL_ROAD & routable."""
        g = nx.MultiDiGraph()
        # Public arterial (1 -> 2) along east-west
        la1, lo1 = self.BASE_LAT, self.BASE_LON
        la2, lo2 = _offset_latlon(la1, lo1, 100.0, 0.0)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="primary", osm_way_id=10, bus_accessible=True)

        # Internal bus terminal apron (3 -> 1) connected to node 1
        la3, lo3 = _offset_latlon(la1, lo1, 0.0, 60.0)
        _add_edge(g, 3, la3, lo3, 1, la1, lo1, highway="service", osm_way_id=20, bus_accessible=True, service="bus")

        s_lat, s_lon = _offset_latlon(la1, lo1, 10.0, 30.0)
        cand = _make_stop("T1", "Majestic TTMC Platform 1", s_lat, s_lon)

        res = TerminalAccessModeler(g).model_stop_access([cand])[0]
        assert res.access_classification == AccessClassification.VERIFIED_INTERNAL_ROAD.value
        assert res.routable is True
        assert res.public_road_osm_way_id == 10
        assert 9.5 <= res.connector_length_m <= 10.5

    def test_2_verified_entrance(self):
        """2. Verified OSM gate/entrance linked to a public bus-accessible road produces VERIFIED_ENTRANCE."""
        g = nx.MultiDiGraph()
        la1, lo1 = self.BASE_LAT, self.BASE_LON
        la2, lo2 = _offset_latlon(la1, lo1, 100.0, 0.0)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="primary", osm_way_id=101, bus_accessible=True)

        # Gate 3m north of the public road
        g_lat, g_lon = _offset_latlon(la1, lo1, 50.0, 3.0)
        ent = EntranceNode(node_id=9001, lat=g_lat, lon=g_lon, barrier="gate", entrance="main")

        # Stop inside compound 60m north of gate
        s_lat, s_lon = _offset_latlon(la1, lo1, 50.0, 63.0)
        cand = _make_stop("T2", "Depot-01", s_lat, s_lon)

        res = TerminalAccessModeler(g, entrances=[ent]).model_stop_access([cand])[0]
        assert res.access_classification == AccessClassification.VERIFIED_ENTRANCE.value
        assert res.routable is True
        assert res.entrance_node_id == 9001
        assert res.public_road_osm_way_id == 101
        assert 62.5 <= res.connector_length_m <= 63.5

    def test_3_potential_entrance_without_sufficient_evidence(self):
        """3. Entrance tagged access=private or far from public road is POTENTIAL_ACCESS & NOT routable."""
        g = nx.MultiDiGraph()
        la1, lo1 = self.BASE_LAT, self.BASE_LON
        la2, lo2 = _offset_latlon(la1, lo1, 100.0, 0.0)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="primary", osm_way_id=101, bus_accessible=True)

        # Private gate
        g_lat, g_lon = _offset_latlon(la1, lo1, 50.0, 5.0)
        ent = EntranceNode(node_id=9002, lat=g_lat, lon=g_lon, barrier="gate", access="private")

        s_lat, s_lon = _offset_latlon(la1, lo1, 50.0, 60.0)
        cand = _make_stop("T3", "Private Campus Stop", s_lat, s_lon)

        res = TerminalAccessModeler(g, entrances=[ent]).model_stop_access([cand])[0]
        assert res.access_classification == AccessClassification.POTENTIAL_ACCESS.value
        assert res.routable is False
        assert res.manual_review_required is True

    def test_4_restricted_private_road(self):
        """4. Private service road without bus authorization is POTENTIAL_ACCESS & non-routable."""
        g = nx.MultiDiGraph()
        la1, lo1 = self.BASE_LAT, self.BASE_LON
        la2, lo2 = _offset_latlon(la1, lo1, 100.0, 0.0)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="primary", osm_way_id=101, bus_accessible=True)

        la3, lo3 = _offset_latlon(la1, lo1, 0.0, 80.0)
        _add_edge(
            g, 3, la3, lo3, 1, la1, lo1,
            highway="service", osm_way_id=202, bus_accessible=False, access="private",
        )

        s_lat, s_lon = _offset_latlon(la1, lo1, 10.0, 40.0)
        cand = _make_stop("T4", "Gated Depot", s_lat, s_lon)

        res = TerminalAccessModeler(g).model_stop_access([cand])[0]
        assert res.access_classification == AccessClassification.POTENTIAL_ACCESS.value
        assert res.routable is False

    def test_5_disconnected_internal_road(self):
        """5. Internal road not connected to public road graph is POTENTIAL_ACCESS & non-routable."""
        g = nx.MultiDiGraph()
        # Public road far away (200m south)
        la1, lo1 = _offset_latlon(self.BASE_LAT, self.BASE_LON, 0.0, -200.0)
        la2, lo2 = _offset_latlon(la1, lo1, 100.0, 0.0)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="primary", osm_way_id=101, bus_accessible=True)

        # Disconnected internal road (nodes 3-4)
        la3, lo3 = self.BASE_LAT, self.BASE_LON
        la4, lo4 = _offset_latlon(la3, lo3, 50.0, 0.0)
        _add_edge(g, 3, la3, lo3, 4, la4, lo4, highway="service", osm_way_id=303, bus_accessible=False)

        s_lat, s_lon = _offset_latlon(la3, lo3, 25.0, 5.0)
        cand = _make_stop("T5", "Isolated Terminal Loop", s_lat, s_lon)

        res = TerminalAccessModeler(g).model_stop_access([cand])[0]
        assert res.access_classification == AccessClassification.POTENTIAL_ACCESS.value
        assert res.routable is False

    def test_6_stop_close_to_road_without_verified_access(self):
        """6. Stop matched on public road without internal road/gate is UNKNOWN_ACCESS & non-routable."""
        g = nx.MultiDiGraph()
        la1, lo1 = self.BASE_LAT, self.BASE_LON
        la2, lo2 = _offset_latlon(la1, lo1, 100.0, 0.0)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="primary", osm_way_id=101, bus_accessible=True)

        s_lat, s_lon = _offset_latlon(la1, lo1, 50.0, 10.0)
        cand = _make_stop("T6", "Roadside Bus Stand", s_lat, s_lon, snap_status="HIGH_CONFIDENCE")

        res = TerminalAccessModeler(g).model_stop_access([cand])[0]
        assert res.access_classification == AccessClassification.UNKNOWN_ACCESS.value
        assert res.routable is False

    def test_7_unmatched_stop_with_no_access_evidence(self):
        """7. Unmatched stop with no nearby road/entrance is NO_ACCESS_EVIDENCE & non-routable."""
        g = nx.MultiDiGraph()
        la1, lo1 = self.BASE_LAT, self.BASE_LON
        la2, lo2 = _offset_latlon(la1, lo1, 100.0, 0.0)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="primary", osm_way_id=101, bus_accessible=True)

        # 400m north (beyond 250m public road search radius)
        s_lat, s_lon = _offset_latlon(la1, lo1, 50.0, 400.0)
        cand = _make_stop("T7", "Remote Village", s_lat, s_lon, snap_status="UNMATCHED", is_terminal=False)

        res = TerminalAccessModeler(g).model_stop_access([cand])[0]
        assert res.access_classification == AccessClassification.NO_ACCESS_EVIDENCE.value
        assert res.routable is False

    def test_8_multiple_candidate_entrances(self):
        """8. Multiple candidate entrances: selects nearest verified entrance and counts candidates."""
        g = nx.MultiDiGraph()
        la1, lo1 = self.BASE_LAT, self.BASE_LON
        la2, lo2 = _offset_latlon(la1, lo1, 100.0, 0.0)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="primary", osm_way_id=101, bus_accessible=True)

        g1_lat, g1_lon = _offset_latlon(la1, lo1, 30.0, 2.0)
        g2_lat, g2_lon = _offset_latlon(la1, lo1, 80.0, 2.0)
        ent1 = EntranceNode(node_id=9101, lat=g1_lat, lon=g1_lon, barrier="gate", entrance="main")
        ent2 = EntranceNode(node_id=9102, lat=g2_lat, lon=g2_lon, barrier="gate", entrance="exit")

        # Stop closer to gate 9101
        s_lat, s_lon = _offset_latlon(la1, lo1, 32.0, 50.0)
        cand = _make_stop("T8", "Multi-Gate TTMC", s_lat, s_lon)

        res = TerminalAccessModeler(g, entrances=[ent1, ent2]).model_stop_access([cand])[0]
        assert res.access_classification == AccessClassification.VERIFIED_ENTRANCE.value
        assert res.entrance_node_id == 9101
        assert res.candidate_entrances_count == 2

    def test_9_one_way_access_road(self):
        """9. One-way internal road pointing AWAY from public road (1 -> 3) fails directed egress BFS."""
        g = nx.MultiDiGraph()
        la1, lo1 = self.BASE_LAT, self.BASE_LON
        la2, lo2 = _offset_latlon(la1, lo1, 100.0, 0.0)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="primary", osm_way_id=101, bus_accessible=True)

        # One-way dead-end inside depot: 1 -> 4 (0..100m) -> 3 (100..200m)
        la4, lo4 = _offset_latlon(la1, lo1, 0.0, 100.0)
        la3, lo3 = _offset_latlon(la1, lo1, 0.0, 200.0)
        _add_edge(g, 1, la1, lo1, 4, la4, lo4, highway="service", osm_way_id=201, bus_accessible=True, oneway=True, service="bus")
        _add_edge(g, 4, la4, lo4, 3, la3, lo3, highway="service", osm_way_id=202, bus_accessible=True, oneway=True, service="bus")

        # Stop near (4 -> 3) at y=190m (1 -> 4 is >75m away; 4 -> 3 is a one-way dead end with no directed egress)
        s_lat, s_lon = _offset_latlon(la1, lo1, 5.0, 190.0)
        cand = _make_stop("T9", "One-Way Dead End", s_lat, s_lon)

        res = TerminalAccessModeler(g).model_stop_access([cand])[0]
        assert res.access_classification == AccessClassification.POTENTIAL_ACCESS.value
        assert res.routable is False

    def test_10_parallel_road_edges(self):
        """10. Parallel road edges in MultiDiGraph are handled cleanly with edge_key preserved."""
        g = nx.MultiDiGraph()
        la1, lo1 = self.BASE_LAT, self.BASE_LON
        la2, lo2 = _offset_latlon(la1, lo1, 100.0, 0.0)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="primary", osm_way_id=101, bus_accessible=True)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="trunk", osm_way_id=102, bus_accessible=True)

        g_lat, g_lon = _offset_latlon(la1, lo1, 50.0, 2.0)
        ent = EntranceNode(node_id=9201, lat=g_lat, lon=g_lon, barrier="gate")
        s_lat, s_lon = _offset_latlon(la1, lo1, 50.0, 40.0)
        cand = _make_stop("T10", "Parallel Edge Terminal", s_lat, s_lon)

        res = TerminalAccessModeler(g, entrances=[ent]).model_stop_access([cand])[0]
        assert res.access_classification == AccessClassification.VERIFIED_ENTRANCE.value
        assert res.edge_key is not None

    def test_11_existing_graph_remains_unchanged(self):
        """11. Terminal access modelling never mutates the physical road graph."""
        g = nx.MultiDiGraph()
        la1, lo1 = self.BASE_LAT, self.BASE_LON
        la2, lo2 = _offset_latlon(la1, lo1, 100.0, 0.0)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="primary", osm_way_id=101, bus_accessible=True)

        orig_nodes = set(g.nodes())
        orig_edges = list(g.edges(keys=True, data=True))

        cand = _make_stop("T11", "Immutable Graph Terminal", la1, lo1)
        TerminalAccessModeler(g).model_stop_access([cand])

        assert set(g.nodes()) == orig_nodes
        assert list(g.edges(keys=True, data=True)) == orig_edges

    def test_12_and_13_connector_geometry_length_and_crs(self):
        """12 & 13. Connector WKT geometry and EPSG:32643 metric length are accurate."""
        g = nx.MultiDiGraph()
        la1, lo1 = self.BASE_LAT, self.BASE_LON
        la2, lo2 = _offset_latlon(la1, lo1, 100.0, 0.0)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="primary", osm_way_id=101, bus_accessible=True)

        g_lat, g_lon = _offset_latlon(la1, lo1, 50.0, 0.0)
        ent = EntranceNode(node_id=9301, lat=g_lat, lon=g_lon, entrance="main")

        # Stop 40m north of gate
        s_lat, s_lon = _offset_latlon(la1, lo1, 50.0, 40.0)
        cand = _make_stop("T12", "Metric Check Terminal", s_lat, s_lon)

        res = TerminalAccessModeler(g, entrances=[ent]).model_stop_access([cand])[0]
        assert res.connector_geometry_wkt.startswith("LINESTRING (")
        assert 39.8 <= res.connector_length_m <= 40.2

    def test_14_and_15_no_duplicates_and_reconciliation(self, tmp_path):
        """14 & 15. One record per stop, unique connector IDs, and exact reconciliation counts."""
        g = nx.MultiDiGraph()
        la1, lo1 = self.BASE_LAT, self.BASE_LON
        la2, lo2 = _offset_latlon(la1, lo1, 100.0, 0.0)
        _add_edge(g, 1, la1, lo1, 2, la2, lo2, highway="primary", osm_way_id=101, bus_accessible=True)

        s_far_lat, s_far_lon = _offset_latlon(la1, lo1, 50.0, 500.0)
        cands = [
            _make_stop("S_A", "Terminal A", la1, lo1, snap_status="HIGH_CONFIDENCE"),
            _make_stop("S_B", "Remote B", s_far_lat, s_far_lon, snap_status="UNMATCHED", is_terminal=False),
        ]
        results = TerminalAccessModeler(g).model_stop_access(cands)
        assert len(results) == 2
        assert len({r.connector_id for r in results}) == 2

        summary = export_terminal_access_outputs(
            results=results,
            config=TerminalAccessConfig(),
            duration_sec=0.1,
            peak_memory_mb=100.0,
            total_entrances_extracted=0,
            output_dir=tmp_path,
        )
        assert summary["reconciliation"]["total_inspected_stops"] == 2
        assert summary["reconciliation"]["reconciled_ok"] is True
