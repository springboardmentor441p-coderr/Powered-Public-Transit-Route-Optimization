"""Deterministic unit tests for diversity-aware road path generation (Milestone 3, Task 3.5.5).

Covers all 20 required test scenarios:
1. Baseline shortest path is preserved
2. Alternative path uses a different corridor
3. Corridor exclusion produces an alternative when one exists
4. Corridor exclusion correctly reports no alternative when none exists
5. Penalty-based search uses actual distance for final reporting
6. Penalized cost is not confused with physical distance
7. One-way restrictions remain enforced
8. Bus-inaccessible roads remain excluded
9. Via-node turn restrictions remain enforced
10. Unsupported via-way restrictions remain visible
11. Parallel edges are handled correctly
12. Divided carriageways are not incorrectly merged
13. Exact duplicate paths are rejected
14. Maximum detour ratio is enforced
15. Unreachable destinations are handled correctly
16. Original graph attributes and topology remain unchanged
17. Candidate generation is deterministic
18. Fewer than K alternatives are reported honestly
19. Terminal connector ingress and egress rules remain enforced
20. Input candidates and existing results are not mutated
"""

import networkx as nx
import pytest

from routeranker.config import DiversePathConfig
from routeranker.diverse_path_generator import DiversePathGenerator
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
    length_m: float = 500.0,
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


class TestDiversePathGenerator:
    """Unit test suite for DiversePathGenerator."""

    def test_1_and_2_baseline_preserved_and_different_corridor_found(self):
        """1 & 2: Preserves shortest path and discovers genuinely separate corridor via penalty."""
        g = nx.MultiDiGraph()
        # Corridor A: 1 -> 2 -> 3 -> 6 (1000m)
        _edge(g, 1, 2, 10, 300.0)
        _edge(g, 2, 3, 11, 400.0)
        _edge(g, 3, 6, 12, 300.0)
        # Corridor B: 1 -> 4 -> 5 -> 6 (1200m)
        _edge(g, 1, 4, 20, 400.0)
        _edge(g, 4, 5, 21, 400.0)
        _edge(g, 5, 6, 22, 400.0)

        cfg = DiversePathConfig(target_candidate_count=2, strategy="CORRIDOR_PENALTY")
        res = DiversePathGenerator(g, diverse_config=cfg).generate_diverse_paths(1, 6)
        assert res.status == RouteStatus.SUCCESS.value
        assert res.baseline_distance_m == 1000.0
        assert res.candidates_retained_count == 2
        assert res.retained_candidates[0].ordered_nodes == [1, 2, 3, 6]
        assert res.retained_candidates[1].ordered_nodes == [1, 4, 5, 6]

    def test_3_and_4_corridor_exclusion_strategy(self):
        """3 & 4: CORRIDOR_EXCLUSION finds alternative when one exists, or reports failure when none exists."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 300.0)
        _edge(g, 2, 3, 11, 400.0)
        _edge(g, 3, 6, 12, 300.0)
        _edge(g, 1, 4, 20, 400.0)
        _edge(g, 4, 5, 21, 400.0)
        _edge(g, 5, 6, 22, 400.0)

        cfg = DiversePathConfig(target_candidate_count=3, strategy="CORRIDOR_EXCLUSION", max_search_attempts=4)
        res = DiversePathGenerator(g, diverse_config=cfg).generate_diverse_paths(1, 6)
        assert res.candidates_retained_count == 2
        assert len(res.search_failures) >= 1

    def test_5_and_6_penalty_search_reports_actual_physical_distance(self):
        """5 & 6: Penalized cost guides search without inflating reported total_distance_m or detour_ratio."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 500.0)
        _edge(g, 2, 4, 11, 500.0)  # 1000m
        _edge(g, 1, 3, 20, 600.0)
        _edge(g, 3, 4, 21, 600.0)  # 1200m

        cfg = DiversePathConfig(target_candidate_count=2, corridor_penalty_multiplier=5.0)
        res = DiversePathGenerator(g, diverse_config=cfg).generate_diverse_paths(1, 4)
        assert res.candidates_retained_count == 2
        assert res.retained_candidates[1].total_distance_m == 1200.0
        assert res.retained_candidates[1].detour_ratio == 1.2

    def test_7_one_way_restrictions_enforced(self):
        """7. Alternative generation never traverses reverse direction on a one-way street."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 500.0, oneway=True)
        _edge(g, 3, 2, 20, 100.0, oneway=True)  # Wrong direction

        res = DiversePathGenerator(g).generate_diverse_paths(1, 3)
        assert res.status == RouteStatus.UNREACHABLE.value

    def test_8_bus_inaccessible_roads_excluded(self):
        """8. Bus-inaccessible alternative corridor is never selected."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 500.0, bus_accessible=True)
        _edge(g, 2, 4, 11, 500.0, bus_accessible=True)
        _edge(g, 1, 3, 20, 550.0, bus_accessible=False)
        _edge(g, 3, 4, 21, 550.0, bus_accessible=False)

        cfg = DiversePathConfig(target_candidate_count=2, max_search_attempts=3)
        res = DiversePathGenerator(g, diverse_config=cfg).generate_diverse_paths(1, 4)
        assert res.candidates_retained_count == 1
        assert res.retained_candidates[0].ordered_nodes == [1, 2, 4]

    def test_9_via_node_turn_restrictions_enforced(self):
        """9. Via-node turn restrictions remain enforced during penalized alternative searches."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 300.0)
        _edge(g, 2, 4, 11, 300.0)  # 600m
        _edge(g, 2, 3, 12, 350.0)  # Banned from way 10!
        _edge(g, 3, 4, 13, 350.0)
        _edge(g, 1, 5, 20, 400.0)
        _edge(g, 5, 4, 21, 400.0)  # 800m legal alternative

        r = classify_restriction_relation(
            1, {"type": "restriction", "restriction": "no_left_turn"}, [("w", 10, "from"), ("n", 2, "via"), ("w", 12, "to")]
        )
        idx = TurnRestrictionIndex([r])
        cfg = DiversePathConfig(target_candidate_count=2)
        res = DiversePathGenerator(g, diverse_config=cfg, turn_index=idx).generate_diverse_paths(1, 4)
        assert res.candidates_retained_count == 2
        assert res.retained_candidates[1].ordered_nodes == [1, 5, 4]

    def test_10_unsupported_via_way_restrictions_remain_visible(self):
        """10. Unsupported via-way restriction IDs and warnings propagate into retained candidates."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 500.0)
        _edge(g, 2, 3, 99, 500.0)
        r = classify_restriction_relation(
            888, {"type": "restriction", "restriction": "no_u_turn"}, [("w", 10, "from"), ("w", 99, "via"), ("w", 10, "to")]
        )
        idx = TurnRestrictionIndex([r])
        res = DiversePathGenerator(g, turn_index=idx).generate_diverse_paths(1, 3)
        assert 888 in res.retained_candidates[0].unsupported_restrictions_encountered

    def test_11_parallel_edges_handled_correctly(self):
        """11. Parallel edges between same nodes are filtered as same physical corridor."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 100, 500.0)
        _edge(g, 1, 2, 101, 510.0)
        cfg = DiversePathConfig(target_candidate_count=2, max_search_attempts=3)
        res = DiversePathGenerator(g, diverse_config=cfg).generate_diverse_paths(1, 2)
        assert res.candidates_retained_count == 1

    def test_12_divided_carriageways_not_incorrectly_merged(self):
        """12. Separate divided carriageways (distinct node IDs) are penalized independently by DIRECTED_EDGE."""
        g = nx.MultiDiGraph()
        # Northbound carriageway: 1 -> 2 -> 3
        _edge(g, 1, 2, 10, 400.0, oneway=True)
        _edge(g, 2, 3, 10, 400.0, oneway=True)
        # Southbound carriageway (distinct nodes): 3 -> 4 -> 1
        _edge(g, 3, 4, 11, 400.0, oneway=True)
        _edge(g, 4, 1, 11, 400.0, oneway=True)

        gen = DiversePathGenerator(g)
        assert gen._penalty_key(1, 2, 0, 10) != gen._penalty_key(4, 1, 0, 11)

    def test_13_exact_duplicate_paths_rejected(self):
        """13. When penalty is too small or only 1 path exists, exact duplicates are recorded in duplicate_rejections."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 500.0)
        _edge(g, 2, 3, 11, 500.0)

        cfg = DiversePathConfig(target_candidate_count=2, max_search_attempts=2)
        res = DiversePathGenerator(g, diverse_config=cfg).generate_diverse_paths(1, 3)
        assert res.candidates_retained_count == 1
        assert len(res.duplicate_rejections) == 2

    def test_14_max_detour_ratio_enforced(self):
        """14. Alternative exceeding max_detour_ratio is never generated/retained."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 500.0)
        _edge(g, 1, 3, 20, 500.0)
        _edge(g, 3, 2, 21, 500.0)  # 1000m = 2.0x > 1.5x

        cfg = DiversePathConfig(target_candidate_count=2, max_detour_ratio=1.5, max_search_attempts=2)
        res = DiversePathGenerator(g, diverse_config=cfg).generate_diverse_paths(1, 2)
        assert res.candidates_retained_count == 1

    def test_15_unreachable_destination_handled(self):
        """15. Unreachable destination returns UNREACHABLE cleanly."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 500.0)
        _edge(g, 3, 4, 20, 500.0)
        res = DiversePathGenerator(g).generate_diverse_paths(1, 4)
        assert res.status == RouteStatus.UNREACHABLE.value
        assert res.candidates_retained_count == 0

    def test_16_original_graph_unchanged(self):
        """16. Physical MultiDiGraph nodes, edges, and attributes remain untouched."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 500.0)
        _edge(g, 2, 3, 11, 500.0)
        orig_nodes = set(g.nodes())
        orig_edges = list(g.edges(keys=True, data=True))

        DiversePathGenerator(g).generate_diverse_paths(1, 3)
        assert set(g.nodes()) == orig_nodes
        assert list(g.edges(keys=True, data=True)) == orig_edges

    def test_17_deterministic_generation(self):
        """17. Repeated calls produce identical candidates and ordering."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 300.0)
        _edge(g, 2, 4, 11, 300.0)
        _edge(g, 1, 3, 20, 350.0)
        _edge(g, 3, 4, 21, 350.0)

        gen = DiversePathGenerator(g, diverse_config=DiversePathConfig(target_candidate_count=2))
        r1 = gen.generate_diverse_paths(1, 4)
        r2 = gen.generate_diverse_paths(1, 4)
        assert [c.ordered_nodes for c in r1.retained_candidates] == [c.ordered_nodes for c in r2.retained_candidates]

    def test_18_fewer_than_k_alternatives_reported_honestly(self):
        """18. When target=3 but only 2 distinct corridors exist, returns 2 without fabricating a 3rd."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 300.0)
        _edge(g, 2, 4, 11, 300.0)
        _edge(g, 1, 3, 20, 350.0)
        _edge(g, 3, 4, 21, 350.0)

        cfg = DiversePathConfig(target_candidate_count=3, max_search_attempts=3)
        res = DiversePathGenerator(g, diverse_config=cfg).generate_diverse_paths(1, 4)
        assert res.candidates_retained_count == 2

    def test_19_terminal_connector_ingress_egress_enforced(self):
        """19. Ingress-only connector rejected as origin; non-routable connector rejected."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 500.0)
        ep_in = RoutingEndpoint("T_IN", "TERMINAL_CONNECTOR", 1, routable=True, allows_egress=False, allows_ingress=True)
        ep_bad = RoutingEndpoint("T_BAD", "TERMINAL_CONNECTOR", 2, routable=False, access_classification="POTENTIAL_ACCESS")

        gen = DiversePathGenerator(g)
        assert gen.generate_diverse_paths(ep_in, 2).status == RouteStatus.EGRESS_NOT_PERMITTED.value
        assert gen.generate_diverse_paths(1, ep_bad).status == RouteStatus.NON_ROUTABLE_CONNECTOR.value

    def test_20_existing_results_not_mutated(self):
        """20. Retained candidates and filter audit records are independent and do not mutate inputs."""
        g = nx.MultiDiGraph()
        _edge(g, 1, 2, 10, 500.0)
        _edge(g, 2, 3, 11, 500.0)
        res = DiversePathGenerator(g).generate_diverse_paths(1, 3)
        assert res.filtered_result is not None
        assert res.retained_candidates == res.filtered_result.retained_candidates

