"""Deterministic unit tests for DirectedRoadRouter (Milestone 3, Task 3.5.1).

Covers all 15 required routing foundation test cases:
1. Valid directed shortest path
2. One-way direction respected
3. Reverse travel rejected where no reverse edge exists
4. Bus-inaccessible edge rejected
5. Private-access edge rejected
6. Parallel edges handled correctly
7. Actual selected edge key preserved
8. Invalid edge length rejected
9. Missing endpoint handled explicitly
10. Non-routable terminal connector rejected
11. Ingress-only connector not treated as egress
12. Unreachable destination handled explicitly
13. Zero-length path when origin equals destination
14. Deterministic path result
15. Existing road graph remains unchanged
"""

import math
import networkx as nx
import pytest

from routeranker.config import RoadRouterConfig
from routeranker.road_router import (
    DirectedRoadRouter,
    RouteStatus,
    RoutingEndpoint,
)


def _add_road_edge(
    g: nx.MultiDiGraph,
    u: int,
    v: int,
    length_m: object = 100.0,
    highway: str = "primary",
    osm_way_id: int = 1001,
    oneway: bool = True,
    bus_accessible: bool = True,
    access: str = None,
    bus: str = None,
    service: str = None,
    name: str = "Test Road",
) -> int:
    """Helper to add a directed edge to a synthetic MultiDiGraph and return its key."""
    if u not in g:
        g.add_node(u, lat=12.97, lon=77.57)
    if v not in g:
        g.add_node(v, lat=12.98, lon=77.58)
    key = g.add_edge(
        u,
        v,
        length_m=length_m,
        highway=highway,
        osm_way_id=osm_way_id,
        oneway=oneway,
        bus_accessible=bus_accessible,
        access=access,
        bus=bus,
        service=service,
        name=name,
    )
    return key


class TestDirectedRoadRouter:
    """Unit test suite for DirectedRoadRouter."""

    def test_1_valid_directed_shortest_path(self):
        """1. Finds shortest feasible directed path over multiple hops."""
        g = nx.MultiDiGraph()
        # Path A: 1 -> 2 -> 4 (100 + 150 = 250m)
        _add_road_edge(g, 1, 2, length_m=100.0, osm_way_id=11)
        _add_road_edge(g, 2, 4, length_m=150.0, osm_way_id=12)
        # Path B: 1 -> 3 -> 4 (200 + 200 = 400m)
        _add_road_edge(g, 1, 3, length_m=200.0, osm_way_id=13)
        _add_road_edge(g, 3, 4, length_m=200.0, osm_way_id=14)

        res = DirectedRoadRouter(g).find_shortest_path(1, 4)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.ordered_nodes == [1, 2, 4]
        assert res.total_distance_m == 250.0
        assert res.edge_count == 2
        assert res.node_count == 3

    def test_2_and_3_one_way_respected_and_reverse_rejected(self):
        """2 & 3. One-way direction is respected; reverse travel without reverse edge is UNREACHABLE."""
        g = nx.MultiDiGraph()
        _add_road_edge(g, 1, 2, length_m=100.0, oneway=True)
        _add_road_edge(g, 2, 3, length_m=100.0, oneway=True)

        router = DirectedRoadRouter(g)
        fwd = router.find_shortest_path(1, 3)
        assert fwd.status == RouteStatus.SUCCESS.value
        assert fwd.total_distance_m == 200.0

        rev = router.find_shortest_path(3, 1)
        assert rev.status == RouteStatus.UNREACHABLE.value
        assert rev.ordered_nodes == []
        assert rev.ordered_edges == []

    def test_4_bus_inaccessible_edge_rejected(self):
        """4. Shortest geometric path is rejected if bus_accessible=False or bus=no; takes longer eligible detour."""
        g = nx.MultiDiGraph()
        # Direct 1 -> 2 has bus_accessible=False
        _add_road_edge(g, 1, 2, length_m=50.0, bus_accessible=False, highway="service")
        # Direct 1 -> 2 via another edge with explicit bus=no
        _add_road_edge(g, 1, 2, length_m=60.0, bus_accessible=True, bus="no")
        # Detour 1 -> 3 -> 2 is bus-accessible
        _add_road_edge(g, 1, 3, length_m=120.0, bus_accessible=True)
        _add_road_edge(g, 3, 2, length_m=130.0, bus_accessible=True)

        res = DirectedRoadRouter(g).find_shortest_path(1, 2)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.ordered_nodes == [1, 3, 2]
        assert res.total_distance_m == 250.0

    def test_5_private_access_edge_rejected(self):
        """5. Private-access edge (access=private) without bus=yes is rejected."""
        g = nx.MultiDiGraph()
        _add_road_edge(g, 1, 2, length_m=50.0, bus_accessible=True, access="private")

        res = DirectedRoadRouter(g).find_shortest_path(1, 2)
        assert res.status == RouteStatus.UNREACHABLE.value

    def test_6_and_7_parallel_edges_and_exact_edge_key_preserved(self):
        """6 & 7. Parallel edges in MultiDiGraph: selects eligible shorter edge and preserves exact key."""
        g = nx.MultiDiGraph()
        # Key 0: longer (300m)
        k0 = _add_road_edge(g, 1, 2, length_m=300.0, osm_way_id=500, highway="primary")
        # Key 1: shortest (100m), but bus_accessible=False -> must NOT be picked
        k1 = _add_road_edge(g, 1, 2, length_m=100.0, osm_way_id=501, bus_accessible=False)
        # Key 2: eligible shorter (180m) flyover -> MUST be picked
        k2 = _add_road_edge(g, 1, 2, length_m=180.0, osm_way_id=502, highway="trunk")

        res = DirectedRoadRouter(g).find_shortest_path(1, 2)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.total_distance_m == 180.0
        assert len(res.ordered_edges) == 1
        assert res.ordered_edges[0].edge_key == k2
        assert res.ordered_edges[0].osm_way_id == 502

    def test_8_invalid_edge_length_rejected(self):
        """8. Edges with missing, NaN, inf, zero, or negative lengths are rejected safely."""
        g = nx.MultiDiGraph()
        _add_road_edge(g, 1, 2, length_m=None)
        _add_road_edge(g, 1, 2, length_m=float("nan"))
        _add_road_edge(g, 1, 2, length_m=float("inf"))
        _add_road_edge(g, 1, 2, length_m=0.0)
        _add_road_edge(g, 1, 2, length_m=-5.0)

        res = DirectedRoadRouter(g).find_shortest_path(1, 2)
        assert res.status == RouteStatus.UNREACHABLE.value
        assert len(res.warnings) > 0

    def test_9_missing_endpoint_handled_explicitly(self):
        """9. Missing origin or destination node returns explicit ORIGIN_NOT_FOUND / DESTINATION_NOT_FOUND."""
        g = nx.MultiDiGraph()
        _add_road_edge(g, 1, 2, length_m=100.0)
        router = DirectedRoadRouter(g)

        res_orig = router.find_shortest_path(999, 2)
        assert res_orig.status == RouteStatus.ORIGIN_NOT_FOUND.value

        res_dest = router.find_shortest_path(1, 888)
        assert res_dest.status == RouteStatus.DESTINATION_NOT_FOUND.value

    def test_10_non_routable_terminal_connector_rejected(self):
        """10. POTENTIAL_ACCESS / UNKNOWN_ACCESS / NO_ACCESS_EVIDENCE connectors are rejected."""
        g = nx.MultiDiGraph()
        _add_road_edge(g, 1, 2, length_m=100.0)
        router = DirectedRoadRouter(g)

        ep_valid = RoutingEndpoint.from_graph_node(1)
        ep_potential = RoutingEndpoint(
            endpoint_id="20921_PF14",
            kind="TERMINAL_CONNECTOR",
            node_id=2,
            routable=False,
            access_classification="POTENTIAL_ACCESS",
        )

        res = router.find_shortest_path(ep_valid, ep_potential)
        assert res.status == RouteStatus.NON_ROUTABLE_CONNECTOR.value

    def test_11_ingress_only_connector_not_treated_as_egress(self):
        """11. Ingress-only connector succeeds as destination, but is rejected as origin."""
        g = nx.MultiDiGraph()
        _add_road_edge(g, 1, 2, length_m=100.0, oneway=True)
        router = DirectedRoadRouter(g)

        ep_origin_pub = RoutingEndpoint.from_graph_node(1)
        ep_ingress_only = RoutingEndpoint(
            endpoint_id="TERM_IN",
            kind="TERMINAL_CONNECTOR",
            node_id=2,
            routable=True,
            access_classification="VERIFIED_INTERNAL_ROAD",
            allows_egress=False,
            allows_ingress=True,
        )

        # Arriving at ingress-only terminal succeeds
        res_in = router.find_shortest_path(ep_origin_pub, ep_ingress_only)
        assert res_in.status == RouteStatus.SUCCESS.value

        # Departing from ingress-only terminal is rejected
        res_out = router.find_shortest_path(ep_ingress_only, ep_origin_pub)
        assert res_out.status == RouteStatus.EGRESS_NOT_PERMITTED.value

    def test_12_unreachable_destination_handled_explicitly(self):
        """12. Disconnected graph components return explicit UNREACHABLE status."""
        g = nx.MultiDiGraph()
        _add_road_edge(g, 1, 2, length_m=100.0)
        _add_road_edge(g, 10, 11, length_m=100.0)

        res = DirectedRoadRouter(g).find_shortest_path(1, 11)
        assert res.status == RouteStatus.UNREACHABLE.value
        assert res.failure_reason is not None

    def test_13_zero_length_path_when_origin_equals_destination(self):
        """13. Same origin and destination node returns SUCCESS with 0.0m and 0 edges."""
        g = nx.MultiDiGraph()
        _add_road_edge(g, 1, 2, length_m=100.0)

        res = DirectedRoadRouter(g).find_shortest_path(1, 1)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.total_distance_m == 0.0
        assert res.edge_count == 0
        assert res.node_count == 1
        assert res.ordered_nodes == [1]

    def test_14_deterministic_path_result(self):
        """14. Equal-length parallel edges always resolve deterministically to lowest edge key."""
        g = nx.MultiDiGraph()
        k0 = _add_road_edge(g, 1, 2, length_m=100.0, osm_way_id=800)
        k1 = _add_road_edge(g, 1, 2, length_m=100.0, osm_way_id=801)
        router = DirectedRoadRouter(g)

        r1 = router.find_shortest_path(1, 2)
        r2 = router.find_shortest_path(1, 2)
        assert r1.ordered_edges == r2.ordered_edges
        assert r1.ordered_edges[0].edge_key == min(k0, k1)

    def test_15_existing_road_graph_remains_unchanged(self):
        """15. Routing queries never mutate the underlying MultiDiGraph."""
        g = nx.MultiDiGraph()
        _add_road_edge(g, 1, 2, length_m=100.0)
        _add_road_edge(g, 2, 3, length_m=150.0)
        orig_nodes = set(g.nodes())
        orig_edges = list(g.edges(keys=True, data=True))

        DirectedRoadRouter(g).find_shortest_path(1, 3)

        assert set(g.nodes()) == orig_nodes
        assert list(g.edges(keys=True, data=True)) == orig_edges

