"""Deterministic unit tests for direction-aware stop-to-road snapping (Milestone 3, Task 3.3).

Covers all 15 required validation scenarios using synthetic road graphs and GTFS stops:
1. Stop directly on a road segment
2. Stop offset from a road segment
3. Stop closest to the middle of an edge
4. Multiple nearby road candidates
5. Direction-compatible candidate selection
6. Direction-incompatible candidate handling
7. Missing GTFS shape evidence
8. One-way road handling
9. Bidirectional road handling
10. Divided carriageway ambiguity
11. No candidate within the maximum search distance
12. Threshold boundary behaviour (50m and 100m)
13. Projection and distance correctness (EPSG:32643 metres)
14. Preservation of original road graph topology
15. One output record per retained stop
"""

import math
from typing import Tuple

import networkx as nx
import pytest

from routeranker.schemas import Stop
from routeranker.stop_snapper import (
    SnapperConfig,
    StopDirectionEvidence,
    StopSnapper,
    angular_diff_deg,
    utm43n_to_wgs84,
    vector_to_bearing_deg,
    wgs84_to_utm43n,
)


def _offset_latlon(lat: float, lon: float, east_m: float, north_m: float) -> Tuple[float, float]:
    """Helper to create exact metric offsets in EPSG:32643 and convert back to WGS84."""
    e, n = wgs84_to_utm43n(lat, lon)
    lat_out, lon_out = utm43n_to_wgs84(float(e) + east_m, float(n) + north_m)
    return float(lat_out), float(lon_out)


def _make_road_graph_segment(
    u_lat: float,
    u_lon: float,
    v_lat: float,
    v_lon: float,
    oneway: bool = False,
    highway: str = "primary",
    osm_way_id: int = 1001,
    bus_accessible: bool = True,
    graph: nx.MultiDiGraph = None,
    u_id: int = 1,
    v_id: int = 2,
) -> nx.MultiDiGraph:
    """Create a synthetic MultiDiGraph with one or two directed edges."""
    if graph is None:
        graph = nx.MultiDiGraph()
    graph.add_node(u_id, lat=u_lat, lon=u_lon)
    graph.add_node(v_id, lat=v_lat, lon=v_lon)
    graph.add_edge(
        u_id,
        v_id,
        osm_way_id=osm_way_id,
        highway=highway,
        oneway=oneway,
        bus_accessible=bus_accessible,
        length_m=100.0,
    )
    if not oneway:
        graph.add_edge(
            v_id,
            u_id,
            osm_way_id=osm_way_id,
            highway=highway,
            oneway=False,
            bus_accessible=bus_accessible,
            length_m=100.0,
        )
    return graph


class TestStopSnapper:
    """Unit test suite for StopSnapper."""

    BASE_LAT = 12.9778
    BASE_LON = 77.5727

    def test_1_stop_directly_on_road_segment(self):
        """1. Stop positioned directly on the road centerline has ~0m snapping distance."""
        u_lat, u_lon = self.BASE_LAT, self.BASE_LON
        v_lat, v_lon = _offset_latlon(u_lat, u_lon, east_m=100.0, north_m=0.0)
        g = _make_road_graph_segment(u_lat, u_lon, v_lat, v_lon, oneway=True)

        # Stop exactly at midpoint (50m east)
        s_lat, s_lon = _offset_latlon(u_lat, u_lon, east_m=50.0, north_m=0.0)
        stop = Stop(stop_id="S1", stop_name="Midpoint Stop", stop_lat=s_lat, stop_lon=s_lon)
        ev = {"S1": StopDirectionEvidence(bearing_deg=90.0, direction_source="SHAPE_POLYLINE", is_reliable=True)}

        snapper = StopSnapper(g)
        results = snapper.snap_stops([stop], ev)
        assert len(results) == 1
        r = results[0]
        assert r.matching_status == "HIGH_CONFIDENCE"
        assert r.snap_distance_m < 0.01
        assert r.edge_u == 1 and r.edge_v == 2

    def test_2_stop_offset_from_road_segment(self):
        """2. Stop offset perpendicularly by 12m from road reports exact 12m distance."""
        u_lat, u_lon = self.BASE_LAT, self.BASE_LON
        v_lat, v_lon = _offset_latlon(u_lat, u_lon, east_m=100.0, north_m=0.0)
        g = _make_road_graph_segment(u_lat, u_lon, v_lat, v_lon, oneway=True)

        s_lat, s_lon = _offset_latlon(u_lat, u_lon, east_m=40.0, north_m=12.0)
        stop = Stop(stop_id="S2", stop_name="Curbside Stop", stop_lat=s_lat, stop_lon=s_lon)
        ev = {"S2": StopDirectionEvidence(bearing_deg=90.0, direction_source="SHAPE_POLYLINE", is_reliable=True)}

        results = StopSnapper(g).snap_stops([stop], ev)
        r = results[0]
        assert r.matching_status == "HIGH_CONFIDENCE"
        assert 11.9 <= r.snap_distance_m <= 12.1

    def test_3_stop_closest_to_middle_of_edge(self):
        """3. Stop projects onto interior of edge (0 < t < 1), not forced to endpoints."""
        u_lat, u_lon = self.BASE_LAT, self.BASE_LON
        v_lat, v_lon = _offset_latlon(u_lat, u_lon, east_m=200.0, north_m=0.0)
        g = _make_road_graph_segment(u_lat, u_lon, v_lat, v_lon, oneway=True)

        # 60m along a 200m edge -> t = 0.30
        s_lat, s_lon = _offset_latlon(u_lat, u_lon, east_m=60.0, north_m=-8.0)
        stop = Stop(stop_id="S3", stop_name="Interior Stop", stop_lat=s_lat, stop_lon=s_lon)

        results = StopSnapper(g).snap_stops([stop])
        r = results[0]
        assert r.projection_type == "INTERIOR"
        assert 0.29 <= r.edge_t_param <= 0.31
        assert 7.9 <= r.snap_distance_m <= 8.1

    def test_4_multiple_nearby_road_candidates(self):
        """4. Multiple nearby candidates are evaluated, counted, and audited."""
        u_lat, u_lon = self.BASE_LAT, self.BASE_LON
        v_lat, v_lon = _offset_latlon(u_lat, u_lon, east_m=100.0, north_m=0.0)
        g = _make_road_graph_segment(u_lat, u_lon, v_lat, v_lon, oneway=True, osm_way_id=101, u_id=1, v_id=2)

        # Second parallel street 1.0m north (triggers ambiguity)
        u2_lat, u2_lon = _offset_latlon(u_lat, u_lon, east_m=0.0, north_m=1.0)
        v2_lat, v2_lon = _offset_latlon(u_lat, u_lon, east_m=100.0, north_m=1.0)
        _make_road_graph_segment(u2_lat, u2_lon, v2_lat, v2_lon, oneway=True, osm_way_id=102, graph=g, u_id=3, v_id=4)

        s_lat, s_lon = _offset_latlon(u_lat, u_lon, east_m=50.0, north_m=5.0)
        stop = Stop(stop_id="S4", stop_name="Competing Roads", stop_lat=s_lat, stop_lon=s_lon)
        ev = {"S4": StopDirectionEvidence(bearing_deg=90.0, direction_source="SHAPE_POLYLINE", is_reliable=True)}

        results = StopSnapper(g).snap_stops([stop], ev)
        r = results[0]
        assert r.candidate_count_within_max == 2
        assert r.is_ambiguous is True
        assert r.matching_status == "MEDIUM_CONFIDENCE"

    def test_5_direction_compatible_candidate_selection(self):
        """5. Direction-compatible candidate beats a closer direction-incompatible candidate."""
        u1_lat, u1_lon = self.BASE_LAT, self.BASE_LON
        v1_lat, v1_lon = _offset_latlon(u1_lat, u1_lon, east_m=100.0, north_m=0.0)
        # Westbound (270 deg) road at y=0
        g = _make_road_graph_segment(v1_lat, v1_lon, u1_lat, u1_lon, oneway=True, osm_way_id=201, u_id=1, v_id=2)

        # Eastbound (90 deg) road at y=15m
        u2_lat, u2_lon = _offset_latlon(u1_lat, u1_lon, east_m=0.0, north_m=15.0)
        v2_lat, v2_lon = _offset_latlon(u1_lat, u1_lon, east_m=100.0, north_m=15.0)
        _make_road_graph_segment(u2_lat, u2_lon, v2_lat, v2_lon, oneway=True, osm_way_id=202, graph=g, u_id=3, v_id=4)

        # Stop is closer to westbound (5m) than eastbound (10m), but bus travels eastbound (90 deg)
        s_lat, s_lon = _offset_latlon(u1_lat, u1_lon, east_m=50.0, north_m=5.0)
        stop = Stop(stop_id="S5", stop_name="Eastbound Stop", stop_lat=s_lat, stop_lon=s_lon)
        ev = {"S5": StopDirectionEvidence(bearing_deg=90.0, direction_source="SHAPE_POLYLINE", is_reliable=True)}

        results = StopSnapper(g).snap_stops([stop], ev)
        r = results[0]
        assert r.osm_way_id == 202
        assert r.directional_compatibility == "COMPATIBLE"
        assert r.matching_status == "HIGH_CONFIDENCE"

    def test_6_direction_incompatible_candidate_handling(self):
        """6. Only an incompatible one-way road nearby results in LOW_CONFIDENCE, not HIGH_CONFIDENCE."""
        u_lat, u_lon = self.BASE_LAT, self.BASE_LON
        v_lat, v_lon = _offset_latlon(u_lat, u_lon, east_m=100.0, north_m=0.0)
        # Road goes East (90 deg)
        g = _make_road_graph_segment(u_lat, u_lon, v_lat, v_lon, oneway=True, osm_way_id=301)

        s_lat, s_lon = _offset_latlon(u_lat, u_lon, east_m=50.0, north_m=5.0)
        stop = Stop(stop_id="S6", stop_name="Wrong Way", stop_lat=s_lat, stop_lon=s_lon)
        # Bus travels West (270 deg)
        ev = {"S6": StopDirectionEvidence(bearing_deg=270.0, direction_source="SHAPE_POLYLINE", is_reliable=True)}

        results = StopSnapper(g).snap_stops([stop], ev)
        r = results[0]
        assert r.directional_compatibility == "INCOMPATIBLE"
        assert r.matching_status == "LOW_CONFIDENCE"

    def test_7_missing_gtfs_shape_evidence(self):
        """7. Missing shape evidence preserves match, marks direction UNKNOWN, and lowers confidence to MEDIUM."""
        u_lat, u_lon = self.BASE_LAT, self.BASE_LON
        v_lat, v_lon = _offset_latlon(u_lat, u_lon, east_m=100.0, north_m=0.0)
        g = _make_road_graph_segment(u_lat, u_lon, v_lat, v_lon, oneway=False)

        s_lat, s_lon = _offset_latlon(u_lat, u_lon, east_m=50.0, north_m=5.0)
        stop = Stop(stop_id="S7", stop_name="No Shape Stop", stop_lat=s_lat, stop_lon=s_lon)

        results = StopSnapper(g).snap_stops([stop], direction_evidence={})
        r = results[0]
        assert r.directional_compatibility == "UNKNOWN"
        assert r.direction_source == "UNAVAILABLE"
        assert r.matching_status == "MEDIUM_CONFIDENCE"

    def test_8_one_way_road_handling(self):
        """8. One-way road only indexes the single permitted direction."""
        u_lat, u_lon = self.BASE_LAT, self.BASE_LON
        v_lat, v_lon = _offset_latlon(u_lat, u_lon, east_m=0.0, north_m=100.0)  # Northbound (0 deg)
        g = _make_road_graph_segment(u_lat, u_lon, v_lat, v_lon, oneway=True)

        s_lat, s_lon = _offset_latlon(u_lat, u_lon, east_m=5.0, north_m=50.0)
        stop = Stop(stop_id="S8", stop_name="Northbound Oneway", stop_lat=s_lat, stop_lon=s_lon)
        ev = {"S8": StopDirectionEvidence(bearing_deg=0.0, direction_source="SHAPE_POLYLINE", is_reliable=True)}

        results = StopSnapper(g).snap_stops([stop], ev)
        r = results[0]
        assert r.candidate_count_within_max == 1
        assert r.oneway is True
        assert r.matching_status == "HIGH_CONFIDENCE"

    def test_9_bidirectional_road_handling(self):
        """9. Bidirectional road selects the directed edge matching the bus travel direction."""
        u_lat, u_lon = self.BASE_LAT, self.BASE_LON
        v_lat, v_lon = _offset_latlon(u_lat, u_lon, east_m=0.0, north_m=100.0)  # 1->2 is North (0), 2->1 is South (180)
        g = _make_road_graph_segment(u_lat, u_lon, v_lat, v_lon, oneway=False)

        s_lat, s_lon = _offset_latlon(u_lat, u_lon, east_m=-4.0, north_m=50.0)
        stop = Stop(stop_id="S9", stop_name="Southbound on 2-way", stop_lat=s_lat, stop_lon=s_lon)
        ev = {"S9": StopDirectionEvidence(bearing_deg=180.0, direction_source="SHAPE_POLYLINE", is_reliable=True)}

        results = StopSnapper(g).snap_stops([stop], ev)
        r = results[0]
        assert r.candidate_count_within_max == 2
        assert r.edge_u == 2 and r.edge_v == 1  # Southbound edge selected
        assert r.directional_compatibility == "COMPATIBLE"
        assert r.matching_status == "HIGH_CONFIDENCE"

    def test_10_divided_carriageway_ambiguity(self):
        """10. Divided carriageway (opposing parallel one-way roads) flags divided carriageway and picks compatible side."""
        u1_lat, u1_lon = self.BASE_LAT, self.BASE_LON
        v1_lat, v1_lon = _offset_latlon(u1_lat, u1_lon, east_m=100.0, north_m=0.0)
        g = _make_road_graph_segment(u1_lat, u1_lon, v1_lat, v1_lon, oneway=True, osm_way_id=501, u_id=1, v_id=2)

        # Opposing carriageway 12m north
        u2_lat, u2_lon = _offset_latlon(u1_lat, u1_lon, east_m=0.0, north_m=12.0)
        v2_lat, v2_lon = _offset_latlon(u1_lat, u1_lon, east_m=100.0, north_m=12.0)
        _make_road_graph_segment(v2_lat, v2_lon, u2_lat, u2_lon, oneway=True, osm_way_id=502, graph=g, u_id=3, v_id=4)

        s_lat, s_lon = _offset_latlon(u1_lat, u1_lon, east_m=50.0, north_m=2.0)
        stop = Stop(stop_id="S10", stop_name="Divided Arterial", stop_lat=s_lat, stop_lon=s_lon)
        ev = {"S10": StopDirectionEvidence(bearing_deg=90.0, direction_source="SHAPE_POLYLINE", is_reliable=True)}

        results = StopSnapper(g).snap_stops([stop], ev)
        r = results[0]
        assert r.is_divided_carriageway_near is True
        assert r.osm_way_id == 501
        assert r.matching_status == "HIGH_CONFIDENCE"

    def test_11_no_candidate_within_max_search_distance(self):
        """11. Stop beyond 100m is marked UNMATCHED and not forced onto road."""
        u_lat, u_lon = self.BASE_LAT, self.BASE_LON
        v_lat, v_lon = _offset_latlon(u_lat, u_lon, east_m=100.0, north_m=0.0)
        g = _make_road_graph_segment(u_lat, u_lon, v_lat, v_lon, oneway=True)

        # 150m north (> 100m max_distance_m)
        s_lat, s_lon = _offset_latlon(u_lat, u_lon, east_m=50.0, north_m=150.0)
        stop = Stop(stop_id="S11", stop_name="Distant Stop", stop_lat=s_lat, stop_lon=s_lon)

        results = StopSnapper(g).snap_stops([stop])
        r = results[0]
        assert r.matching_status == "UNMATCHED"
        assert r.osm_way_id is None
        assert r.edge_u is None
        assert r.candidate_count_within_max == 0

    def test_12_threshold_boundary_behaviour(self):
        """12. Distance thresholds: <=50m HIGH, 50-100m MEDIUM (with compatible heading), >100m UNMATCHED."""
        u_lat, u_lon = self.BASE_LAT, self.BASE_LON
        v_lat, v_lon = _offset_latlon(u_lat, u_lon, east_m=100.0, north_m=0.0)
        g = _make_road_graph_segment(u_lat, u_lon, v_lat, v_lon, oneway=True)

        s49_lat, s49_lon = _offset_latlon(u_lat, u_lon, east_m=50.0, north_m=49.0)
        s75_lat, s75_lon = _offset_latlon(u_lat, u_lon, east_m=50.0, north_m=75.0)
        s101_lat, s101_lon = _offset_latlon(u_lat, u_lon, east_m=50.0, north_m=101.0)

        stops = [
            Stop(stop_id="S49", stop_name="49m", stop_lat=s49_lat, stop_lon=s49_lon),
            Stop(stop_id="S75", stop_name="75m", stop_lat=s75_lat, stop_lon=s75_lon),
            Stop(stop_id="S101", stop_name="101m", stop_lat=s101_lat, stop_lon=s101_lon),
        ]
        ev = {
            sid: StopDirectionEvidence(bearing_deg=90.0, direction_source="SHAPE_POLYLINE", is_reliable=True)
            for sid in ("S49", "S75", "S101")
        }

        results = {r.stop_id: r for r in StopSnapper(g).snap_stops(stops, ev)}
        assert results["S49"].matching_status == "HIGH_CONFIDENCE"
        assert results["S75"].matching_status == "MEDIUM_CONFIDENCE"
        assert results["S101"].matching_status == "UNMATCHED"

    def test_13_projection_and_distance_correctness(self):
        """13. UTM Zone 43N forward/inverse projection and bearing math are accurate."""
        e, n = wgs84_to_utm43n(self.BASE_LAT, self.BASE_LON)
        lat_back, lon_back = utm43n_to_wgs84(e, n)
        assert abs(lat_back - self.BASE_LAT) < 1e-8
        assert abs(lon_back - self.BASE_LON) < 1e-8

        assert math.isclose(vector_to_bearing_deg(0.0, 10.0), 0.0, abs_tol=1e-6)
        assert math.isclose(vector_to_bearing_deg(10.0, 0.0), 90.0, abs_tol=1e-6)
        assert math.isclose(vector_to_bearing_deg(0.0, -10.0), 180.0, abs_tol=1e-6)
        assert math.isclose(vector_to_bearing_deg(-10.0, 0.0), 270.0, abs_tol=1e-6)
        assert math.isclose(angular_diff_deg(350.0, 10.0), 20.0, abs_tol=1e-6)

    def test_14_preservation_of_original_road_graph_topology(self):
        """14. Snapping never modifies or splits the original MultiDiGraph."""
        u_lat, u_lon = self.BASE_LAT, self.BASE_LON
        v_lat, v_lon = _offset_latlon(u_lat, u_lon, east_m=100.0, north_m=0.0)
        g = _make_road_graph_segment(u_lat, u_lon, v_lat, v_lon, oneway=True)

        orig_nodes = set(g.nodes())
        orig_edges = list(g.edges(keys=True, data=True))

        s_lat, s_lon = _offset_latlon(u_lat, u_lon, east_m=50.0, north_m=5.0)
        stop = Stop(stop_id="S14", stop_name="Non-destructive", stop_lat=s_lat, stop_lon=s_lon)
        StopSnapper(g).snap_stops([stop])

        assert set(g.nodes()) == orig_nodes
        assert list(g.edges(keys=True, data=True)) == orig_edges

    def test_15_one_output_record_per_retained_stop(self):
        """15. Output contains exactly one final record per input stop, even with multiple candidates."""
        u_lat, u_lon = self.BASE_LAT, self.BASE_LON
        v_lat, v_lon = _offset_latlon(u_lat, u_lon, east_m=100.0, north_m=0.0)
        g = _make_road_graph_segment(u_lat, u_lon, v_lat, v_lon, oneway=False, osm_way_id=701)
        _make_road_graph_segment(u_lat, u_lon, v_lat, v_lon, oneway=False, osm_way_id=702, graph=g, u_id=3, v_id=4)

        stops = [
            Stop(stop_id="A", stop_name="Stop A", stop_lat=u_lat, stop_lon=u_lon),
            Stop(stop_id="B", stop_name="Stop B", stop_lat=v_lat, stop_lon=v_lon),
        ]
        results = StopSnapper(g).snap_stops(stops)
        assert len(results) == 2
        assert [r.stop_id for r in results] == ["A", "B"]

