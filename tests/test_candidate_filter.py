"""Deterministic unit tests for corridor diversity assessment and filtering (Milestone 3, Task 3.5.4).

Covers all 16 required validation scenarios:
1. Identical paths
2. Paths differing only by parallel edge keys
3. Paths sharing the same OSM ways
4. Paths sharing a partial corridor
5. Paths with genuinely separate corridors
6. Different edge lengths
7. Overlap ratio calculation
8. Symmetric overlap calculation
9. Shortest candidate preserved
10. Duplicate candidate rejected
11. Insufficient distinct corridors
12. Fewer than K candidates returned
13. Deterministic filtering order
14. Unsupported restriction metadata preserved
15. Original candidates not mutated
16. Original road graph unchanged
"""

import copy
from typing import List, Tuple
import networkx as nx
import pytest

from routeranker.candidate_filter import (
    CandidateCorridorFilter,
    compute_pairwise_overlap,
)
from routeranker.config import CandidateFilterConfig
from routeranker.k_shortest_paths import KPathCandidate, YensKShortestPathFinder
from routeranker.road_router import RoutedEdgeSegment


def _make_candidate(
    cand_id: str,
    rank: int,
    edges_spec: List[Tuple[int, int, int, int, float]],
    shortest_dist: float = 1000.0,
    unsupported: List[int] = None,
    completeness: str = "COMPLETE_VIA_NODE",
    warnings: List[str] = None,
) -> KPathCandidate:
    """Build synthetic KPathCandidate from [(u, v, key, way_id, length_m), ...]."""
    edges = [
        RoutedEdgeSegment(
            source_node=u,
            target_node=v,
            edge_key=k,
            osm_way_id=wid,
            length_m=length,
            highway="primary",
            oneway=True,
            bus_accessible=True,
            access_rule="MAJOR_ARTERIAL",
            name=f"Way_{wid}",
        )
        for u, v, k, wid, length in edges_spec
    ]
    nodes = [edges[0].source_node] + [e.target_node for e in edges] if edges else []
    total_dist = round(sum(e.length_m for e in edges), 3)
    return KPathCandidate(
        candidate_id=cand_id,
        origin_id="ORIG",
        destination_id="DEST",
        rank=rank,
        ordered_nodes=nodes,
        ordered_edges=edges,
        osm_way_ids=[e.osm_way_id for e in edges if e.osm_way_id is not None],
        total_distance_m=total_dist,
        edge_count=len(edges),
        node_count=len(nodes),
        detour_ratio=round(total_dist / shortest_dist, 4) if shortest_dist > 0 else 1.0,
        algorithm="yens_k_shortest_loopless_paths",
        turn_restrictions_enforced=True,
        restriction_completeness_status=completeness,
        unsupported_restrictions_encountered=unsupported or [],
        warnings=warnings or [],
        runtime_ms=1.0,
        validity_status="VALID",
    )


class TestCandidateCorridorFilter:
    """Unit test suite for Task 3.5.4 corridor diversity and filtering."""

    def test_1_and_10_identical_paths_and_duplicate_rejected(self):
        """1 & 10: Identical paths have 1.0 overlap; duplicate candidate is rejected."""
        c1 = _make_candidate("C1", 1, [(1, 2, 0, 10, 500.0), (2, 3, 0, 11, 500.0)])
        c2 = _make_candidate("C2", 2, [(1, 2, 0, 10, 500.0), (2, 3, 0, 11, 500.0)])

        m = compute_pairwise_overlap(c1, c2)
        assert m.shared_distance_m == 1000.0
        assert m.symmetric_overlap_ratio == 1.0
        assert m.unique_distance_b_m == 0.0

        res = CandidateCorridorFilter().filter_candidates([c1, c2])
        assert res.candidates_retained_count == 1
        assert res.candidates_rejected_count == 1
        assert res.rejected_records[0].candidate_id == "C2"

    def test_2_paths_differing_only_by_parallel_edge_keys(self):
        """2. Parallel edge keys between same nodes (u, v) are recognized as 100% same physical corridor."""
        c1 = _make_candidate("C1", 1, [(1, 2, 0, 10, 500.0), (2, 3, 0, 11, 500.0)])
        c2 = _make_candidate("C2", 2, [(1, 2, 1, 99, 500.0), (2, 3, 0, 11, 500.0)])

        m = compute_pairwise_overlap(c1, c2, policy="UNDIRECTED_NODE_PAIR")
        assert m.symmetric_overlap_ratio == 1.0
        assert m.edge_overlap_ratio < 1.0  # Directed edge-key overlap differs, physical span is 1.0!

        res = CandidateCorridorFilter().filter_candidates([c1, c2])
        assert res.candidates_retained_count == 1

    def test_3_paths_sharing_same_osm_ways(self):
        """3. Two paths sharing same OSM ways and physical spans show 1.0 OSM way overlap."""
        c1 = _make_candidate("C1", 1, [(1, 2, 0, 10, 400.0), (2, 3, 0, 11, 600.0)])
        c2 = _make_candidate("C2", 2, [(1, 2, 0, 10, 400.0), (2, 4, 0, 11, 300.0), (4, 3, 0, 11, 350.0)])
        m = compute_pairwise_overlap(c1, c2)
        assert m.osm_way_overlap_ratio == 1.0
        assert m.shared_distance_m == 400.0

    def test_4_paths_sharing_partial_corridor(self):
        """4. Partial corridor sharing: trunk shared (400m), branch distinct (600m vs 700m)."""
        c1 = _make_candidate("C1", 1, [(1, 2, 0, 10, 400.0), (2, 3, 0, 11, 600.0)])
        c2 = _make_candidate("C2", 2, [(1, 2, 0, 10, 400.0), (2, 4, 0, 20, 350.0), (4, 3, 0, 21, 350.0)])

        m = compute_pairwise_overlap(c1, c2)
        assert m.shared_distance_m == 400.0
        assert m.unique_distance_b_m == 700.0
        # Jaccard: 400 / (1000 + 1100 - 400) = 400 / 1700 = 0.2353
        assert m.symmetric_overlap_ratio == pytest.approx(400.0 / 1700.0, abs=1e-4)

        res = CandidateCorridorFilter().filter_candidates([c1, c2])
        assert res.candidates_retained_count == 2

    def test_5_paths_with_genuinely_separate_corridors(self):
        """5. Completely disjoint physical corridors have 0.0 overlap and both are retained."""
        c1 = _make_candidate("C1", 1, [(1, 2, 0, 10, 500.0), (2, 5, 0, 11, 500.0)])
        c2 = _make_candidate("C2", 2, [(1, 3, 0, 20, 600.0), (3, 5, 0, 21, 600.0)])

        m = compute_pairwise_overlap(c1, c2)
        assert m.shared_distance_m == 0.0
        assert m.symmetric_overlap_ratio == 0.0
        assert m.osm_way_overlap_ratio == 0.0
        assert m.edge_overlap_ratio == 0.0

        res = CandidateCorridorFilter().filter_candidates([c1, c2])
        assert res.candidates_retained_count == 2

    def test_6_to_8_different_edge_lengths_and_overlap_ratios(self):
        """6, 7 & 8: Exact length-weighted shared %, symmetric Jaccard overlap, and distance diff."""
        c1 = _make_candidate("C1", 1, [(1, 2, 0, 10, 800.0), (2, 3, 0, 11, 200.0)])  # 1000m
        c2 = _make_candidate("C2", 2, [(1, 2, 0, 10, 800.0), (2, 4, 0, 12, 300.0), (4, 3, 0, 13, 300.0)])  # 1400m

        m = compute_pairwise_overlap(c1, c2)
        assert m.shared_distance_m == 800.0
        assert m.shared_pct_a == 0.8
        assert m.shared_pct_b == pytest.approx(800.0 / 1400.0, abs=1e-4)
        assert m.symmetric_overlap_ratio == pytest.approx(800.0 / 1600.0, abs=1e-4)  # 0.5
        assert m.distance_diff_m == 400.0
        assert m.detour_ratio_b_vs_a == 1.4

    def test_9_shortest_candidate_always_preserved(self):
        """9. Even with strict overlap thresholds, the shortest candidate is always preserved."""
        c1 = _make_candidate("C1", 1, [(1, 2, 0, 10, 1000.0)])
        c2 = _make_candidate("C2", 2, [(1, 2, 0, 10, 1000.0), (2, 3, 0, 11, 50.0)])
        cfg = CandidateFilterConfig(max_symmetric_overlap_ratio=0.1, min_unique_corridor_distance_m=500.0)
        res = CandidateCorridorFilter(cfg).filter_candidates([c2, c1])  # passed out of order
        assert res.retained_candidates[0].candidate_id == "C1"

    def test_11_and_12_insufficient_distinct_corridors_returns_fewer_than_k(self):
        """11 & 12: When 3 candidates share >70% corridor, only 1 is returned with clear warning."""
        c1 = _make_candidate("C1", 1, [(1, 2, 0, 10, 900.0), (2, 3, 0, 11, 100.0)])
        c2 = _make_candidate("C2", 2, [(1, 2, 0, 10, 900.0), (2, 4, 0, 12, 60.0), (4, 3, 0, 13, 60.0)])
        c3 = _make_candidate("C3", 3, [(1, 2, 0, 10, 900.0), (2, 5, 0, 14, 70.0), (5, 3, 0, 15, 70.0)])

        res = CandidateCorridorFilter().filter_candidates([c1, c2, c3])
        assert res.candidates_before_filtering == 3
        assert res.candidates_retained_count == 1
        assert res.candidates_rejected_count == 2
        assert len(res.warnings) > 0

    def test_13_deterministic_filtering_order(self):
        """13. Repeated runs on shuffled inputs produce identical deterministic order."""
        c1 = _make_candidate("C1", 1, [(1, 2, 0, 10, 500.0)])
        c2 = _make_candidate("C2", 2, [(1, 3, 0, 20, 600.0)])
        f = CandidateCorridorFilter()
        r1 = f.filter_candidates([c1, c2])
        r2 = f.filter_candidates([c2, c1])
        assert [c.candidate_id for c in r1.retained_candidates] == [c.candidate_id for c in r2.retained_candidates]

    def test_14_unsupported_restriction_metadata_preserved(self):
        """14. Unsupported via-way restriction IDs, completeness status, and warnings are never upgraded or dropped."""
        c1 = _make_candidate(
            "C1",
            1,
            [(1, 2, 0, 10, 500.0)],
            unsupported=[19506343, 21124828],
            completeness="VIA_NODE_ENFORCED_UNSUPPORTED_VIA_WAY_ENCOUNTERED",
            warnings=["Path traverses 2 unsupported via-way/conditional restriction(s): [19506343, 21124828]"],
        )
        res = CandidateCorridorFilter().filter_candidates([c1])
        ret = res.retained_candidates[0]
        assert ret.restriction_completeness_status == "VIA_NODE_ENFORCED_UNSUPPORTED_VIA_WAY_ENCOUNTERED"
        assert ret.unsupported_restrictions_encountered == [19506343, 21124828]
        assert len(ret.warnings) >= 1

    def test_15_original_candidates_not_mutated(self):
        """15. Input candidate list and candidate objects remain unmutated."""
        c1 = _make_candidate("C1", 1, [(1, 2, 0, 10, 500.0)])
        c2 = _make_candidate("C2", 2, [(1, 3, 0, 20, 600.0)])
        orig_cands = [c1, c2]
        snapshot = copy.deepcopy(orig_cands)

        CandidateCorridorFilter().filter_candidates(orig_cands)
        assert orig_cands == snapshot

    def test_16_original_road_graph_unchanged(self):
        """16. End-to-end Yen's + CandidateCorridorFilter leaves MultiDiGraph untouched."""
        g = nx.MultiDiGraph()
        g.add_node(1, lat=12.97, lon=77.57)
        g.add_node(2, lat=12.98, lon=77.58)
        g.add_node(3, lat=12.99, lon=77.59)
        g.add_edge(1, 2, length_m=500.0, osm_way_id=10, bus_accessible=True, oneway=True, highway="primary")
        g.add_edge(2, 3, length_m=500.0, osm_way_id=11, bus_accessible=True, oneway=True, highway="primary")
        orig_nodes = set(g.nodes())
        orig_edges = list(g.edges(keys=True, data=True))

        ksp_res = YensKShortestPathFinder(g).find_k_shortest_paths(1, 3)
        CandidateCorridorFilter().filter_candidates(ksp_res.candidates)

        assert set(g.nodes()) == orig_nodes
        assert list(g.edges(keys=True, data=True)) == orig_edges

