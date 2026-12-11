"""Deterministic unit tests for controlled, resumable batch integration (Milestone 3, Task 3.6.3).

Covers all 20 required test scenarios:
1. Deterministic pattern ordering
2. Correct VALID population selection
3. Exclusion of repeated-stop patterns
4. Exclusion of invalid patterns
5. Batch-size boundaries
6. Checkpoint creation
7. Checkpoint resume
8. Duplicate processing prevention
9. Failed-pattern persistence
10. Interrupted batch recovery
11. Configuration mismatch detection
12. Dataset fingerprint mismatch detection
13. Atomic output persistence
14. Partial output handling
15. Result schema validation
16. Memory-safe sequential execution
17. Route geometry persistence
18. No source-data mutation
19. No road-graph mutation
20. Preservation of all seven validation dimensions
"""

import copy
import json
from pathlib import Path
import networkx as nx
import pytest

from routeranker.batch_integrator import (
    BatchRouteIntegrator,
    CheckpointCompatibilityError,
    _sanitize_jsonl_against_checkpoint,
    select_batch_population,
)
from routeranker.config import BatchIntegrationConfig, GTFSIntegrationConfig
from routeranker.gtfs_road_integrator import StopEndpointResolver
from routeranker.route_patterns import RoutePattern


def _edge(g: nx.MultiDiGraph, u: int, v: int, wid: int, length_m: float = 100.0) -> int:
    if u not in g:
        g.add_node(u, lat=12.97 + u * 0.001, lon=77.57 + u * 0.001)
    if v not in g:
        g.add_node(v, lat=12.97 + v * 0.001, lon=77.57 + v * 0.001)
    return g.add_edge(
        u, v, length_m=length_m, highway="primary", osm_way_id=wid, oneway=True, bus_accessible=True
    )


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


def _pat(pid: str, stops: list, status: str = "VALID", dir_id: str = "0") -> RoutePattern:
    return RoutePattern(
        pattern_id=pid,
        route_id="R1",
        route_short_name="100",
        route_long_name="Test",
        direction_id=dir_id,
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
    _edge(g, 1, 2, 10, 150.0)
    _edge(g, 2, 3, 11, 200.0)
    _edge(g, 3, 4, 12, 250.0)
    snaps = {
        "S1": _snap("S1", 1, 2, 0.0),
        "S2": _snap("S2", 1, 2, 1.0),
        "S3": _snap("S3", 2, 3, 1.0),
        "S4": _snap("S4", 3, 4, 1.0),
        "S_UNM": _snap("S_UNM", None, None, 0.0, "UNMATCHED"),
    }
    patterns = [
        _pat("PAT_C", ["S1", "S2", "S3"]),
        _pat("PAT_A", ["S1", "S2"]),
        _pat("PAT_FAIL", ["S1", "S_UNM"]),
        _pat("PAT_B", ["S2", "S3", "S4"]),
        _pat("PAT_REP", ["S1", "S2", "S1"], status="VALID_WITH_REPEATED_STOPS"),
        _pat("PAT_INV", ["S1"], status="INVALID_INSUFFICIENT_STOPS"),
    ]
    shapes = {"SHP1": [(12.971, 77.571), (12.974, 77.574)]}
    return g, StopEndpointResolver(snaps, {}, g), patterns, shapes


class TestBatchPopulationAndResumability:
    """Tests 1-20 for BatchRouteIntegrator."""

    def test_1_to_4_population_selection_ordering_and_exclusions(self):
        """1-4: Deterministic ordering, VALID-only selection, repeated/invalid exclusions."""
        _, _, patterns, _ = _build_fixture()
        selected, rep, inv = select_batch_population(patterns)
        assert [p.pattern_id for p in selected] == ["PAT_A", "PAT_B", "PAT_C", "PAT_FAIL"]
        assert [p.pattern_id for p in rep] == ["PAT_REP"]
        assert [p.pattern_id for p in inv] == ["PAT_INV"]

    def test_5_to_9_13_to_20_batch_checkpoint_resume_schema_geometry_and_integrity(self, tmp_path: Path):
        """5-9, 13-20: Batch boundaries, checkpointing, resume, no duplicates, failures, geometry, 7-dim status, no mutation."""
        g, resolver, patterns, shapes = _build_fixture()
        orig_nodes = set(g.nodes())
        orig_edges = list(g.edges(keys=True, data=True))
        pats_snap = copy.deepcopy(patterns)

        # Run Batch 1 only (batch_size=2, max_batches=1 -> PAT_A, PAT_B)
        bcfg1 = BatchIntegrationConfig(batch_size=2, output_dir=tmp_path, max_batches=1, resume=True)
        runner1 = BatchRouteIntegrator(g, resolver, batch_config=bcfg1, dataset_fingerprint="DS_FP_1")
        summ1 = runner1.run(patterns, shapes_map=shapes)

        assert summ1["persisted_results_count"] == 2
        assert summ1["pending_count"] == 2
        assert summ1["is_batch_complete"] is False
        assert (tmp_path / "batch_checkpoint.json").exists()
        assert (tmp_path / "batch_manifest.json").exists()

        ckpt1 = json.loads((tmp_path / "batch_checkpoint.json").read_text(encoding="utf-8"))
        assert ckpt1["batch_number"] == 1
        assert ckpt1["completed_pattern_ids"] == ["PAT_A", "PAT_B"]
        assert ckpt1["pending_pattern_ids"] == ["PAT_C", "PAT_FAIL"]

        # Resume remaining batches (batch_size=2, max_batches=None -> PAT_C, PAT_FAIL)
        bcfg2 = BatchIntegrationConfig(batch_size=2, output_dir=tmp_path, max_batches=None, resume=True)
        runner2 = BatchRouteIntegrator(g, resolver, batch_config=bcfg2, dataset_fingerprint="DS_FP_1")
        summ2 = runner2.run(patterns, shapes_map=shapes)

        assert summ2["is_batch_complete"] is True
        assert summ2["persisted_results_count"] == 4
        assert summ2["complete_routes_count"] == 3
        assert summ2["incomplete_routes_count"] == 1
        assert summ2["last_run_stats"]["patterns_processed_this_run"] == 2  # No duplicate reprocessing!
        assert summ2["last_run_stats"]["peak_rss_mb"] > 0.0

        # Validate JSONL schema, no duplicates, failure classification, and 7-dim validation
        lines = (tmp_path / "pattern_integration_results.jsonl").read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 4
        records = [json.loads(l) for l in lines]
        assert [r["pattern_id"] for r in records] == ["PAT_A", "PAT_B", "PAT_C", "PAT_FAIL"]

        fail_rec = records[3]
        assert fail_rec["is_complete_route"] is False
        assert "UNMATCHED_STOP" in fail_rec["failure_reasons"]
        assert fail_rec["topology_status"] == "INCOMPLETE_TOPOLOGY"
        assert fail_rec["operational_status"] == "NOT_OPERATIONALLY_VALIDATED"

        for r in records:
            for key in (
                "pattern_id", "route_id", "direction_id", "ordered_stop_ids", "stop_count",
                "resolved_endpoint_count", "unresolved_endpoint_count", "successful_segment_count",
                "failed_segment_count", "reconstructed_distance_m", "ordered_edge_sequence",
                "route_geometry_reference", "topology_status", "endpoint_status", "geometry_status",
                "shape_alignment_status", "restriction_status", "operational_status",
                "has_manual_review_endpoints", "warnings", "failure_reasons", "runtime_ms",
            ):
                assert key in r

        # Validate GeoJSONL geometry persistence & partial output handling
        geom_lines = (tmp_path / "pattern_geometry.geojsonl").read_text(encoding="utf-8").strip().splitlines()
        assert len(geom_lines) == 4
        feats = [json.loads(l) for l in geom_lines]
        assert feats[0]["geometry"]["type"] == "LineString"
        assert feats[3]["geometry"] is None
        assert feats[3]["properties"]["is_complete_route"] is False

        # No source-data or road-graph mutation
        assert set(g.nodes()) == orig_nodes
        assert list(g.edges(keys=True, data=True)) == orig_edges
        assert patterns == pats_snap

    def test_10_interrupted_batch_recovery_sanitizes_partial_jsonl(self, tmp_path: Path):
        """10: Simulated crash leaving truncated/uncommitted JSONL lines is cleaned on resume."""
        g, resolver, patterns, shapes = _build_fixture()
        bcfg1 = BatchIntegrationConfig(batch_size=2, output_dir=tmp_path, max_batches=1, resume=True)
        BatchRouteIntegrator(g, resolver, batch_config=bcfg1, dataset_fingerprint="DS_FP_1").run(patterns, shapes)

        # Simulate interrupted mid-write of PAT_C
        res_path = tmp_path / "pattern_integration_results.jsonl"
        with open(res_path, "a", encoding="utf-8") as f:
            f.write('{"pattern_id": "PAT_C", "partial_corrupt')  # No trailing newline, uncommitted

        cleaned = _sanitize_jsonl_against_checkpoint(res_path, {"PAT_A", "PAT_B"})
        assert cleaned == {"PAT_A", "PAT_B"}

        # Resume completes cleanly with exact 4 records
        bcfg2 = BatchIntegrationConfig(batch_size=2, output_dir=tmp_path, max_batches=None, resume=True)
        summ = BatchRouteIntegrator(g, resolver, batch_config=bcfg2, dataset_fingerprint="DS_FP_1").run(patterns, shapes)
        assert summ["persisted_results_count"] == 4
        assert summ["is_batch_complete"] is True

    def test_11_and_12_checkpoint_compatibility_checks(self, tmp_path: Path):
        """11 & 12: Changed integration config or dataset fingerprint raises CheckpointCompatibilityError."""
        g, resolver, patterns, shapes = _build_fixture()
        bcfg = BatchIntegrationConfig(batch_size=2, output_dir=tmp_path, max_batches=1, resume=True)
        BatchRouteIntegrator(g, resolver, batch_config=bcfg, dataset_fingerprint="DS_V1").run(patterns, shapes)

        # 12. Dataset fingerprint mismatch
        with pytest.raises(CheckpointCompatibilityError, match="Dataset fingerprint mismatch"):
            BatchRouteIntegrator(g, resolver, batch_config=bcfg, dataset_fingerprint="DS_V2").run(patterns, shapes)

        # 11. Integration config mismatch
        icfg_changed = GTFSIntegrationConfig(generate_segment_alternatives=False, shape_coverage_tolerance_m=50.0)
        with pytest.raises(CheckpointCompatibilityError, match="Integration configuration mismatch"):
            BatchRouteIntegrator(
                g, resolver, batch_config=bcfg, integration_config=icfg_changed, dataset_fingerprint="DS_V1"
            ).run(patterns, shapes)

