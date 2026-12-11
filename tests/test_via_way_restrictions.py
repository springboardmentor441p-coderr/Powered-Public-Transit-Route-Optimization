"""Deterministic unit tests for edge-aware via-way turn restriction engine (Milestone 3, Task 3.6.5)."""

import networkx as nx
import pytest

from routeranker.config import (
    DiversePathConfig,
    GTFSIntegrationConfig,
    KShortestPathConfig,
    TurnRestrictionConfig,
)
from routeranker.diverse_path_generator import DiversePathGenerator
from routeranker.gtfs_road_integrator import GTFSRoadIntegrator, StopEndpointResolver
from routeranker.k_shortest_paths import YensKShortestPathFinder
from routeranker.road_router import DirectedRoadRouter, RouteStatus
from routeranker.route_patterns import RoutePattern
from routeranker.turn_restrictions import (
    TurnRestrictionIndex,
    classify_restriction_relation,
)

_VW_CFG = TurnRestrictionConfig(enforce_via_way_restrictions=True)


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
        g.add_node(u, lat=12.970 + u * 0.001, lon=77.570 + u * 0.001)
    if v not in g:
        g.add_node(v, lat=12.970 + v * 0.001, lon=77.570 + v * 0.001)
    return g.add_edge(
        u,
        v,
        length_m=length_m,
        highway="primary",
        osm_way_id=way_id,
        oneway=oneway,
        bus_accessible=bus_accessible,
    )


def _vw_restr(rel_id: int, rtype: str, from_w: int, via_ws: list, to_w: int, extra_tags: dict = None):
    tags = {"type": "restriction", "restriction": rtype}
    if extra_tags:
        tags.update(extra_tags)
    members = [("w", from_w, "from")] + [("w", vw, "via") for vw in via_ws] + [("w", to_w, "to")]
    return classify_restriction_relation(rel_id, tags, members, config=_VW_CFG)


class TestViaWayValidationAndSemantics:
    def test_relation_validation_classifications(self):
        r_ok = _vw_restr(1, "no_u_turn", 10, [20, 30], 40)
        assert r_ok.is_supported is True
        assert r_ok.support_status == "SUPPORTED_VIA_WAY"

        r_mal = classify_restriction_relation(
            2, {"type": "restriction", "restriction": "no_u_turn"}, [("w", 10, "from"), ("w", 20, "via")], config=_VW_CFG
        )
        assert r_mal.support_status == "MALFORMED_RELATION"

        r_non_bus = _vw_restr(3, "no_right_turn", 10, [20], 30, extra_tags={"except": "bus"})
        assert r_non_bus.support_status == "NON_APPLICABLE_TO_BUS"
        assert r_non_bus.is_supported is True

        r_cond = classify_restriction_relation(
            4,
            {"type": "restriction", "restriction:conditional": "no_u_turn @ (08:00-20:00)"},
            [("w", 10, "from"), ("w", 20, "via"), ("w", 30, "to")],
            config=_VW_CFG,
        )
        assert r_cond.support_status == "CONDITIONALLY_APPLICABLE"
        assert r_cond.is_supported is False

        r_unk_type = _vw_restr(5, "no_heavy_vehicles", 10, [20], 30)
        assert r_unk_type.support_status == "UNSUPPORTED_VALID_RELATION"
        assert r_unk_type.is_supported is False

    def test_disconnected_and_missing_via_way_demoted_safely(self):
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 3, 4, 20, 100.0)  # Disconnected from node 2!
        _edge(g, 4, 5, 30, 100.0)

        r_disc = _vw_restr(10, "no_u_turn", 10, [20], 30)
        r_miss = _vw_restr(11, "no_u_turn", 10, [999], 30)
        idx = TurnRestrictionIndex([r_disc, r_miss], config=_VW_CFG)
        audit = idx.validate_against_graph(g)
        assert audit["demoted"] == 2
        assert idx.has_via_way_restrictions is False
        assert {r.support_status for r in idx.restrictions} == {"INSUFFICIENT_MEMBER_EVIDENCE"}

    def test_single_and_multi_via_way_no_restriction_and_detour(self):
        """1->2(W10)->3(W20)->4(W30)->5(W40) blocked by via-way [W20, W30]; forces detour 4->6(W50)->5(W51)."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 3, 20, 100.0)
        _edge(g, 3, 4, 30, 100.0)
        _edge(g, 4, 5, 40, 50.0)   # Prohibited final transition
        _edge(g, 4, 6, 50, 150.0)  # Legal detour
        _edge(g, 6, 5, 51, 150.0)

        idx = TurnRestrictionIndex([_vw_restr(100, "no_u_turn", 10, [20, 30], 40)], config=_VW_CFG)
        res = DirectedRoadRouter(g, turn_index=idx).find_shortest_path(1, 5)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.ordered_nodes == [1, 2, 3, 4, 6, 5]
        assert res.total_distance_m == 600.0
        assert res.blocked_transitions_count >= 1

        # Starting at node 2 (without W10) must NOT trigger the via-way ban!
        res_from_2 = DirectedRoadRouter(g, turn_index=idx).find_shortest_path(2, 5)
        assert res_from_2.ordered_nodes == [2, 3, 4, 5]
        assert res_from_2.total_distance_m == 250.0

    def test_single_via_way_only_restriction(self):
        """only_straight_on via W20 forces W10 -> W20 -> W40 even when W30 is shorter."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 3, 20, 100.0)
        _edge(g, 3, 4, 30, 50.0)   # Shorter but disallowed by only_*
        _edge(g, 3, 5, 40, 100.0)  # Mandatory
        _edge(g, 5, 4, 41, 100.0)

        idx = TurnRestrictionIndex([_vw_restr(101, "only_straight_on", 10, [20], 40)], config=_VW_CFG)
        res = DirectedRoadRouter(g, turn_index=idx).find_shortest_path(1, 4)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.ordered_nodes == [1, 2, 3, 5, 4]
        assert res.total_distance_m == 400.0

    def test_multiple_simultaneous_overlapping_via_way_restrictions(self):
        """R1 (W10->[W20,W30]->W40) and R2 (W20->[W30]->W50) overlap simultaneously on W20->W30."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 3, 20, 100.0)
        _edge(g, 3, 4, 30, 100.0)
        _edge(g, 4, 5, 40, 50.0)   # Banned by R1
        _edge(g, 4, 5, 50, 60.0)   # Banned by R2 (parallel edge with different way_id!)
        _edge(g, 4, 6, 60, 120.0)  # Only legal continuation
        _edge(g, 6, 5, 61, 120.0)

        idx = TurnRestrictionIndex(
            [
                _vw_restr(201, "no_u_turn", 10, [20, 30], 40),
                _vw_restr(202, "no_right_turn", 20, [30], 50),
            ],
            config=_VW_CFG,
        )
        res = DirectedRoadRouter(g, turn_index=idx).find_shortest_path(1, 5)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.ordered_nodes == [1, 2, 3, 4, 6, 5]
        assert res.total_distance_m == 540.0

    def test_split_osm_way_across_multiple_graph_edges_and_parallel_edges(self):
        """Via-way W20 split across 2 graph edges (2->3 and 3->4) still matches R: W10->[W20]->W30."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 3, 20, 50.0)
        _edge(g, 3, 4, 20, 50.0)   # Same via-way W20
        _edge(g, 4, 5, 30, 50.0)   # Prohibited
        _edge(g, 4, 5, 99, 200.0)  # Parallel legal edge on way 99

        idx = TurnRestrictionIndex([_vw_restr(301, "no_u_turn", 10, [20], 30)], config=_VW_CFG)
        res = DirectedRoadRouter(g, turn_index=idx).find_shortest_path(1, 5)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.ordered_nodes == [1, 2, 3, 4, 5]
        assert res.ordered_edges[-1].osm_way_id == 99
        assert res.total_distance_m == 400.0


class TestViaWayAlgorithmIntegration:
    def test_yens_k_shortest_spur_preserves_root_via_way_state(self):
        """Spur search starting at node 3 (after root 1->2(W10)->3(W20)) MUST enforce W10->W20->W30 ban."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 3, 20, 100.0)
        _edge(g, 3, 4, 30, 50.0)   # Banned after 1->2->3
        _edge(g, 3, 5, 40, 100.0)  # Shortest legal path: 1->2->3->5->4 (400m)
        _edge(g, 5, 4, 41, 100.0)
        _edge(g, 2, 6, 50, 180.0)  # Alternative path from spur node 2: 1->2->6->4 (460m)
        _edge(g, 6, 4, 51, 180.0)

        idx = TurnRestrictionIndex([_vw_restr(401, "no_u_turn", 10, [20], 30)], config=_VW_CFG)
        ksp = YensKShortestPathFinder(
            g,
            ksp_config=KShortestPathConfig(k=3, max_detour_ratio=2.0, use_geodesic_astar=True),
            turn_index=idx,
        ).find_k_shortest_paths(1, 4)

        assert ksp.candidates_found == 2  # 1->2->3->4 (250m) must NEVER appear as a spur candidate!
        assert [c.ordered_nodes for c in ksp.candidates] == [
            [1, 2, 3, 5, 4],
            [1, 2, 6, 4],
        ]

    def test_diverse_path_generator_and_gtfs_integrator_enforce_via_way(self):
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 3, 20, 100.0)
        _edge(g, 3, 4, 30, 50.0)   # Banned by via-way
        _edge(g, 3, 5, 40, 150.0)
        _edge(g, 5, 4, 41, 150.0)
        _edge(g, 2, 6, 50, 220.0)
        _edge(g, 6, 4, 51, 220.0)

        idx = TurnRestrictionIndex([_vw_restr(501, "no_u_turn", 10, [20], 30)], config=_VW_CFG)
        div = DiversePathGenerator(
            g,
            diverse_config=DiversePathConfig(target_candidate_count=2, max_detour_ratio=2.0, use_geodesic_astar=True),
            turn_index=idx,
        ).generate_diverse_paths(1, 4)
        assert div.candidates_retained_count >= 1
        for cand in div.retained_candidates:
            assert cand.ordered_nodes != [1, 2, 3, 4]

        snaps = {
            "S1": {
                "stop_id": "S1", "stop_name": "S1", "matching_status": "HIGH_CONFIDENCE",
                "edge_u": "1", "edge_v": "2", "edge_t_param": "0.0",
                "directional_compatibility": "COMPATIBLE", "snap_distance_m": "2.0", "confidence_reason": "OK",
            },
            "S2": {
                "stop_id": "S2", "stop_name": "S2", "matching_status": "HIGH_CONFIDENCE",
                "edge_u": "5", "edge_v": "4", "edge_t_param": "1.0",
                "directional_compatibility": "COMPATIBLE", "snap_distance_m": "2.0", "confidence_reason": "OK",
            },
        }
        pat = RoutePattern("P_VW", "R1", "10", "VW", "0", ["S1", "S2"], [1, 2], ["T1"], [], 1, 2, False, "VALID")
        res = GTFSRoadIntegrator(
            g, StopEndpointResolver(snaps, {}, g), turn_index=idx, config=GTFSIntegrationConfig(generate_segment_alternatives=False)
        ).integrate_pattern(pat)
        assert res.is_complete_route is True
        assert res.total_road_distance_m == 500.0
        assert res.unsupported_restrictions_encountered == []

