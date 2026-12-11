"""Deterministic unit tests for Task 3.6.6 restriction-aware GTFS route revalidation."""

import json
from pathlib import Path
import networkx as nx
import pytest

from routeranker.batch_integrator import CheckpointCompatibilityError
from routeranker.config import (
    GTFSIntegrationConfig,
    NetworkQualityConfig,
    RevalidationConfig,
    TurnRestrictionConfig,
)
from routeranker.gtfs_road_integrator import GTFSRoadIntegrator, StopEndpointResolver
from routeranker.k_shortest_paths import YensKShortestPathFinder
from routeranker.revalidation import (
    RestrictionAwareRevalidator,
    validate_via_way_enforcement_stack,
)
from routeranker.route_patterns import RoutePattern
from routeranker.turn_restrictions import TurnRestrictionIndex, classify_restriction_relation

_VW_CFG = TurnRestrictionConfig(enforce_turn_restrictions=True, enforce_via_way_restrictions=True)


def _edge(g: nx.MultiDiGraph, u: int, v: int, wid: int, length_m: float = 100.0) -> int:
    if u not in g:
        g.add_node(u, lat=12.970 + u * 0.001, lon=77.570 + u * 0.001)
    if v not in g:
        g.add_node(v, lat=12.970 + v * 0.001, lon=77.570 + v * 0.001)
    return g.add_edge(u, v, length_m=length_m, highway="primary", osm_way_id=wid, oneway=True, bus_accessible=True)


def _snap(sid: str, u: int, v: int, t: float, status: str = "HIGH_CONFIDENCE") -> dict:
    return {
        "stop_id": sid,
        "stop_name": f"Stop_{sid}",
        "matching_status": status,
        "edge_u": str(u) if u is not None else "",
        "edge_v": str(v) if v is not None else "",
        "edge_t_param": str(t),
        "directional_compatibility": "COMPATIBLE" if status != "UNMATCHED" else "UNMATCHED",
        "snap_distance_m": "3.0",
        "confidence_reason": "Synthetic",
    }


def _pat(pid: str, stops: list, status: str = "VALID") -> RoutePattern:
    return RoutePattern(
        pattern_id=pid,
        route_id="R1",
        route_short_name="100",
        route_long_name="Test",
        direction_id="0",
        ordered_stop_ids=stops,
        ordered_stop_sequences=list(range(1, len(stops) + 1)),
        trip_ids=[f"T_{pid}"],
        shape_ids=["SHP1"],
        trip_count=1,
        stop_count=len(stops),
        has_repeated_stops=(status == "VALID_WITH_REPEATED_STOPS"),
        validation_status=status,
    )


def _build_fixture():
    g = nx.MultiDiGraph()
    _edge(g, 1, 2, 10, 100.0)
    _edge(g, 2, 3, 20, 100.0)
    _edge(g, 3, 4, 30, 50.0)   # Banned by via-way R1 (10 -> [20] -> 30)
    _edge(g, 3, 5, 40, 120.0)  # Legal detour
    _edge(g, 5, 4, 41, 120.0)
    _edge(g, 6, 7, 50, 100.0)  # Separate route 6->7->8->9 that becomes unreachable
    _edge(g, 7, 8, 60, 100.0)
    _edge(g, 8, 9, 70, 50.0)   # Banned by via-way R2 (50 -> [60] -> 70), no detour!

    r1 = classify_restriction_relation(1, {"type": "restriction", "restriction": "no_u_turn"}, [("w", 10, "from"), ("w", 20, "via"), ("w", 30, "to")], _VW_CFG)
    r2 = classify_restriction_relation(2, {"type": "restriction", "restriction": "no_u_turn"}, [("w", 50, "from"), ("w", 60, "via"), ("w", 70, "to")], _VW_CFG)
    r_unsup = classify_restriction_relation(3, {"type": "restriction", "restriction": "no_u_turn"}, [("w", 40, "from"), ("w", 999, "via"), ("w", 41, "to")], _VW_CFG)
    t_idx = TurnRestrictionIndex([r1, r2, r_unsup], config=_VW_CFG)
    t_idx.validate_against_graph(g)

    snaps = {
        "S1": _snap("S1", 1, 2, 0.0),
        "S4": _snap("S4", 5, 4, 1.0),
        "S6": _snap("S6", 6, 7, 0.0),
        "S9": _snap("S9", 8, 9, 1.0),
    }
    resolver = StopEndpointResolver(snaps, {}, g)
    patterns = [
        _pat("PAT_DETOUR", ["S1", "S4"]),
        _pat("PAT_UNREACH", ["S6", "S9"]),
        _pat("PAT_REP", ["S1", "S4", "S1"], status="VALID_WITH_REPEATED_STOPS"),
        _pat("PAT_INV", ["S1"], status="INVALID_INSUFFICIENT_STOPS"),
    ]
    shapes = {"SHP1": [(12.971, 77.571), (12.975, 77.575)]}
    return g, resolver, t_idx, patterns, shapes


class TestRevalidationConfigAndStack:
    def test_fail_fast_when_via_way_disabled(self):
        g, resolver, _, _, _ = _build_fixture()
        t_off = TurnRestrictionIndex([], config=TurnRestrictionConfig(enforce_via_way_restrictions=False))
        integrator = GTFSRoadIntegrator(g, resolver, turn_index=t_off, config=GTFSIntegrationConfig(generate_segment_alternatives=False))
        with pytest.raises(ValueError, match="enforce_via_way_restrictions must be True"):
            validate_via_way_enforcement_stack(t_off, integrator)

        with pytest.raises(ValueError, match="enforce_via_way_restrictions must be True"):
            RestrictionAwareRevalidator(g, resolver, turn_index=t_off)

    def test_propagation_through_all_components(self):
        g, resolver, t_idx, _, _ = _build_fixture()
        integrator = GTFSRoadIntegrator(g, resolver, turn_index=t_idx, config=GTFSIntegrationConfig(generate_segment_alternatives=False))
        ksp = YensKShortestPathFinder(g, turn_index=t_idx)
        validate_via_way_enforcement_stack(t_idx, integrator, ksp_finder=ksp, diverse_gen=integrator.diverse_gen)


class TestRevalidationEndToEnd:
    def test_checkpoint_resume_comparison_compliance_geometry_and_qc(self, tmp_path: Path):
        g, resolver, t_idx, patterns, shapes = _build_fixture()
        baseline_idx = {
            "PAT_DETOUR": {
                "topology_status": "COMPLETE_TOPOLOGY",
                "is_complete_route": True,
                "reconstructed_distance_m": 250.0,
                "total_road_edges": 3,
                "edge_sha256": "old_hash",
                "way_sha256": "old_way_hash",
            },
            "PAT_UNREACH": {
                "topology_status": "COMPLETE_TOPOLOGY",
                "is_complete_route": True,
                "reconstructed_distance_m": 250.0,
                "total_road_edges": 3,
                "edge_sha256": "old_hash_2",
                "way_sha256": "old_way_hash_2",
            },
        }
        hist_qc = {
            "PAT_DETOUR": {"geometry_quality_classification": "PASS", "quality_control_decision": "ACCEPT_FOR_NETWORK_EVALUATION"},
            "PAT_UNREACH": {"geometry_quality_classification": "PASS", "quality_control_decision": "ACCEPT_FOR_NETWORK_EVALUATION"},
        }

        # Batch 1 (size=1, max_batches=1 -> PAT_DETOUR)
        rcfg1 = RevalidationConfig(batch_size=1, output_dir=tmp_path, max_batches=1, resume=True)
        runner1 = RestrictionAwareRevalidator(
            g, resolver, t_idx, reval_config=rcfg1, dataset_fingerprint="DS1",
            baseline_index=baseline_idx, historical_qc_index=hist_qc,
        )
        s1 = runner1.run(patterns, shapes_map=shapes)
        assert s1["persisted_results_count"] == 1
        assert s1["pending_count"] == 1
        assert s1["is_revalidation_complete"] is False

        # Fingerprint mismatch check
        with pytest.raises(CheckpointCompatibilityError):
            RestrictionAwareRevalidator(
                g, resolver, t_idx, reval_config=rcfg1, dataset_fingerprint="DS_OTHER"
            ).run(patterns, shapes_map=shapes)

        # Resume Batch 2 (PAT_UNREACH)
        rcfg2 = RevalidationConfig(batch_size=1, output_dir=tmp_path, max_batches=None, resume=True)
        s2 = RestrictionAwareRevalidator(
            g, resolver, t_idx, reval_config=rcfg2, dataset_fingerprint="DS1",
            baseline_index=baseline_idx, historical_qc_index=hist_qc,
        ).run(patterns, shapes_map=shapes)
        assert s2["is_revalidation_complete"] is True
        assert s2["persisted_results_count"] == 2
        assert s2["last_run_stats"]["patterns_processed_this_run"] == 1
        assert s2["complete_routes_count"] == 1
        assert s2["incomplete_routes_count"] == 1
        assert s2["comparison_classification_counts"]["ROUTE_CHANGED_DUE_TO_RESTRICTIONS"] == 1
        assert s2["comparison_classification_counts"]["ROUTE_BECAME_INCOMPLETE"] == 1
        assert s2["restriction_compliance_counts"]["COMPLIANT_WITH_DOCUMENTED_LIMITATIONS"] == 1
        assert s2["restriction_compliance_counts"]["NOT_EVALUATED"] == 1
        assert s2["updated_qc_decision_counts"]["ACCEPT_WITH_REVIEW_FLAG"] == 1
        assert s2["updated_qc_decision_counts"]["HOLD_FOR_REMEDIATION"] == 1

        # Verify all 11 artifacts exist and incomplete geometry excluded from shape comparison
        for fname in (
            "batch_manifest.json", "batch_checkpoint.json", "pattern_revalidation_results.jsonl",
            "pattern_geometry.geojsonl", "route_comparison.jsonl", "restriction_compliance_audit.jsonl",
            "updated_pattern_quality_index.jsonl", "geometry_comparison_summary.json",
            "revalidation_summary.json", "failure_audit.json", "batch_progress.json",
        ):
            assert (tmp_path / fname).exists()

        geom_summ = json.loads((tmp_path / "geometry_comparison_summary.json").read_text(encoding="utf-8"))
        assert geom_summ["compared_patterns_count"] == 1
        assert geom_summ["shape_status_counts"]["INCOMPLETE_ROUTE_SKIPPED"] == 1

