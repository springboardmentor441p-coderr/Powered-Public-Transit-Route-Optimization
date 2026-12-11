"""Deterministic unit tests for turn-restriction-aware road routing (Milestone 3, Task 3.5.2).

Covers all 18 required scenarios:
1. no_left_turn
2. no_right_turn
3. no_straight_on
4. no_u_turn
5. only_left_turn
6. only_right_turn
7. only_straight_on
8. only_u_turn
9. Restriction with unrelated incoming way
10. Parallel edges with different OSM way IDs
11. One-way restriction interaction
12. Bus-specific restriction (restriction:bus and except=bus)
13. Unsupported via-way restriction
14. Malformed restriction relation
15. Multiple restrictions at one intersection
16. No restriction permits the normal shortest path
17. Graph remains unchanged
18. Existing Task 3.5.1 behavior remains correct
"""

import networkx as nx
import pytest

from routeranker.config import TurnRestrictionConfig
from routeranker.road_router import DirectedRoadRouter, RouteStatus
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
        bus_accessible=True,
    )


def _restr(
    rel_id: int,
    rtype: str,
    from_w: int,
    via_n: int,
    to_w: int,
    extra_tags: dict = None,
):
    tags = {"type": "restriction", "restriction": rtype}
    if extra_tags:
        tags.update(extra_tags)
    members = [("w", from_w, "from"), ("n", via_n, "via"), ("w", to_w, "to")]
    return classify_restriction_relation(rel_id, tags, members)


class TestTurnRestrictionRouting:
    """Unit test suite for Task 3.5.2 turn-restriction enforcement."""

    @pytest.mark.parametrize(
        "rtype",
        ["no_left_turn", "no_right_turn", "no_straight_on", "no_u_turn"],
    )
    def test_1_to_4_no_restrictions_block_direct_and_force_detour(self, rtype: str):
        """1-4: no_left_turn, no_right_turn, no_straight_on, no_u_turn block direct turn and take detour."""
        g = nx.MultiDiGraph()
        # Incoming way 10: 1 -> 2
        _edge(g, 1, 2, way_id=10, length_m=100.0)
        # Restricted direct movement way 20: 2 -> 3 (100m)
        _edge(g, 2, 3, way_id=20, length_m=100.0)
        # Alternative movement way 30: 2 -> 4 -> 3 (150 + 150 = 300m)
        _edge(g, 2, 4, way_id=30, length_m=150.0)
        _edge(g, 4, 3, way_id=31, length_m=150.0)

        idx = TurnRestrictionIndex([_restr(1, rtype, from_w=10, via_n=2, to_w=20)])
        res = DirectedRoadRouter(g, turn_index=idx).find_shortest_path(1, 3)

        assert res.status == RouteStatus.SUCCESS.value
        assert res.ordered_nodes == [1, 2, 4, 3]
        assert res.total_distance_m == 400.0
        assert res.turn_restrictions_enforced is True
        assert res.blocked_transitions_count >= 1

    @pytest.mark.parametrize(
        "rtype",
        ["only_left_turn", "only_right_turn", "only_straight_on", "only_u_turn"],
    )
    def test_5_to_8_only_restrictions_forbid_other_exits(self, rtype: str):
        """5-8: only_* restrictions permit specified to_way while prohibiting other exits from via node."""
        g = nx.MultiDiGraph()
        # Incoming way 10: 1 -> 2
        _edge(g, 1, 2, way_id=10, length_m=100.0)
        # Shorter direct exit way 20: 2 -> 5 (50m) - NOT the only_* target!
        _edge(g, 2, 5, way_id=20, length_m=50.0)
        # Mandatory exit way 30: 2 -> 4 -> 5 (120 + 120 = 240m)
        _edge(g, 2, 4, way_id=30, length_m=120.0)
        _edge(g, 4, 5, way_id=31, length_m=120.0)

        # Only way 30 is permitted from way 10 at node 2
        idx = TurnRestrictionIndex([_restr(2, rtype, from_w=10, via_n=2, to_w=30)])
        res = DirectedRoadRouter(g, turn_index=idx).find_shortest_path(1, 5)

        assert res.status == RouteStatus.SUCCESS.value
        assert res.ordered_nodes == [1, 2, 4, 5]
        assert res.total_distance_m == 340.0

    def test_9_unrelated_incoming_way_not_blocked(self):
        """9. Restriction from way 10 at node 2 does NOT block approaching node 2 via unrelated way 15."""
        g = nx.MultiDiGraph()
        # Two approaches to node 2: way 10 (1->2, 50m) and way 15 (1->6->2, 100+100=200m)
        _edge(g, 1, 2, way_id=10, length_m=50.0)
        _edge(g, 1, 6, way_id=15, length_m=100.0)
        _edge(g, 6, 2, way_id=15, length_m=100.0)
        # Only exit to 3 is way 20
        _edge(g, 2, 3, way_id=20, length_m=100.0)

        # Ban 10 -> node 2 -> 20
        idx = TurnRestrictionIndex([_restr(3, "no_right_turn", from_w=10, via_n=2, to_w=20)])
        res = DirectedRoadRouter(g, turn_index=idx).find_shortest_path(1, 3)

        assert res.status == RouteStatus.SUCCESS.value
        assert res.ordered_nodes == [1, 6, 2, 3]
        assert res.total_distance_m == 300.0

    def test_10_parallel_edges_with_different_osm_way_ids(self):
        """10. Parallel edges between same nodes with different way IDs preserve restriction semantics."""
        g = nx.MultiDiGraph()
        # Way 10 (50m) and Way 11 (80m) both connect 1 -> 2
        k0 = _edge(g, 1, 2, way_id=10, length_m=50.0)
        k1 = _edge(g, 1, 2, way_id=11, length_m=80.0)
        # Exit 2 -> 3 is way 20
        _edge(g, 2, 3, way_id=20, length_m=100.0)

        # Restrict way 10 -> node 2 -> way 20, while way 11 -> node 2 -> way 20 is legal!
        idx = TurnRestrictionIndex([_restr(4, "no_right_turn", from_w=10, via_n=2, to_w=20)])
        res = DirectedRoadRouter(g, turn_index=idx).find_shortest_path(1, 3)

        assert res.status == RouteStatus.SUCCESS.value
        assert res.ordered_edges[0].osm_way_id == 11
        assert res.ordered_edges[0].edge_key == k1
        assert res.total_distance_m == 180.0

    def test_11_one_way_restriction_interaction(self):
        """11. Combined one-way + turn restriction makes destination UNREACHABLE when no legal turn exists."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, way_id=10, length_m=100.0, oneway=True)
        _edge(g, 2, 3, way_id=20, length_m=100.0, oneway=True)

        idx = TurnRestrictionIndex([_restr(5, "no_straight_on", from_w=10, via_n=2, to_w=20)])
        res = DirectedRoadRouter(g, turn_index=idx).find_shortest_path(1, 3)

        assert res.status == RouteStatus.UNREACHABLE.value
        assert res.blocked_transitions_count >= 1

    def test_12_bus_specific_restriction_and_exemption(self):
        """12. except=bus exempts buses; restriction:bus enforces bus-specific prohibition."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, way_id=10, length_m=100.0)
        _edge(g, 2, 3, way_id=20, length_m=100.0)

        # Case A: except=bus -> buses ARE allowed through!
        r_exempt = _restr(6, "no_right_turn", 10, 2, 20, extra_tags={"except": "bus"})
        assert r_exempt.support_status == "EXEMPT_FOR_BUS"
        idx_exempt = TurnRestrictionIndex([r_exempt])
        res_ok = DirectedRoadRouter(g, turn_index=idx_exempt).find_shortest_path(1, 3)
        assert res_ok.status == RouteStatus.SUCCESS.value

        # Case B: restriction:bus=no_right_turn -> buses ARE blocked!
        r_bus_ban = classify_restriction_relation(
            7,
            {"type": "restriction", "restriction:bus": "no_right_turn"},
            [("w", 10, "from"), ("n", 2, "via"), ("w", 20, "to")],
        )
        assert r_bus_ban.applicable_mode == "bus"
        assert r_bus_ban.is_supported is True
        idx_ban = TurnRestrictionIndex([r_bus_ban])
        res_blocked = DirectedRoadRouter(g, turn_index=idx_ban).find_shortest_path(1, 3)
        assert res_blocked.status == RouteStatus.UNREACHABLE.value

    def test_13_unsupported_via_way_restriction(self):
        """13. Multi-segment via-way restriction is classified UNSUPPORTED_VIA_WAY and reported in warnings."""
        r_via_way = classify_restriction_relation(
            8,
            {"type": "restriction", "restriction": "no_u_turn"},
            [("w", 10, "from"), ("w", 99, "via"), ("w", 20, "to")],
        )
        assert r_via_way.is_supported is False
        assert r_via_way.support_status == "UNSUPPORTED_VIA_WAY"

        g = nx.MultiDiGraph()
        _edge(g, 1, 2, way_id=10, length_m=100.0)
        _edge(g, 2, 3, way_id=99, length_m=100.0)
        idx = TurnRestrictionIndex([r_via_way])

        res = DirectedRoadRouter(g, turn_index=idx).find_shortest_path(1, 3)
        assert res.status == RouteStatus.SUCCESS.value
        assert 8 in res.unsupported_restrictions_encountered
        assert len(res.warnings) > 0

    def test_14_malformed_restriction_relation(self):
        """14. Malformed relation (missing from/to) is classified MALFORMED_RELATION and does not crash."""
        r_mal = classify_restriction_relation(
            9,
            {"type": "restriction", "restriction": "no_right_turn"},
            [("n", 2, "via")],
        )
        assert r_mal.is_supported is False
        assert r_mal.support_status == "MALFORMED_RELATION"

    def test_15_multiple_restrictions_at_one_intersection(self):
        """15. Multiple restrictions at same via node & from_way are all enforced simultaneously."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, way_id=10, length_m=100.0)
        _edge(g, 2, 3, way_id=20, length_m=50.0)   # banned 1
        _edge(g, 2, 3, way_id=21, length_m=60.0)   # banned 2
        _edge(g, 2, 4, way_id=22, length_m=120.0)  # allowed
        _edge(g, 4, 3, way_id=23, length_m=120.0)

        idx = TurnRestrictionIndex([
            _restr(101, "no_left_turn", 10, 2, 20),
            _restr(102, "no_straight_on", 10, 2, 21),
        ])
        res = DirectedRoadRouter(g, turn_index=idx).find_shortest_path(1, 3)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.ordered_nodes == [1, 2, 4, 3]

    def test_16_no_restriction_permits_normal_shortest_path(self):
        """16. Empty TurnRestrictionIndex permits normal shortest path."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, way_id=10, length_m=100.0)
        _edge(g, 2, 3, way_id=20, length_m=100.0)
        idx = TurnRestrictionIndex([])

        res = DirectedRoadRouter(g, turn_index=idx).find_shortest_path(1, 3)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.total_distance_m == 200.0

    def test_17_graph_remains_unchanged(self):
        """17. Turn-aware routing never mutates the underlying MultiDiGraph."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, way_id=10, length_m=100.0)
        _edge(g, 2, 3, way_id=20, length_m=100.0)
        orig_nodes = set(g.nodes())
        orig_edges = list(g.edges(keys=True, data=True))

        idx = TurnRestrictionIndex([_restr(11, "no_right_turn", 10, 2, 20)])
        DirectedRoadRouter(g, turn_index=idx).find_shortest_path(1, 3)

        assert set(g.nodes()) == orig_nodes
        assert list(g.edges(keys=True, data=True)) == orig_edges

    def test_18_task_3_5_1_node_based_behavior_unchanged(self):
        """18. Without turn_index (Task 3.5.1 mode), turn_restrictions_enforced is False."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, way_id=10, length_m=100.0)
        _edge(g, 2, 3, way_id=20, length_m=100.0)

        res = DirectedRoadRouter(g).find_shortest_path(1, 3)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.turn_restrictions_enforced is False
        assert res.total_distance_m == 200.0

