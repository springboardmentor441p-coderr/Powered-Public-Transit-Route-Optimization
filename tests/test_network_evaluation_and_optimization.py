"""Deterministic unit tests for Tasks 3.7 & 3.8 (Network Evaluation and Optimization Engine)."""

import copy
from pathlib import Path
import networkx as nx
import pytest

from routeranker.config import DiversePathConfig, TurnRestrictionConfig
from routeranker.network_evaluator import NetworkEvaluator, compute_graph_connectivity_metrics
from routeranker.network_optimizer import (
    ControlledNetworkOptimizer,
    RankingCriteria,
    ScenarioManager,
)
from routeranker.road_router import RoutingEndpoint
from routeranker.turn_restrictions import TurnRestrictionIndex, classify_restriction_relation


def _edge(g: nx.MultiDiGraph, u: int, v: int, wid: int, length_m: float = 100.0) -> int:
    if u not in g:
        g.add_node(u, lat=12.970 + u * 0.001, lon=77.570 + u * 0.001)
    if v not in g:
        g.add_node(v, lat=12.970 + v * 0.001, lon=77.570 + v * 0.001)
    return g.add_edge(u, v, length_m=length_m, highway="primary", osm_way_id=wid, oneway=True, bus_accessible=True)


class TestNetworkEvaluator:
    def test_empty_and_disconnected_networks(self):
        empty_g = nx.MultiDiGraph()
        m_empty = compute_graph_connectivity_metrics(empty_g)
        assert m_empty["nodes"] == 0
        assert m_empty["weakly_connected_components"] == 0

        disc_g = nx.MultiDiGraph()
        _edge(disc_g, 1, 2, 10, 100.0)
        _edge(disc_g, 3, 4, 11, 100.0)
        m_disc = compute_graph_connectivity_metrics(disc_g)
        assert m_disc["weakly_connected_components"] == 2
        assert m_disc["strongly_connected_components"] == 4

        rep = NetworkEvaluator().evaluate_from_records([])
        assert rep.service_and_coverage["scheduled_vehicle_kilometres_per_day"].value == 0.0
        assert rep.geometry_and_efficiency["route_length_distribution"].value["mean_km"] is None
        assert rep.geometry_and_efficiency["alternative_path_detour_ratios"].confidence_status == "UNAVAILABLE"

    def test_vkt_incomplete_and_rejected_route_handling(self):
        records = [
            {
                "pattern_id": "P_OK_1",
                "route_id": "R1",
                "is_complete_route": True,
                "reconstructed_distance_m": 5000.0,
                "trip_count": 10,
                "ordered_stop_ids": ["S1", "S2"],
                "ordered_edge_sequence": [[1, 2, 0, 10, 5000.0]],
                "shape_comparison": {"status": "COMPARED", "length_ratio": 1.05},
            },
            {
                "pattern_id": "P_OK_2",
                "route_id": "R2",
                "is_complete_route": True,
                "reconstructed_distance_m": 10000.0,
                "trip_count": 5,
                "ordered_stop_ids": ["S2", "S3"],
                "ordered_edge_sequence": [[1, 2, 0, 10, 5000.0], [2, 3, 0, 11, 5000.0]],
                "shape_comparison": {"status": "COMPARED", "length_ratio": 1.10},
            },
            {
                "pattern_id": "P_INC",
                "route_id": "R3",
                "is_complete_route": False,
                "reconstructed_distance_m": 99999.0,  # Must NOT enter VKT
                "trip_count": 100,
                "ordered_stop_ids": ["S4"],
                "ordered_edge_sequence": [],
                "shape_comparison": {"status": "INCOMPLETE_ROUTE_SKIPPED"},
            },
            {
                "pattern_id": "P_REJ",
                "route_id": "R4",
                "is_complete_route": True,
                "reconstructed_distance_m": 50000.0,  # Must NOT enter VKT when rejected
                "trip_count": 50,
                "ordered_stop_ids": ["S5"],
                "ordered_edge_sequence": [],
                "shape_comparison": {"status": "COMPARED", "length_ratio": 9.9},
            },
        ]
        qc = {"P_OK_1": "ACCEPT_FOR_NETWORK_EVALUATION", "P_OK_2": "ACCEPT_WITH_REVIEW_FLAG", "P_INC": "HOLD_FOR_REMEDIATION", "P_REJ": "REJECT_INVALID_SOURCE_DATA"}
        rep = NetworkEvaluator(benchmark_cpkm_inr=80.0).evaluate_from_records(
            records, qc_decisions=qc, baseline_metrics={"stops_urban": 4}
        )
        # VKT = 5km*10 + 10km*5 = 100.0 veh-km/day
        assert rep.service_and_coverage["scheduled_vehicle_kilometres_per_day"].value == 100.0
        assert rep.operational_indicators["aggregate_operating_cost_proxy"].value == 8000.0
        assert rep.network_structure["routes_with_incomplete_reconstruction"].value == 1
        assert rep.service_and_coverage["stop_coverage"].value == 75.0  # S1, S2, S3 out of 4
        assert rep.service_and_coverage["corridor_redundancy"].value == 50.0  # edge (1,2,0) shared of 2 distinct edges


class TestControlledOptimizerAndScenarios:
    def test_optimization_turn_restrictions_detour_overlap_and_scenarios(self, tmp_path: Path):
        g = nx.MultiDiGraph()
        # Baseline corridor: 1 -> 2 -> 3 -> 4 (300m, ways 10->20->30)
        _edge(g, 1, 2, 10, 100.0)
        _edge(g, 2, 3, 20, 100.0)
        _edge(g, 3, 4, 30, 100.0)
        # Disallowed shortcut 2->4 via way 99 banned by via-node restriction from way 10
        _edge(g, 2, 4, 99, 50.0)
        # Diverse legal alternative corridor: 1 -> 5 -> 6 -> 4 (420m, detour 1.40 <= 1.50, 0 overlap)
        _edge(g, 1, 5, 40, 140.0)
        _edge(g, 5, 6, 41, 140.0)
        _edge(g, 6, 4, 42, 140.0)

        r_ban = classify_restriction_relation(
            1, {"type": "restriction", "restriction": "no_left_turn"}, [("w", 10, "from"), ("n", 2, "via"), ("w", 99, "to")],
            TurnRestrictionConfig(enforce_via_way_restrictions=True),
        )
        t_idx = TurnRestrictionIndex([r_ban], config=TurnRestrictionConfig(enforce_via_way_restrictions=True))
        orig_nodes = set(g.nodes())
        orig_edges = list(g.edges(keys=True, data=True))

        opt = ControlledNetworkOptimizer(
            graph=g,
            turn_index=t_idx,
            diverse_config=DiversePathConfig(
                target_candidate_count=2,
                max_detour_ratio=1.5,
                max_symmetric_overlap_ratio=0.70,
                min_unique_corridor_distance_m=100.0,
                use_geodesic_astar=False,
            ),
            ranking_criteria=RankingCriteria(detour_weight=0.6, diversity_weight=0.4, max_detour_ratio=1.5),
        )
        res = opt.optimize_od_pair(
            "PAT_1", "R1", "100", RoutingEndpoint.from_graph_node(1), RoutingEndpoint.from_graph_node(4)
        )
        assert res.baseline_preserved is True
        assert res.baseline_distance_m == 300.0
        assert res.status == "ALTERNATIVES_FOUND"
        assert all(99 not in a.osm_way_ids for a in res.alternatives)
        assert any(a.detour_ratio == 1.4 and a.symmetric_overlap_with_baseline == 0.0 for a in res.alternatives)

        # Graph immutability
        assert set(g.nodes()) == orig_nodes
        assert list(g.edges(keys=True, data=True)) == orig_edges

        # Scenario creation, evaluation, persistence, and comparison
        mgr = ScenarioManager(storage_dir=tmp_path / "scenarios")
        s1 = mgr.create_scenario("Baseline_Test", ["PAT_1"], scenario_id="SCN_A")
        s2 = mgr.create_scenario("Alt_Corridor_Test", ["PAT_1"], scenario_id="SCN_B")
        mgr.evaluate_scenario(s1.scenario_id, [])
        eval_s2 = mgr.evaluate_scenario(s2.scenario_id, [res])
        assert eval_s2.status == "EVALUATED"
        assert eval_s2.changes_from_baseline["patterns_with_diverse_alternatives"] == 1
        assert eval_s2.changes_from_baseline["baseline_network_mutated"] is False

        cmp_ab = mgr.compare_scenarios("SCN_A", "SCN_B")
        assert cmp_ab["delta_patterns_with_alternatives"] == 1
        assert len(mgr.list_scenarios()) == 2
