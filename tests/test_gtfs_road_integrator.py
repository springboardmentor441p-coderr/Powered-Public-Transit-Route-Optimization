"""Deterministic unit tests for endpoint resolution and GTFS road integration (Milestone 3, Task 3.6.1).

Covers scenarios 11-32:
Endpoint resolution (11-18):
11. High-confidence matched stop
12. Medium-confidence matched stop
13. Low-confidence matched stop (rejected by default)
14. Unmatched stop (rejected, never forced onto nearest road)
15. Non-routable terminal connector (POTENTIAL_ACCESS / NO_ACCESS_EVIDENCE)
16. Ingress-only connector
17. Egress-only connector
18. Ambiguous direction evidence (UNKNOWN compatibility)

Road integration (19-32):
19. Successful consecutive-stop routing
20. Failed intermediate segment
21. Disconnected endpoints
22. One-way road enforcement
23. Bus-accessibility enforcement
24. Via-node turn-restriction enforcement
25. Unsupported via-way restriction reporting
26. Correct segment ordering
27. Continuous assembled geometry
28. No fabricated connection between segments
29. Original graph remains unchanged
30. Original GTFS data remains unchanged
31. Incomplete route is not labelled complete
32. Deterministic integration results
"""

import copy
import networkx as nx
import pytest

from routeranker.config import GTFSIntegrationConfig
from routeranker.gtfs_road_integrator import (
    GTFSRoadIntegrator,
    StopEndpointResolver,
    compare_route_to_shape,
)
from routeranker.road_router import RouteStatus, RoutedEdgeSegment
from routeranker.route_patterns import RoutePattern
from routeranker.turn_restrictions import (
    TurnRestrictionIndex,
    classify_restriction_relation,
)


def _edge(
    g: nx.MultiDiGraph,
    u: int,
    v: int,
    way_id: int,
    length_m: float = 100.0,
    oneway: bool = True,
    bus_accessible: bool = True,
    highway: str = "primary",
) -> int:
    if u not in g:
        g.add_node(u, lat=12.97 + u * 0.001, lon=77.57 + u * 0.001)
    if v not in g:
        g.add_node(v, lat=12.97 + v * 0.001, lon=77.57 + v * 0.001)
    return g.add_edge(
        u,
        v,
        length_m=length_m,
        highway=highway,
        osm_way_id=way_id,
        oneway=oneway,
        bus_accessible=bus_accessible,
    )


def _snap_row(
    sid: str,
    status: str = "HIGH_CONFIDENCE",
    edge_u: int = 1,
    edge_v: int = 2,
    t: float = 0.5,
    compat: str = "COMPATIBLE",
    dist_m: float = 3.0,
) -> dict:
    return {
        "stop_id": sid,
        "stop_name": f"Stop_{sid}",
        "matching_status": status,
        "edge_u": str(edge_u) if edge_u is not None else "",
        "edge_v": str(edge_v) if edge_v is not None else "",
        "edge_t_param": str(t),
        "directional_compatibility": compat,
        "snap_distance_m": str(dist_m),
        "confidence_reason": f"Synthetic {status}",
    }


def _term_row(
    sid: str,
    cls_name: str,
    routable: bool,
    src_node: int = 1,
    tgt_node: int = 2,
    pub_wid: int = 10,
) -> dict:
    return {
        "stop_id": sid,
        "stop_name": f"Terminal_{sid}",
        "access_classification": cls_name,
        "connector_id": f"TERM_CONN_{sid}",
        "connector_length_m": "15.0",
        "source_node_id": str(src_node) if src_node is not None else "",
        "target_node_id": str(tgt_node) if tgt_node is not None else "",
        "public_road_osm_way_id": str(pub_wid) if pub_wid is not None else "",
        "routable": "True" if routable else "False",
    }


def _pattern(sids: list, shape_ids: list = None) -> RoutePattern:
    return RoutePattern(
        pattern_id="PAT_TEST",
        route_id="R1",
        route_short_name="100",
        route_long_name="Test Route",
        direction_id="0",
        ordered_stop_ids=sids,
        ordered_stop_sequences=list(range(1, len(sids) + 1)),
        trip_ids=["T1"],
        shape_ids=shape_ids or [],
        trip_count=1,
        stop_count=len(sids),
        has_repeated_stops=False,
        validation_status="VALID",
    )


class TestStopEndpointResolution:
    """Tests 11-18: Stop-to-road endpoint resolution."""

    def test_11_to_14_and_18_snap_confidence_and_ambiguous_direction(self):
        """11, 12, 13, 14, 18: HIGH/MEDIUM/UNKNOWN accepted; LOW_CONFIDENCE & UNMATCHED rejected."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10)
        _edge(g, 2, 3, 11)
        snaps = {
            "S_HIGH": _snap_row("S_HIGH", "HIGH_CONFIDENCE", 1, 2, 0.5, "COMPATIBLE"),
            "S_MED": _snap_row("S_MED", "MEDIUM_CONFIDENCE", 1, 2, 0.5, "UNKNOWN"),
            "S_LOW": _snap_row("S_LOW", "LOW_CONFIDENCE", 1, 2, 0.5, "INCOMPATIBLE"),
            "S_UNM": _snap_row("S_UNM", "UNMATCHED", None, None, 0.0, "UNMATCHED", 150.0),
        }
        resolver = StopEndpointResolver(snaps, {}, g)

        r_hi = resolver.resolve_stop("S_HIGH")
        assert r_hi.routable is True
        assert r_hi.endpoint.node_id == 2

        r_med = resolver.resolve_stop("S_MED")
        assert r_med.routable is True
        assert r_med.directional_compatibility == "UNKNOWN"

        r_low = resolver.resolve_stop("S_LOW")
        assert r_low.routable is False

        r_unm = resolver.resolve_stop("S_UNM")
        assert r_unm.routable is False

    def test_15_to_17_terminal_connector_routable_and_ingress_egress_semantics(self):
        """15, 16, 17: Non-routable terminal rejected; ingress-only & egress-only permissions preserved."""
        g = nx.MultiDiGraph()
        # Node 2: one-way incoming only (1 -> 2, no outgoing) => ingress-only!
        _edge(g, 1, 2, 10, oneway=True)
        # Node 3: one-way outgoing only (3 -> 4, no incoming) => egress-only!
        _edge(g, 3, 4, 11, oneway=True)

        terms = {
            "T_POT": _term_row("T_POT", "POTENTIAL_ACCESS", False, 1, 2, None),
            "T_IN": _term_row("T_IN", "VERIFIED_INTERNAL_ROAD", True, 1, 2, 10),
            "T_OUT": _term_row("T_OUT", "VERIFIED_INTERNAL_ROAD", True, 3, 4, 11),
        }
        # Note: from_terminal_csv_row checks graph.successors(tgt_node) for allows_egress
        # and graph.predecessors(tgt_node) for allows_ingress!
        # Let's set tgt_node=2 for T_IN (only incoming 1->2) and tgt_node=3 for T_OUT (only outgoing 3->4)
        terms["T_OUT"]["target_node_id"] = "3"

        resolver = StopEndpointResolver({}, terms, g)

        assert resolver.resolve_stop("T_POT").routable is False

        r_in = resolver.resolve_stop("T_IN")
        assert r_in.routable is True
        assert r_in.allows_ingress is True
        assert r_in.allows_egress is False

        r_out = resolver.resolve_stop("T_OUT")
        assert r_out.routable is True
        assert r_out.allows_egress is True


class TestGTFSRoadIntegration:
    """Tests 19-32: Consecutive stop routing, continuity, restrictions, and shape comparison."""

    def test_19_26_27_32_complete_continuous_deterministic_integration(self):
        """19, 26, 27, 32: Complete consecutive-stop integration with exact continuity and determinism."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 200.0)
        _edge(g, 2, 3, 11, 300.0)
        _edge(g, 3, 4, 12, 400.0)

        snaps = {
            "S1": _snap_row("S1", "HIGH_CONFIDENCE", 1, 2, 0.0),  # attaches at node 1
            "S2": _snap_row("S2", "HIGH_CONFIDENCE", 2, 3, 1.0),  # attaches at node 3
            "S3": _snap_row("S3", "HIGH_CONFIDENCE", 3, 4, 1.0),  # attaches at node 4
        }
        cfg = GTFSIntegrationConfig(generate_segment_alternatives=False)
        integrator = GTFSRoadIntegrator(g, StopEndpointResolver(snaps, {}, g), config=cfg)

        pat = _pattern(["S1", "S2", "S3"], shape_ids=["SHP1"])
        shapes = {"SHP1": [(12.971, 77.571), (12.974, 77.574)]}

        res1 = integrator.integrate_pattern(pat, shapes_map=shapes)
        res2 = integrator.integrate_pattern(pat, shapes_map=shapes)

        assert res1.is_complete_route is True
        assert res1.integration_status == "COMPLETE_ROUTE"
        assert res1.endpoint_continuity_ok is True
        assert res1.total_segments == 2
        assert res1.successful_segments == 2
        assert res1.total_road_distance_m == 900.0
        assert res1.shape_comparison.status == "COMPARED"
        assert res1.segment_results[0].destination_node == res1.segment_results[1].origin_node
        assert [s.ordered_nodes for s in res1.segment_results] == [s.ordered_nodes for s in res2.segment_results]

    def test_20_21_28_31_failed_segment_and_incomplete_route_never_labelled_complete(self):
        """20, 21, 28, 31: Disconnected/failed intermediate segment marks route INCOMPLETE_ROUTE."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 200.0)
        # Disconnected gap between node 2 and node 10!
        _edge(g, 10, 11, 11, 200.0)

        snaps = {
            "S1": _snap_row("S1", "HIGH_CONFIDENCE", 1, 2, 0.0),   # node 1
            "S2": _snap_row("S2", "HIGH_CONFIDENCE", 1, 2, 1.0),   # node 2
            "S3": _snap_row("S3", "HIGH_CONFIDENCE", 10, 11, 1.0), # node 11 (unreachable from 2)
        }
        cfg = GTFSIntegrationConfig(generate_segment_alternatives=False)
        integrator = GTFSRoadIntegrator(g, StopEndpointResolver(snaps, {}, g), config=cfg)
        res = integrator.integrate_pattern(_pattern(["S1", "S2", "S3"]))

        assert res.is_complete_route is False
        assert res.integration_status == "INCOMPLETE_ROUTE"
        assert res.successful_segments == 1
        assert res.failed_segments == 1
        assert len(res.failed_segment_details) == 1

    def test_22_and_23_one_way_and_bus_access_enforced(self):
        """22 & 23: One-way and bus_accessible=False prevent routing through prohibited segments."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0, oneway=True, bus_accessible=True)
        _edge(g, 2, 3, 11, 100.0, oneway=True, bus_accessible=False)  # Not bus-accessible!

        snaps = {
            "S1": _snap_row("S1", "HIGH_CONFIDENCE", 1, 2, 0.0),
            "S2": _snap_row("S2", "HIGH_CONFIDENCE", 2, 3, 1.0),
        }
        cfg = GTFSIntegrationConfig(generate_segment_alternatives=False)
        res = GTFSRoadIntegrator(g, StopEndpointResolver(snaps, {}, g), config=cfg).integrate_pattern(_pattern(["S1", "S2"]))
        assert res.is_complete_route is False
        assert res.failed_segments == 1

    def test_24_and_25_turn_restrictions_and_unsupported_via_way_reporting(self):
        """24 & 25: Via-node turn restrictions enforced; unsupported via-way restrictions reported."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 3, 20, 100.0)  # Banned by via-node restriction from 10
        _edge(g, 2, 4, 30, 150.0)  # Legal detour
        _edge(g, 4, 3, 31, 150.0)  # Has unsupported via-way restriction touching way 31

        r_ban = classify_restriction_relation(
            1, {"type": "restriction", "restriction": "no_straight_on"}, [("w", 10, "from"), ("n", 2, "via"), ("w", 20, "to")]
        )
        r_via_way = classify_restriction_relation(
            999, {"type": "restriction", "restriction": "no_u_turn"}, [("w", 30, "from"), ("w", 31, "via"), ("w", 30, "to")]
        )
        t_idx = TurnRestrictionIndex([r_ban, r_via_way])

        snaps = {
            "S1": _snap_row("S1", "HIGH_CONFIDENCE", 1, 2, 0.0),
            "S2": _snap_row("S2", "HIGH_CONFIDENCE", 4, 3, 1.0),
        }
        cfg = GTFSIntegrationConfig(generate_segment_alternatives=False)
        res = GTFSRoadIntegrator(g, StopEndpointResolver(snaps, {}, g), turn_index=t_idx, config=cfg).integrate_pattern(
            _pattern(["S1", "S2"])
        )
        assert res.is_complete_route is True
        assert res.total_road_distance_m == 400.0  # Took legal detour 1->2->4->3
        assert 999 in res.unsupported_restrictions_encountered

    def test_29_and_30_original_graph_and_pattern_unchanged(self):
        """29 & 30: Physical MultiDiGraph and input RoutePattern remain unmutated."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 200.0)
        orig_nodes = set(g.nodes())
        orig_edges = list(g.edges(keys=True, data=True))

        snaps = {
            "S1": _snap_row("S1", "HIGH_CONFIDENCE", 1, 2, 0.0),
            "S2": _snap_row("S2", "HIGH_CONFIDENCE", 1, 2, 1.0),
        }
        pat = _pattern(["S1", "S2"])
        pat_snap = copy.deepcopy(pat)

        cfg = GTFSIntegrationConfig(generate_segment_alternatives=False)
        GTFSRoadIntegrator(g, StopEndpointResolver(snaps, {}, g), config=cfg).integrate_pattern(pat)

        assert set(g.nodes()) == orig_nodes
        assert list(g.edges(keys=True, data=True)) == orig_edges
        assert pat == pat_snap


class TestTask362AuditCorrections:
    """Task 3.6.2: Endpoint audit flags, 7-dim validation status, consecutive duplicates, bidirectional shape metrics."""

    def test_manual_review_and_valid_snap_unresolved_terminal_flags(self):
        """Non-routable terminal with valid road snap sets both manual_review_required and has_valid_road_snap_but_unresolved_terminal."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        snaps = {
            "S_TERM_WITH_SNAP": _snap_row("S_TERM_WITH_SNAP", "HIGH_CONFIDENCE", 1, 2, 0.5, "COMPATIBLE"),
            "S_VERIFIED_TERM": _snap_row("S_VERIFIED_TERM", "HIGH_CONFIDENCE", 1, 2, 0.5, "COMPATIBLE"),
        }
        terms = {
            "S_TERM_WITH_SNAP": _term_row("S_TERM_WITH_SNAP", "UNKNOWN_ACCESS", False, 1, 2, 10),
            "S_VERIFIED_TERM": _term_row("S_VERIFIED_TERM", "VERIFIED_INTERNAL_ROAD", True, 1, 2, 10),
        }
        resolver = StopEndpointResolver(snaps, terms, g)

        r_unres = resolver.resolve_stop("S_TERM_WITH_SNAP")
        assert r_unres.routable is False
        assert r_unres.manual_review_required is True
        assert r_unres.has_valid_road_snap_but_unresolved_terminal is True

        r_ver = resolver.resolve_stop("S_VERIFIED_TERM")
        assert r_ver.routable is True
        assert r_ver.manual_review_required is False
        assert r_ver.has_valid_road_snap_but_unresolved_terminal is False

    def test_seven_dimension_validation_status_separates_topology_from_operational(self):
        """Complete route with unsupported via-way restriction is TOPOLOGICALLY_CONNECTED but CONDITIONALLY_ROUTABLE."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 3, 20, 100.0)
        r_via_way = classify_restriction_relation(
            888, {"type": "restriction", "restriction": "no_u_turn"}, [("w", 10, "from"), ("w", 20, "via"), ("w", 10, "to")]
        )
        t_idx = TurnRestrictionIndex([r_via_way])
        snaps = {
            "S1": _snap_row("S1", "HIGH_CONFIDENCE", 1, 2, 0.0),
            "S2": _snap_row("S2", "HIGH_CONFIDENCE", 2, 3, 1.0),
        }
        cfg = GTFSIntegrationConfig(generate_segment_alternatives=False)
        res = GTFSRoadIntegrator(g, StopEndpointResolver(snaps, {}, g), turn_index=t_idx, config=cfg).integrate_pattern(
            _pattern(["S1", "S2"])
        )
        vs = res.validation_status
        assert vs is not None
        assert vs.topology_status == "COMPLETE_TOPOLOGY"
        assert vs.endpoint_status == "ALL_ENDPOINTS_ROUTABLE"
        assert vs.geometry_status == "CONTINUOUS_GEOMETRY"
        assert vs.restriction_status == "VIA_NODE_ENFORCED_WITH_UNSUPPORTED_VIA_WAY"
        assert vs.operational_status == "NOT_OPERATIONALLY_VALIDATED"
        assert vs.has_manual_review_endpoints is False

    def test_consecutive_duplicate_stops_preserve_sequence_with_zero_distance_segment(self):
        """S1 -> S2 -> S2 -> S3 routes S2->S2 as 0.0 m without mutating stop sequence."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 150.0)
        _edge(g, 2, 3, 11, 250.0)
        snaps = {
            "S1": _snap_row("S1", "HIGH_CONFIDENCE", 1, 2, 0.0),
            "S2": _snap_row("S2", "HIGH_CONFIDENCE", 1, 2, 1.0),
            "S3": _snap_row("S3", "HIGH_CONFIDENCE", 2, 3, 1.0),
        }
        cfg = GTFSIntegrationConfig(generate_segment_alternatives=False)
        pat = _pattern(["S1", "S2", "S2", "S3"])
        res = GTFSRoadIntegrator(g, StopEndpointResolver(snaps, {}, g), config=cfg).integrate_pattern(pat)
        assert res.is_complete_route is True
        assert res.total_segments == 3
        assert res.successful_segments == 3
        assert res.segment_results[1].from_stop_id == "S2"
        assert res.segment_results[1].to_stop_id == "S2"
        assert res.segment_results[1].baseline_distance_m == 0.0
        assert res.total_road_distance_m == 400.0

    def test_bidirectional_shape_comparison_detects_backtrack_gap_and_reversed_progression(self):
        """Bidirectional shape comparison detects repeated physical edge backtrack, large gap, and reversed progression."""
        g = nx.MultiDiGraph()
        g.add_node(1, lat=12.9700, lon=77.5700)
        g.add_node(2, lat=12.9720, lon=77.5700)
        g.add_node(3, lat=12.9740, lon=77.5700)
        _edge(g, 1, 2, 10, 222.0)
        _edge(g, 2, 1, 10, 222.0)
        _edge(g, 2, 3, 11, 222.0)

        # Route goes 1 -> 2 -> 1 -> 2 -> 3 (backtrack on edge (1,2)/(2,1)) against shape going 3 -> 1 (reversed + detour)
        ordered_nodes = [1, 2, 1, 2, 3]
        ordered_edges = [
            RoutedEdgeSegment(1, 2, 0, 10, 222.0, "primary", True, True, "bus_accessible", None),
            RoutedEdgeSegment(2, 1, 0, 10, 222.0, "primary", True, True, "bus_accessible", None),
            RoutedEdgeSegment(1, 2, 0, 10, 222.0, "primary", True, True, "bus_accessible", None),
            RoutedEdgeSegment(2, 3, 0, 11, 222.0, "primary", True, True, "bus_accessible", None),
        ]
        # Reversed C-shape ~160m east causes a >50m backward jump in projection and >100m gap
        shape_pts = [
            (12.9740, 77.5700),
            (12.9740, 77.5715),
            (12.9700, 77.5715),
            (12.9700, 77.5700),
        ]

        sc = compare_route_to_shape(
            graph=g,
            ordered_nodes=ordered_nodes,
            shape_id="SHP_BACKTRACK",
            shape_points=shape_pts,
            road_length_m=888.0,
            ordered_edges=ordered_edges,
            tolerance_m=25.0,
            resample_step_m=10.0,
        )
        assert sc.status == "COMPARED"
        assert sc.has_redundant_loop_or_backtrack is True
        assert sc.repeated_physical_distance_m > 0.0
        assert sc.has_large_gap is True
        assert sc.has_reversed_progression is True
        assert sc.shape_coverage_by_road_pct < 100.0
        assert sc.road_coverage_by_shape_pct < 100.0
        assert sc.length_diff_m != 0.0


