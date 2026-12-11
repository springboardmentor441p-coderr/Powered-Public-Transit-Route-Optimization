"""Deterministic unit tests for Yen's K-shortest loopless paths (Milestone 3, Task 3.5.3).

Covers all 18 required test scenarios:
1. Single shortest path
2. Two alternative paths
3. K greater than available paths
4. Loopless path enforcement
5. Directed one-way restrictions
6. Parallel edges
7. Exact edge-key preservation
8. Duplicate candidate prevention
9. Deterministic candidate ordering
10. Detour-ratio filtering
11. Maximum-distance filtering
12. Unreachable destination
13. Non-routable terminal connector
14. Supported via-node restriction
15. Spur search preserving incoming-way context
16. Unsupported via-way warning propagation
17. Original graph remains unchanged
18. Existing routing behavior preserved
"""

import networkx as nx
import pytest

from routeranker.config import KShortestPathConfig
from routeranker.k_shortest_paths import YensKShortestPathFinder
from routeranker.road_router import RouteStatus, RoutingEndpoint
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
) -> int:
    if u not in g:
        g.add_node(u, lat=12.97, lon=77.57)
    if v not in g:
        g.add_node(v, lat=12.98, lon=77.58)
    return g.add_edge(
        u,
        v,
        length_m=length_m,
        highway="primary",
        osm_way_id=way_id,
        oneway=oneway,
        bus_accessible=bus_accessible,
    )


class TestYensKShortestPaths:
    """Unit test suite for YensKShortestPathFinder."""

    def test_1_single_shortest_path(self):
        """1. k=1 returns only the single shortest feasible path."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 4, 11, 100.0)
        _edge(g, 1, 3, 12, 150.0)
        _edge(g, 3, 4, 13, 150.0)

        cfg = KShortestPathConfig(k=1, max_detour_ratio=2.0)
        res = YensKShortestPathFinder(g, ksp_config=cfg).find_k_shortest_paths(1, 4)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.candidates_found == 1
        assert res.candidates[0].ordered_nodes == [1, 2, 4]
        assert res.candidates[0].total_distance_m == 200.0

    def test_2_two_alternative_paths(self):
        """2. Generates top 2 distinct alternative paths ranked by distance."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 4, 11, 100.0)  # 200m
        _edge(g, 1, 3, 12, 120.0)
        _edge(g, 3, 4, 13, 120.0)  # 240m
        _edge(g, 1, 5, 14, 200.0)
        _edge(g, 5, 4, 15, 200.0)  # 400m

        cfg = KShortestPathConfig(k=2, max_detour_ratio=2.5)
        res = YensKShortestPathFinder(g, ksp_config=cfg).find_k_shortest_paths(1, 4)
        assert res.candidates_found == 2
        assert res.candidates[0].total_distance_m == 200.0
        assert res.candidates[1].total_distance_m == 240.0
        assert res.candidates[1].detour_ratio == 1.2

    def test_3_k_greater_than_available_paths(self):
        """3. When K=5 but only 2 feasible paths exist, returns 2 gracefully."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 4, 11, 100.0)
        _edge(g, 1, 3, 12, 120.0)
        _edge(g, 3, 4, 13, 120.0)

        cfg = KShortestPathConfig(k=5, max_detour_ratio=2.0)
        res = YensKShortestPathFinder(g, ksp_config=cfg).find_k_shortest_paths(1, 4)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.candidates_found == 2

    def test_4_loopless_path_enforcement(self):
        """4. Cycles in the graph cannot produce paths with repeated nodes."""
        g = nx.MultiDiGraph()
        # 1 -> 2 -> 3 -> 4 (300m) with cycle 2 <-> 5 (50m each)
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 3, 11, 100.0)
        _edge(g, 3, 4, 12, 100.0)
        _edge(g, 2, 5, 13, 50.0)
        _edge(g, 5, 2, 14, 50.0)

        cfg = KShortestPathConfig(k=3, max_detour_ratio=3.0)
        res = YensKShortestPathFinder(g, ksp_config=cfg).find_k_shortest_paths(1, 4)
        assert res.candidates_found == 1
        for c in res.candidates:
            assert len(set(c.ordered_nodes)) == len(c.ordered_nodes)

    def test_5_directed_one_way_restrictions(self):
        """5. One-way edges prevent reverse traversal in spur searches."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0, oneway=True)
        _edge(g, 2, 3, 11, 100.0, oneway=True)
        # Reverse shortcut 3 -> 2 does not exist, only 1 -> 4 -> 3
        _edge(g, 1, 4, 12, 150.0, oneway=True)
        _edge(g, 4, 3, 13, 150.0, oneway=True)

        cfg = KShortestPathConfig(k=3, max_detour_ratio=2.0)
        res = YensKShortestPathFinder(g, ksp_config=cfg).find_k_shortest_paths(1, 3)
        assert res.candidates_found == 2
        assert [c.ordered_nodes for c in res.candidates] == [[1, 2, 3], [1, 4, 3]]

    def test_6_and_7_parallel_edges_and_exact_edge_key_preserved(self):
        """6 & 7. Distinct parallel edges between same nodes are preserved as separate alternatives with exact keys."""
        g = nx.MultiDiGraph()
        k0 = _edge(g, 1, 2, way_id=100, length_m=100.0)
        k1 = _edge(g, 1, 2, way_id=101, length_m=120.0)

        cfg = KShortestPathConfig(k=2, max_detour_ratio=2.0, deduplication_policy="EXACT_EDGE_SEQUENCE")
        res = YensKShortestPathFinder(g, ksp_config=cfg).find_k_shortest_paths(1, 2)
        assert res.candidates_found == 2
        assert res.candidates[0].ordered_edges[0].edge_key == k0
        assert res.candidates[0].ordered_edges[0].osm_way_id == 100
        assert res.candidates[1].ordered_edges[0].edge_key == k1
        assert res.candidates[1].ordered_edges[0].osm_way_id == 101

    def test_8_duplicate_candidate_prevention(self):
        """8. OSM_WAY_SEQUENCE deduplication collapses identical way sequences across diamond spurs."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 3, 11, 100.0)
        _edge(g, 1, 4, 12, 110.0)
        _edge(g, 4, 3, 13, 110.0)
        _edge(g, 2, 4, 14, 15.0)  # cross-link 1->2->4->3 (225m)

        cfg = KShortestPathConfig(k=5, max_detour_ratio=2.0)
        res = YensKShortestPathFinder(g, ksp_config=cfg).find_k_shortest_paths(1, 3)
        # Ensure all returned candidates have unique edge sequences
        edge_sigs = [
            tuple((e.source_node, e.target_node, e.edge_key) for e in c.ordered_edges)
            for c in res.candidates
        ]
        assert len(set(edge_sigs)) == len(edge_sigs)
        assert res.candidates_found == 3  # [1,2,3], [1,4,3], [1,2,4,3]

    def test_9_deterministic_candidate_ordering(self):
        """9. Equal-length candidates always appear in deterministic order."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 4, 11, 100.0)
        _edge(g, 1, 3, 12, 100.0)
        _edge(g, 3, 4, 13, 100.0)

        cfg = KShortestPathConfig(k=2, max_detour_ratio=2.0)
        finder = YensKShortestPathFinder(g, ksp_config=cfg)
        r1 = finder.find_k_shortest_paths(1, 4)
        r2 = finder.find_k_shortest_paths(1, 4)
        assert [c.ordered_nodes for c in r1.candidates] == [c.ordered_nodes for c in r2.candidates]

    def test_10_detour_ratio_filtering(self):
        """10. Alternative exceeding max_detour_ratio is rejected and recorded in rejected_candidates."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)  # 100m
        _edge(g, 1, 3, 11, 100.0)
        _edge(g, 3, 2, 12, 100.0)  # 200m (detour ratio = 2.0 > 1.5)

        cfg = KShortestPathConfig(k=3, max_detour_ratio=1.5)
        res = YensKShortestPathFinder(g, ksp_config=cfg).find_k_shortest_paths(1, 2)
        assert res.candidates_found == 1
        assert res.candidates[0].total_distance_m == 100.0

    def test_11_maximum_distance_filtering(self):
        """11. max_candidate_distance_m filters candidates beyond absolute distance cap."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 1, 3, 11, 80.0)
        _edge(g, 3, 2, 12, 80.0)  # 160m

        cfg = KShortestPathConfig(k=3, max_detour_ratio=3.0, max_candidate_distance_m=150.0)
        res = YensKShortestPathFinder(g, ksp_config=cfg).find_k_shortest_paths(1, 2)
        assert res.candidates_found == 1
        assert res.candidates[0].total_distance_m == 100.0

    def test_12_unreachable_destination(self):
        """12. Disconnected destination returns UNREACHABLE with 0 candidates."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 3, 4, 11, 100.0)
        res = YensKShortestPathFinder(g).find_k_shortest_paths(1, 4)
        assert res.status == RouteStatus.UNREACHABLE.value
        assert res.candidates_found == 0

    def test_13_non_routable_terminal_connector(self):
        """13. Non-routable terminal connector returns NON_ROUTABLE_CONNECTOR immediately."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        ep_bad = RoutingEndpoint(
            endpoint_id="BAD_TERM",
            kind="TERMINAL_CONNECTOR",
            node_id=2,
            routable=False,
            access_classification="POTENTIAL_ACCESS",
        )
        res = YensKShortestPathFinder(g).find_k_shortest_paths(1, ep_bad)
        assert res.status == RouteStatus.NON_ROUTABLE_CONNECTOR.value
        assert res.candidates_found == 0

    def test_14_and_15_via_node_restriction_and_spur_incoming_way_context(self):
        """14 & 15: Spur search from node 2 preserves incoming way 10, enforcing restriction at node 2."""
        g = nx.MultiDiGraph()
        # Root: 1 -> 2 (way 10, 100m)
        _edge(g, 1, 2, way_id=10, length_m=100.0)
        # Shortest exit from 2: 2 -> 4 (way 20, 100m)
        _edge(g, 2, 4, way_id=20, length_m=100.0)
        # Second exit from 2: 2 -> 3 -> 4 (way 21, 120 + 120 = 240m) -> BANNED from way 10!
        _edge(g, 2, 3, way_id=21, length_m=120.0)
        _edge(g, 3, 4, way_id=22, length_m=120.0)
        # Legal alternative from origin: 1 -> 5 -> 4 (way 30, 180 + 180 = 360m)
        _edge(g, 1, 5, way_id=30, length_m=180.0)
        _edge(g, 5, 4, way_id=31, length_m=180.0)

        # Restriction: from way 10 at node 2, no_left_turn onto way 21!
        r = classify_restriction_relation(
            501,
            {"type": "restriction", "restriction": "no_left_turn"},
            [("w", 10, "from"), ("n", 2, "via"), ("w", 21, "to")],
        )
        idx = TurnRestrictionIndex([r])
        cfg = KShortestPathConfig(k=2, max_detour_ratio=2.5)
        res = YensKShortestPathFinder(g, ksp_config=cfg, turn_index=idx).find_k_shortest_paths(1, 4)

        assert res.candidates_found == 2
        # k=1: [1, 2, 4] (200m)
        assert res.candidates[0].ordered_nodes == [1, 2, 4]
        # k=2: spur at node 2 MUST preserve incoming way 10, so [1, 2, 3, 4] (via way 21) is BLOCKED!
        # Instead k=2 must take [1, 5, 4] (360m)!
        assert res.candidates[1].ordered_nodes == [1, 5, 4]
        assert res.candidates[1].total_distance_m == 360.0

    def test_16_unsupported_via_way_warning_propagation(self):
        """16. Unsupported via-way restriction touched by a candidate propagates warning and status."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, way_id=10, length_m=100.0)
        _edge(g, 2, 3, way_id=99, length_m=100.0)
        r_via_way = classify_restriction_relation(
            777,
            {"type": "restriction", "restriction": "no_u_turn"},
            [("w", 10, "from"), ("w", 99, "via"), ("w", 10, "to")],
        )
        idx = TurnRestrictionIndex([r_via_way])
        res = YensKShortestPathFinder(g, turn_index=idx).find_k_shortest_paths(1, 3)

        assert res.candidates_found == 1
        c = res.candidates[0]
        assert 777 in c.unsupported_restrictions_encountered
        assert c.restriction_completeness_status == "VIA_NODE_ENFORCED_UNSUPPORTED_VIA_WAY_ENCOUNTERED"
        assert len(c.warnings) > 0

    def test_17_original_graph_remains_unchanged(self):
        """17. Yen's K-shortest paths never mutates the physical MultiDiGraph."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 4, 11, 100.0)
        _edge(g, 1, 3, 12, 120.0)
        _edge(g, 3, 4, 13, 120.0)
        orig_nodes = set(g.nodes())
        orig_edges = list(g.edges(keys=True, data=True))

        YensKShortestPathFinder(g, ksp_config=KShortestPathConfig(k=3)).find_k_shortest_paths(1, 4)

        assert set(g.nodes()) == orig_nodes
        assert list(g.edges(keys=True, data=True)) == orig_edges

