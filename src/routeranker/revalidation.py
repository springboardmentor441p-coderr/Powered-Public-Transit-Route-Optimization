"""Full restriction-aware GTFS route revalidation pipeline (Milestone 3, Task 3.6.6).

Revalidates the exact 7,263 VALID GTFS route patterns from Task 3.6.3 using the
edge-aware via-way + via-node turn-restriction engine (`enforce_via_way_restrictions=True`),
compares old vs. new routes, audits restriction compliance, revalidates geometries,
and exports an updated quality-controlled index without modifying historical outputs.
"""

from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import time
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import networkx as nx
import numpy as np
import psutil

from routeranker.batch_integrator import (
    CheckpointCompatibilityError,
    _build_geojson_feature,
    _build_result_record,
    _sanitize_jsonl_against_checkpoint,
    atomic_write_json,
    classify_pattern_failures,
    compute_dataset_fingerprint,
    compute_population_fingerprint,
    select_batch_population,
)
from routeranker.config import (
    GTFSIntegrationConfig,
    NetworkQualityConfig,
    PipelineConfig,
    RevalidationConfig,
    TurnRestrictionConfig,
)
from routeranker.gtfs_road_integrator import (
    GTFSRoadIntegrator,
    PatternIntegrationResult,
    StopEndpointResolver,
    _load_shapes_for_patterns,
)
from routeranker.network_quality import _file_sha256, audit_gtfs_shapes, classify_geometry_record
from routeranker.road_graph import RoadGraphBuilder
from routeranker.road_router import RoutedEdgeSegment
from routeranker.route_patterns import RoutePattern, extract_urban_route_patterns
from routeranker.turn_restrictions import TurnRestrictionIndex, load_turn_restrictions_from_pbf

logger = logging.getLogger(__name__)


def validate_via_way_enforcement_stack(
    turn_index: Optional[TurnRestrictionIndex],
    integrator: GTFSRoadIntegrator,
    ksp_finder: Optional[Any] = None,
    diverse_gen: Optional[Any] = None,
) -> None:
    """Fail fast if any routing component lacks explicit via-way restriction enforcement."""
    if turn_index is None:
        raise ValueError("Task 3.6.6 requires a non-None TurnRestrictionIndex.")
    if not turn_index.config.enforce_turn_restrictions:
        raise ValueError("TurnRestrictionConfig.enforce_turn_restrictions must be True.")
    if not turn_index.config.enforce_via_way_restrictions:
        raise ValueError("TurnRestrictionConfig.enforce_via_way_restrictions must be True.")
    if integrator.turn_index is not turn_index:
        raise ValueError("GTFSRoadIntegrator.turn_index does not match enforced TurnRestrictionIndex.")
    if integrator.router.turn_index is not turn_index:
        raise ValueError("DirectedRoadRouter.turn_index does not match enforced TurnRestrictionIndex.")
    if integrator.diverse_gen.turn_index is not turn_index:
        raise ValueError("DiversePathGenerator.turn_index does not match enforced TurnRestrictionIndex.")
    if ksp_finder is not None and ksp_finder.turn_index is not turn_index:
        raise ValueError("YensKShortestPathFinder.turn_index does not match enforced TurnRestrictionIndex.")
    if diverse_gen is not None and diverse_gen.turn_index is not turn_index:
        raise ValueError("DiversePathGenerator.turn_index does not match enforced TurnRestrictionIndex.")


def compute_restriction_index_fingerprint(turn_index: TurnRestrictionIndex) -> str:
    """Compute SHA-256 fingerprint of restriction config and relation support classifications."""
    h = hashlib.sha256()
    h.update(json.dumps(asdict(turn_index.config), sort_keys=True).encode("utf-8"))
    for r in sorted(turn_index.restrictions, key=lambda x: x.relation_id):
        h.update(f"|{r.relation_id}:{r.support_status}".encode("utf-8"))
    return h.hexdigest()


def compute_revalidation_config_fingerprint(
    reval_cfg: RevalidationConfig,
    integration_cfg: GTFSIntegrationConfig,
    turn_cfg: TurnRestrictionConfig,
) -> str:
    """Compute SHA-256 fingerprint of semantic revalidation configuration."""
    semantic = {
        "schema_version": reval_cfg.schema_version,
        "geometry_format": reval_cfg.geometry_format,
        "enforce_turn_restrictions": reval_cfg.enforce_turn_restrictions,
        "enforce_via_way_restrictions": reval_cfg.enforce_via_way_restrictions,
        "generate_segment_alternatives": integration_cfg.generate_segment_alternatives,
        "use_geodesic_astar": integration_cfg.use_geodesic_astar,
        "shape_coverage_tolerance_m": integration_cfg.shape_coverage_tolerance_m,
        "shape_resample_step_m": integration_cfg.shape_resample_step_m,
        "turn_config": asdict(turn_cfg),
    }
    return hashlib.sha256(json.dumps(semantic, sort_keys=True).encode("utf-8")).hexdigest()


def _hash_edge_sequence(edges: Iterable[Tuple[int, int, int, Optional[int], float]]) -> str:
    h = hashlib.sha256()
    for u, v, k, _, _ in edges:
        h.update(f"{u}>{v}:{k};".encode("utf-8"))
    return h.hexdigest()


def _hash_way_sequence(way_ids: Iterable[Optional[int]]) -> str:
    h = hashlib.sha256()
    prev_w: Optional[int] = None
    for w in way_ids:
        if w is not None and w != prev_w:
            h.update(f"{w};".encode("utf-8"))
            prev_w = w
    return h.hexdigest()


class RouteRestrictionAuditor:
    """Evaluates per-route restriction encounters, enforcement, and compliance status."""

    def __init__(self, turn_index: TurnRestrictionIndex) -> None:
        self.turn_index = turn_index
        self.via_node_by_node_way: Dict[Tuple[int, int], List[int]] = defaultdict(list)
        self.via_way_by_from_way: Dict[int, List[int]] = defaultdict(list)
        self.malformed_by_way: Dict[int, List[int]] = defaultdict(list)
        self.malformed_by_node: Dict[int, List[int]] = defaultdict(list)

        for r in turn_index.restrictions:
            if r.support_status == "SUPPORTED_VIA_NODE" and r.via_node_id is not None and r.from_way_id is not None:
                self.via_node_by_node_way[(r.via_node_id, r.from_way_id)].append(r.relation_id)
            elif r.support_status == "SUPPORTED_VIA_WAY" and r.from_way_id is not None:
                self.via_way_by_from_way[r.from_way_id].append(r.relation_id)
            elif r.support_status == "MALFORMED_RELATION":
                if r.from_way_id is not None:
                    self.malformed_by_way[r.from_way_id].append(r.relation_id)
                for vw in r.via_way_ids:
                    self.malformed_by_way[vw].append(r.relation_id)
                if r.via_node_id is not None:
                    self.malformed_by_node[r.via_node_id].append(r.relation_id)

    def audit_route(self, res: PatternIntegrationResult) -> Dict[str, Any]:
        """Audit a single PatternIntegrationResult for restriction compliance."""
        if not res.is_complete_route:
            return {
                "pattern_id": res.pattern_id,
                "is_complete_route": False,
                "via_node_restrictions_encountered": 0,
                "via_way_restrictions_encountered": 0,
                "restrictions_enforced_count": 0,
                "unsupported_restrictions_encountered": len(res.unsupported_restrictions_encountered),
                "unsupported_relation_ids": res.unsupported_restrictions_encountered,
                "malformed_relations_relevant": 0,
                "malformed_relation_ids": [],
                "prohibited_transition_detected": False,
                "passed_available_checks": False,
                "restriction_compliance_status": "NOT_EVALUATED",
            }

        via_node_ids: Set[int] = set()
        via_way_ids: Set[int] = set()
        malformed_ids: Set[int] = set()
        prohibited = False

        for seg in res.segment_results:
            edges = seg.ordered_edges
            prev_w: Optional[int] = None
            vw_progress: Tuple[Tuple[int, int], ...] = ()
            for e in edges:
                cw = e.osm_way_id
                if prev_w is not None and cw is not None:
                    for rid in self.via_node_by_node_way.get((e.source_node, prev_w), ()):
                        via_node_ids.add(rid)
                    ok_vn, _ = self.turn_index.is_transition_allowed(e.source_node, prev_w, cw)
                    if not ok_vn:
                        prohibited = True
                if vw_progress:
                    ok_vw, _ = self.turn_index.is_via_way_transition_allowed(cw, vw_progress)
                    if not ok_vw:
                        prohibited = True
                if cw is not None:
                    for rid in self.via_way_by_from_way.get(cw, ()):
                        via_way_ids.add(rid)
                    for rid in self.malformed_by_way.get(cw, ()):
                        malformed_ids.add(rid)
                for rid in self.malformed_by_node.get(e.source_node, ()):
                    malformed_ids.add(rid)
                vw_progress = self.turn_index.advance_via_way_progress(prev_w, cw, vw_progress)
                prev_w = cw

        unsup_cnt = len(res.unsupported_restrictions_encountered)
        if prohibited:
            comp_status = "RESTRICTION_VIOLATION_DETECTED"
        elif malformed_ids:
            comp_status = "RESTRICTION_REVIEW_REQUIRED"
        elif unsup_cnt > 0:
            comp_status = "COMPLIANT_WITH_DOCUMENTED_LIMITATIONS"
        else:
            comp_status = "RESTRICTION_COMPLIANT"

        return {
            "pattern_id": res.pattern_id,
            "is_complete_route": True,
            "via_node_restrictions_encountered": len(via_node_ids),
            "via_way_restrictions_encountered": len(via_way_ids),
            "restrictions_enforced_count": len(via_node_ids) + len(via_way_ids),
            "unsupported_restrictions_encountered": unsup_cnt,
            "unsupported_relation_ids": res.unsupported_restrictions_encountered,
            "malformed_relations_relevant": len(malformed_ids),
            "malformed_relation_ids": sorted(malformed_ids),
            "prohibited_transition_detected": prohibited,
            "passed_available_checks": not prohibited,
            "restriction_compliance_status": comp_status,
        }


def classify_revalidation_outcome(
    res: PatternIntegrationResult,
    compliance: Dict[str, Any],
    base_failures: List[str],
) -> str:
    """Explicit failure/completion classification (Section 5)."""
    if res.is_complete_route:
        if compliance["unsupported_restrictions_encountered"] > 0:
            return "COMPLETE_WITH_UNSUPPORTED_CONTEXT"
        return "COMPLETE_RESTRICTION_COMPLIANT"

    if any(f in ("UNMATCHED_STOP", "LOW_CONFIDENCE_ENDPOINT") for f in base_failures):
        return "INVALID_ENDPOINT"
    if any(f in ("POTENTIAL_TERMINAL_ACCESS", "UNKNOWN_TERMINAL_ACCESS", "NON_ROUTABLE_CONNECTOR", "INGRESS_NOT_ALLOWED", "EGRESS_NOT_ALLOWED") for f in base_failures):
        return "INCOMPLETE_ENDPOINT"
    if "TURN_RESTRICTION_BLOCKED" in base_failures or "UNREACHABLE_ROAD_SEGMENT" in base_failures:
        return "UNREACHABLE_UNDER_RESTRICTIONS"
    if "GEOMETRY_ASSEMBLY_FAILURE" in base_failures:
        return "GEOMETRY_ASSEMBLY_FAILURE"
    return "PROCESSING_ERROR"


def load_baseline_comparison_index(batch_results_jsonl: Path) -> Dict[str, Dict[str, Any]]:
    """Stream-load compact Task 3.6.3 route metadata & edge/way SHA-256 hashes (~15 MB)."""
    index: Dict[str, Dict[str, Any]] = {}
    if not batch_results_jsonl.exists():
        return index
    with open(batch_results_jsonl, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            edges = rec.get("ordered_edge_sequence") or []
            index[rec["pattern_id"]] = {
                "topology_status": rec.get("topology_status"),
                "is_complete_route": bool(rec.get("is_complete_route")),
                "reconstructed_distance_m": float(rec.get("reconstructed_distance_m") or 0.0),
                "total_road_edges": int(rec.get("total_road_edges") or 0),
                "edge_sha256": _hash_edge_sequence((e[0], e[1], e[2], e[3], e[4]) for e in edges),
                "way_sha256": _hash_way_sequence(e[3] for e in edges),
            }
    return index


def load_historical_qc_index(hist_qc_jsonl: Path) -> Dict[str, Dict[str, Any]]:
    """Load historical Task 3.6.4 geometry classification and QC decision per pattern."""
    index: Dict[str, Dict[str, Any]] = {}
    if not hist_qc_jsonl.exists():
        return index
    with open(hist_qc_jsonl, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            index[rec["pattern_id"]] = {
                "geometry_quality_classification": rec.get("geometry_quality_classification"),
                "quality_control_decision": rec.get("quality_control_decision"),
            }
    return index


def compare_old_vs_new(
    pid: str,
    res: PatternIntegrationResult,
    rec: Dict[str, Any],
    compliance: Dict[str, Any],
    baseline: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Compare Task 3.6.6 revalidated route against Task 3.6.3 baseline (Section 6)."""
    if baseline is None:
        return {
            "pattern_id": pid,
            "comparison_classification": "NOT_COMPARABLE",
            "new_topology_status": rec.get("topology_status"),
            "new_distance_m": rec.get("reconstructed_distance_m"),
            "new_edge_count": rec.get("total_road_edges"),
            "restriction_compliance_status": compliance["restriction_compliance_status"],
        }

    prev_comp = baseline["is_complete_route"]
    new_comp = bool(res.is_complete_route)
    prev_dist = baseline["reconstructed_distance_m"]
    new_dist = float(rec.get("reconstructed_distance_m") or 0.0)
    dist_diff = round(new_dist - prev_dist, 2)
    pct_diff = round((dist_diff / prev_dist) * 100.0, 4) if prev_dist > 0 else 0.0

    new_edges = rec.get("ordered_edge_sequence") or []
    new_edge_sha = _hash_edge_sequence((e[0], e[1], e[2], e[3], e[4]) for e in new_edges)
    new_way_sha = _hash_way_sequence(e[3] for e in new_edges)
    edge_changed = new_edge_sha != baseline["edge_sha256"]
    way_changed = new_way_sha != baseline["way_sha256"]

    if prev_comp and not new_comp:
        cls_name = "ROUTE_BECAME_INCOMPLETE"
    elif not prev_comp and new_comp:
        cls_name = "ROUTE_BECAME_COMPLETE"
    elif not prev_comp and not new_comp:
        cls_name = "UNCHANGED_ROUTE"
    elif not edge_changed:
        cls_name = "UNCHANGED_ROUTE"
    elif compliance["via_way_restrictions_encountered"] > 0 or any(
        s.status != "SUCCESS" for s in res.segment_results
    ):
        cls_name = "ROUTE_CHANGED_DUE_TO_RESTRICTIONS"
    else:
        cls_name = "ROUTE_CHANGED_OTHER_REASON"

    return {
        "pattern_id": pid,
        "previous_topology_status": baseline["topology_status"],
        "new_topology_status": rec.get("topology_status"),
        "previous_distance_m": prev_dist,
        "new_distance_m": new_dist,
        "distance_diff_m": dist_diff,
        "distance_change_pct": pct_diff,
        "previous_edge_count": baseline["total_road_edges"],
        "new_edge_count": rec.get("total_road_edges"),
        "edge_sequence_changed": edge_changed,
        "osm_way_sequence_changed": way_changed,
        "newly_unreachable": prev_comp and not new_comp,
        "newly_complete": not prev_comp and new_comp,
        "restriction_compliance_status": compliance["restriction_compliance_status"],
        "comparison_classification": cls_name,
        "warnings": rec.get("warnings"),
        "failure_reasons": rec.get("failure_reasons"),
    }


def _updated_qc_decision(
    rec: Dict[str, Any],
    geom_audit: Dict[str, Any],
    compliance: Dict[str, Any],
) -> Tuple[str, List[str]]:
    """Assign updated Task 3.6.6 quality-control decision preserving separate dimensions."""
    reasons: List[str] = []
    geom_cls = geom_audit["geometry_classification"]
    if geom_cls == "INVALID_SOURCE_GEOMETRY":
        return "REJECT_INVALID_SOURCE_DATA", [f"GEOMETRY:{geom_audit['reasons']}"]
    if not rec.get("is_complete_route"):
        return "HOLD_FOR_REMEDIATION", list(rec.get("failure_reasons") or ["INCOMPLETE_ROUTE"])
    if geom_cls == "SUSPECTED_RECONSTRUCTION_ERROR":
        return "HOLD_FOR_REMEDIATION", [f"GEOMETRY:{geom_audit['reasons']}"]
    if compliance["restriction_compliance_status"] == "RESTRICTION_VIOLATION_DETECTED":
        return "HOLD_FOR_REMEDIATION", ["RESTRICTION_VIOLATION_DETECTED"]

    if (
        geom_cls == "PASS_WITH_REVIEW"
        or rec.get("has_manual_review_endpoints")
        or compliance["restriction_compliance_status"] != "RESTRICTION_COMPLIANT"
    ):
        if geom_cls == "PASS_WITH_REVIEW":
            reasons.append(f"GEOMETRY_REVIEW:{geom_audit['reasons']}")
        if rec.get("has_manual_review_endpoints"):
            reasons.append("MANUAL_REVIEW_ENDPOINTS_PRESENT")
        if compliance["restriction_compliance_status"] != "RESTRICTION_COMPLIANT":
            reasons.append(f"RESTRICTION:{compliance['restriction_compliance_status']}")
        return "ACCEPT_WITH_REVIEW_FLAG", reasons

    return "ACCEPT_FOR_NETWORK_EVALUATION", ["CLEAN_TOPOLOGY_ENDPOINTS_GEOMETRY_AND_RESTRICTIONS"]


class RestrictionAwareRevalidator:
    """Controlled, resumable Task 3.6.6 revalidation orchestrator."""

    def __init__(
        self,
        graph: nx.MultiDiGraph,
        resolver: StopEndpointResolver,
        turn_index: TurnRestrictionIndex,
        reval_config: Optional[RevalidationConfig] = None,
        integration_config: Optional[GTFSIntegrationConfig] = None,
        qa_config: Optional[NetworkQualityConfig] = None,
        dataset_fingerprint: Optional[str] = None,
        source_output_fingerprints: Optional[Dict[str, str]] = None,
        baseline_index: Optional[Dict[str, Dict[str, Any]]] = None,
        historical_qc_index: Optional[Dict[str, Dict[str, Any]]] = None,
        shape_audits: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> None:
        self.graph = graph
        self.resolver = resolver
        self.turn_index = turn_index
        self.reval_cfg = reval_config or RevalidationConfig()
        self.integration_cfg = integration_config or GTFSIntegrationConfig(
            generate_segment_alternatives=self.reval_cfg.generate_segment_alternatives
        )
        self.qa_cfg = qa_config or NetworkQualityConfig()
        self.integrator = GTFSRoadIntegrator(
            graph=self.graph,
            resolver=self.resolver,
            turn_index=self.turn_index,
            config=self.integration_cfg,
        )
        # Fail fast if via-way enforcement is not wired into every component
        validate_via_way_enforcement_stack(self.turn_index, self.integrator)

        self.dataset_fingerprint = dataset_fingerprint or compute_dataset_fingerprint()
        self.restriction_fingerprint = compute_restriction_index_fingerprint(self.turn_index)
        self.config_fingerprint = compute_revalidation_config_fingerprint(
            self.reval_cfg, self.integration_cfg, self.turn_index.config
        )
        self.source_output_fingerprints = source_output_fingerprints or {}
        self.baseline_index = baseline_index or {}
        self.historical_qc_index = historical_qc_index or {}
        self.shape_audits = shape_audits or {}
        self.auditor = RouteRestrictionAuditor(self.turn_index)

    def run(
        self,
        all_patterns: List[RoutePattern],
        shapes_map: Optional[Dict[str, List[Tuple[float, float]]]] = None,
    ) -> Dict[str, Any]:
        if self.reval_cfg.batch_size < 1:
            raise ValueError("batch_size must be >= 1")

        t_active_start = time.perf_counter()
        proc = psutil.Process(os.getpid())
        cpu_start = sum(proc.cpu_times()[:2])

        out_dir = Path(self.reval_cfg.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        selected, repeated_excl, invalid_excl = select_batch_population(all_patterns)
        selected_ids = [p.pattern_id for p in selected]
        pop_fp = compute_population_fingerprint(selected_ids)

        manifest_path = out_dir / "batch_manifest.json"
        ckpt_path = out_dir / "batch_checkpoint.json"
        results_path = out_dir / "pattern_revalidation_results.jsonl"
        geom_filename = "pattern_geometry.geojsonl"
        geom_path = out_dir / geom_filename
        comp_path = out_dir / "route_comparison.jsonl"
        restr_path = out_dir / "restriction_compliance_audit.jsonl"
        qc_path = out_dir / "updated_pattern_quality_index.jsonl"

        manifest = {
            "schema_version": self.reval_cfg.schema_version,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "dataset_fingerprint": self.dataset_fingerprint,
            "population_fingerprint": pop_fp,
            "config_fingerprint": self.config_fingerprint,
            "restriction_index_fingerprint": self.restriction_fingerprint,
            "source_output_fingerprints": self.source_output_fingerprints,
            "routing_configuration": {
                "enforce_turn_restrictions": self.turn_index.config.enforce_turn_restrictions,
                "enforce_via_way_restrictions": self.turn_index.config.enforce_via_way_restrictions,
                "generate_segment_alternatives": self.integration_cfg.generate_segment_alternatives,
            },
            "total_pattern_population": len(all_patterns),
            "selected_batch_population": len(selected),
            "excluded_population_counts": {
                "VALID_WITH_REPEATED_STOPS": len(repeated_excl),
                "INVALID": len(invalid_excl),
            },
            "no_duplicate_pattern_ids": len(selected_ids) == len(set(selected_ids)),
            "excluded_repeated_stop_pattern_ids": [p.pattern_id for p in repeated_excl],
            "excluded_invalid_pattern_ids": [p.pattern_id for p in invalid_excl],
        }
        atomic_write_json(manifest_path, manifest)

        completed_ids: List[str] = []
        failed_ids: List[str] = []
        batch_number = 0

        if self.reval_cfg.resume and ckpt_path.exists() and not self.reval_cfg.reprocess_completed:
            with open(ckpt_path, "r", encoding="utf-8") as f:
                ckpt = json.load(f)
            if ckpt.get("dataset_fingerprint") != self.dataset_fingerprint:
                raise CheckpointCompatibilityError("Dataset fingerprint mismatch with checkpoint.")
            if ckpt.get("population_fingerprint") != pop_fp:
                raise CheckpointCompatibilityError("Population fingerprint mismatch with checkpoint.")
            if ckpt.get("config_fingerprint") != self.config_fingerprint:
                raise CheckpointCompatibilityError("Configuration fingerprint mismatch with checkpoint.")
            if ckpt.get("restriction_index_fingerprint") != self.restriction_fingerprint:
                raise CheckpointCompatibilityError("Restriction index fingerprint mismatch with checkpoint.")

            completed_ids = list(ckpt.get("completed_pattern_ids", []))
            failed_ids = list(ckpt.get("failed_pattern_ids", []))
            batch_number = int(ckpt.get("last_completed_batch", 0))
            committed = set(completed_ids) | set(failed_ids)
            for p_san in (results_path, geom_path, comp_path, restr_path, qc_path):
                _sanitize_jsonl_against_checkpoint(p_san, committed)
        else:
            for p_clean in (results_path, geom_path, comp_path, restr_path, qc_path):
                if p_clean.exists():
                    p_clean.unlink()

        processed_set = set(completed_ids) | set(failed_ids)
        pending_patterns = [p for p in selected if p.pattern_id not in processed_set]
        pending_ids = [p.pattern_id for p in pending_patterns]

        batches_this_run = 0
        patterns_this_run = 0
        peak_rss_mb = round(proc.memory_info().rss / (1024 * 1024), 2)

        for offset in range(0, len(pending_patterns), self.reval_cfg.batch_size):
            if self.reval_cfg.max_batches is not None and batches_this_run >= self.reval_cfg.max_batches:
                break

            batch = pending_patterns[offset : offset + self.reval_cfg.batch_size]
            batch_number += 1
            batches_this_run += 1

            res_lines, geom_lines, comp_lines, restr_lines, qc_lines = [], [], [], [], []
            batch_ok, batch_fail = [], []

            for pat in batch:
                res = self.integrator.integrate_pattern(pat, shapes_map=shapes_map)
                f_reasons, w_cats = classify_pattern_failures(res)
                comp_audit = self.auditor.audit_route(res)
                outcome_cls = classify_revalidation_outcome(res, comp_audit, f_reasons)

                rec = _build_result_record(pat, res, f_reasons, w_cats, geom_filename)
                rec["revalidation_outcome_classification"] = outcome_cls
                rec["restriction_compliance_status"] = comp_audit["restriction_compliance_status"]

                feat = _build_geojson_feature(self.graph, pat, res, "BMTC_GTFS + Bengaluru_OSM_ViaWay")
                cmp_rec = compare_old_vs_new(
                    pat.pattern_id, res, rec, comp_audit, self.baseline_index.get(pat.pattern_id)
                )

                sh_id = (rec.get("shape_comparison") or {}).get("shape_id")
                geom_aud = classify_geometry_record(rec, self.shape_audits.get(sh_id) if sh_id else None, self.qa_cfg)
                hist_qc = self.historical_qc_index.get(pat.pattern_id) or {}
                upd_qc_dec, upd_qc_reasons = _updated_qc_decision(rec, geom_aud, comp_audit)
                qc_rec = {
                    "pattern_id": pat.pattern_id,
                    "route_id": pat.route_id,
                    "direction_id": pat.direction_id,
                    "historical_task_3_6_4_geometry_classification": hist_qc.get("geometry_quality_classification"),
                    "historical_task_3_6_4_qc_decision": hist_qc.get("quality_control_decision"),
                    "new_topology_status": rec.get("topology_status"),
                    "new_endpoint_status": rec.get("endpoint_status"),
                    "new_geometry_classification": geom_aud["geometry_classification"],
                    "new_shape_alignment_status": rec.get("shape_alignment_status"),
                    "new_restriction_compliance_status": comp_audit["restriction_compliance_status"],
                    "operational_status": rec.get("operational_status"),
                    "route_comparison_classification": cmp_rec["comparison_classification"],
                    "updated_qc_decision": upd_qc_dec,
                    "explicit_reasons": upd_qc_reasons,
                }

                res_lines.append(json.dumps(rec) + "\n")
                geom_lines.append(json.dumps(feat) + "\n")
                comp_lines.append(json.dumps(cmp_rec) + "\n")
                restr_lines.append(json.dumps(comp_audit) + "\n")
                qc_lines.append(json.dumps(qc_rec) + "\n")

                if res.is_complete_route:
                    batch_ok.append(pat.pattern_id)
                else:
                    batch_fail.append(pat.pattern_id)
                patterns_this_run += 1

            for fpath, lines in (
                (results_path, res_lines),
                (geom_path, geom_lines),
                (comp_path, comp_lines),
                (restr_path, restr_lines),
                (qc_path, qc_lines),
            ):
                with open(fpath, "a", encoding="utf-8") as fp:
                    fp.writelines(lines)
                    fp.flush()
                    os.fsync(fp.fileno())

            completed_ids.extend(batch_ok)
            failed_ids.extend(batch_fail)
            processed_now = set(completed_ids) | set(failed_ids)
            pending_ids = [pid for pid in selected_ids if pid not in processed_now]

            rss_now = round(proc.memory_info().rss / (1024 * 1024), 2)
            peak_rss_mb = max(peak_rss_mb, rss_now)

            atomic_write_json(
                ckpt_path,
                {
                    "schema_version": self.reval_cfg.schema_version,
                    "dataset_fingerprint": self.dataset_fingerprint,
                    "population_fingerprint": pop_fp,
                    "config_fingerprint": self.config_fingerprint,
                    "restriction_index_fingerprint": self.restriction_fingerprint,
                    "source_output_fingerprints": self.source_output_fingerprints,
                    "last_completed_batch": batch_number,
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                    "completed_pattern_ids": completed_ids,
                    "failed_pattern_ids": failed_ids,
                    "pending_pattern_ids": pending_ids,
                },
            )
            atomic_write_json(
                out_dir / "batch_progress.json",
                {
                    "last_completed_batch": batch_number,
                    "total_selected": len(selected_ids),
                    "completed_count": len(completed_ids),
                    "failed_count": len(failed_ids),
                    "pending_count": len(pending_ids),
                    "completion_pct": round((len(processed_now) / len(selected_ids)) * 100.0, 2) if selected_ids else 100.0,
                    "peak_rss_mb": peak_rss_mb,
                    "active_cpu_sec_this_run": round(sum(proc.cpu_times()[:2]) - cpu_start, 2),
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                },
            )
            logger.info(
                f"Revalidation Batch {batch_number}: +{len(batch_ok)} complete, +{len(batch_fail)} incomplete | "
                f"Total {len(processed_now)}/{len(selected_ids)} | RSS={rss_now} MB"
            )

        summary = _aggregate_revalidation_summaries(
            out_dir=out_dir,
            results_path=results_path,
            comp_path=comp_path,
            restr_path=restr_path,
            qc_path=qc_path,
            total_selected=len(selected_ids),
            pending_count=len(pending_ids),
            batches_this_run=batches_this_run,
            patterns_this_run=patterns_this_run,
            peak_rss_mb=peak_rss_mb,
            active_cpu_sec=round(sum(proc.cpu_times()[:2]) - cpu_start, 2),
            wall_elapsed_sec=round(time.perf_counter() - t_active_start, 2),
        )
        return summary


def _aggregate_revalidation_summaries(
    out_dir: Path,
    results_path: Path,
    comp_path: Path,
    restr_path: Path,
    qc_path: Path,
    total_selected: int,
    pending_count: int,
    batches_this_run: int,
    patterns_this_run: int,
    peak_rss_mb: float,
    active_cpu_sec: float,
    wall_elapsed_sec: float,
) -> Dict[str, Any]:
    """Stream-aggregate revalidation_summary.json, failure_audit.json, and geometry_comparison_summary.json."""
    complete_cnt = 0
    incomplete_cnt = 0
    total_dist_m = 0.0
    total_edges = 0
    runtimes: List[float] = []
    outcome_counts: Counter = Counter()
    failure_cat_counts: Counter = Counter()

    sh_covs, rd_covs, med_devs, mean_devs, p95_devs, rep_dists = [], [], [], [], [], []
    sc_status_counts: Counter = Counter()
    large_gap_cnt = 0
    backtrack_cnt = 0
    reversed_cnt = 0

    if results_path.exists():
        with open(results_path, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rec = json.loads(line)
                if rec.get("is_complete_route"):
                    complete_cnt += 1
                    total_dist_m += float(rec.get("reconstructed_distance_m") or 0.0)
                    total_edges += int(rec.get("total_road_edges") or 0)
                else:
                    incomplete_cnt += 1
                runtimes.append(float(rec.get("runtime_ms") or 0.0))
                outcome_counts[str(rec.get("revalidation_outcome_classification"))] += 1
                for fr in rec.get("failure_reasons") or []:
                    failure_cat_counts[fr] += 1

                sc = rec.get("shape_comparison") or {}
                st = str(sc.get("status"))
                sc_status_counts[st] += 1
                if st == "COMPARED":
                    sh_covs.append(float(sc["shape_coverage_by_road_pct"]))
                    rd_covs.append(float(sc["road_coverage_by_shape_pct"]))
                    med_devs.append(float(sc["median_deviation_m"]))
                    mean_devs.append(float(sc["mean_deviation_m"]))
                    p95_devs.append(float(sc["p95_deviation_m"]))
                    rep_dists.append(float(sc.get("repeated_physical_distance_m") or 0.0))
                    if sc.get("has_large_gap"):
                        large_gap_cnt += 1
                    if sc.get("has_redundant_loop_or_backtrack"):
                        backtrack_cnt += 1
                    if sc.get("has_reversed_progression"):
                        reversed_cnt += 1

    cmp_counts: Counter = Counter()
    dist_diffs: List[float] = []
    if comp_path.exists():
        with open(comp_path, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                c = json.loads(line)
                cmp_counts[str(c.get("comparison_classification"))] += 1
                if c.get("distance_diff_m") is not None and c.get("edge_sequence_changed"):
                    dist_diffs.append(float(c["distance_diff_m"]))

    restr_counts: Counter = Counter()
    vn_enc_total = 0
    vw_enc_total = 0
    if restr_path.exists():
        with open(restr_path, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rr = json.loads(line)
                restr_counts[str(rr.get("restriction_compliance_status"))] += 1
                vn_enc_total += int(rr.get("via_node_restrictions_encountered") or 0)
                vw_enc_total += int(rr.get("via_way_restrictions_encountered") or 0)

    qc_counts: Counter = Counter()
    if qc_path.exists():
        with open(qc_path, "r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                qr = json.loads(line)
                qc_counts[str(qr.get("updated_qc_decision"))] += 1

    rt_arr = np.array(runtimes, dtype=np.float64) if runtimes else np.array([0.0])
    total_persisted = complete_cnt + incomplete_cnt

    summary = {
        "total_selected_population": total_selected,
        "persisted_results_count": total_persisted,
        "pending_count": pending_count,
        "is_revalidation_complete": pending_count == 0 and total_persisted == total_selected,
        "complete_routes_count": complete_cnt,
        "incomplete_routes_count": incomplete_cnt,
        "complete_rate_pct": round((complete_cnt / total_persisted) * 100.0, 2) if total_persisted else 0.0,
        "total_reconstructed_distance_km": round(total_dist_m / 1000.0, 2),
        "total_reconstructed_edges": total_edges,
        "outcome_classification_counts": dict(sorted(outcome_counts.items())),
        "comparison_classification_counts": dict(sorted(cmp_counts.items())),
        "changed_routes_distance_diff_m_stats": {
            "count": len(dist_diffs),
            "mean": round(float(np.mean(dist_diffs)), 2) if dist_diffs else 0.0,
            "median": round(float(np.median(dist_diffs)), 2) if dist_diffs else 0.0,
            "max": round(float(np.max(dist_diffs)), 2) if dist_diffs else 0.0,
        },
        "restriction_compliance_counts": dict(sorted(restr_counts.items())),
        "via_node_encounters_total": vn_enc_total,
        "via_way_encounters_total": vw_enc_total,
        "updated_qc_decision_counts": dict(sorted(qc_counts.items())),
        "runtime_ms_stats": {
            "median": round(float(np.median(rt_arr)), 2),
            "p95": round(float(np.percentile(rt_arr, 95)), 2),
            "mean": round(float(np.mean(rt_arr)), 2),
        },
        "last_run_stats": {
            "batches_executed_this_run": batches_this_run,
            "patterns_processed_this_run": patterns_this_run,
            "active_cpu_sec": active_cpu_sec,
            "wall_elapsed_sec": wall_elapsed_sec,
            "peak_rss_mb": peak_rss_mb,
        },
    }
    atomic_write_json(out_dir / "revalidation_summary.json", summary)
    atomic_write_json(
        out_dir / "failure_audit.json",
        {
            "total_incomplete_patterns": incomplete_cnt,
            "outcome_classification_counts": dict(sorted(outcome_counts.items())),
            "failure_category_counts": dict(sorted(failure_cat_counts.items(), key=lambda x: (-x[1], x[0]))),
        },
    )
    atomic_write_json(
        out_dir / "geometry_comparison_summary.json",
        {
            "shape_status_counts": dict(sc_status_counts),
            "compared_patterns_count": len(sh_covs),
            "shape_coverage_by_road_pct_median": round(float(np.median(sh_covs)), 2) if sh_covs else None,
            "road_coverage_by_shape_pct_median": round(float(np.median(rd_covs)), 2) if rd_covs else None,
            "median_deviation_m_median": round(float(np.median(med_devs)), 2) if med_devs else None,
            "mean_deviation_m_median": round(float(np.median(mean_devs)), 2) if mean_devs else None,
            "p95_deviation_m_median": round(float(np.median(p95_devs)), 2) if p95_devs else None,
            "repeated_physical_distance_m_median": round(float(np.median(rep_dists)), 2) if rep_dists else None,
            "patterns_with_large_gap": large_gap_cnt,
            "patterns_with_redundant_loop_or_backtrack": backtrack_cnt,
            "patterns_with_reversed_progression": reversed_cnt,
        },
    )
    return summary


def run_bengaluru_revalidation(
    batch_size: int = 25,
    max_batches: Optional[int] = None,
    resume: bool = True,
    output_dir: Path = Path("outputs/restriction_aware_revalidation"),
    pbf_path: Path = Path("dataset/processed/bengaluru_roads.osm.pbf"),
) -> Dict[str, Any]:
    """Load graph, via-way restriction index, shapes, and historical indexes once, then run Task 3.6.6."""
    t_init0 = time.perf_counter()
    p_cfg = PipelineConfig()
    r_cfg = RevalidationConfig(
        batch_size=batch_size,
        output_dir=Path(output_dir),
        max_batches=max_batches,
        resume=resume,
        enforce_turn_restrictions=True,
        enforce_via_way_restrictions=True,
        generate_segment_alternatives=False,
    )
    i_cfg = GTFSIntegrationConfig(generate_segment_alternatives=False)
    t_cfg = TurnRestrictionConfig(enforce_turn_restrictions=True, enforce_via_way_restrictions=True)
    q_cfg = NetworkQualityConfig()

    all_patterns, _ = extract_urban_route_patterns(p_cfg, output_summary_path=None)
    selected, _, _ = select_batch_population(all_patterns)
    needed_shapes = {sh for p in selected for sh in p.shape_ids}
    shapes_map = _load_shapes_for_patterns(p_cfg.gtfs_dir, needed_shapes)

    t_restr0 = time.perf_counter()
    turn_index = load_turn_restrictions_from_pbf(pbf_path, config=t_cfg)
    graph, _, _, _ = RoadGraphBuilder().build_from_pbf(pbf_path)
    turn_index.validate_against_graph(graph)
    restr_ms = round((time.perf_counter() - t_restr0) * 1000.0, 2)

    resolver = StopEndpointResolver.from_csv_files(graph)
    baseline_idx = load_baseline_comparison_index(Path("outputs/batch_integration/pattern_integration_results.jsonl"))
    hist_qc_idx = load_historical_qc_index(Path("outputs/network_quality/pattern_quality_index.jsonl"))
    shape_audits = audit_gtfs_shapes(p_cfg.gtfs_dir / "shapes.txt", needed_shapes, q_cfg)

    source_fps = {
        "task_3_6_3_batch_results_sha256": _file_sha256(Path("outputs/batch_integration/pattern_integration_results.jsonl")),
        "task_3_6_4_quality_index_sha256": _file_sha256(Path("outputs/network_quality/pattern_quality_index.jsonl")),
    }
    init_sec = round(time.perf_counter() - t_init0, 2)
    logger.info(f"Initialization complete in {init_sec}s (restriction load+validation={restr_ms}ms)")

    runner = RestrictionAwareRevalidator(
        graph=graph,
        resolver=resolver,
        turn_index=turn_index,
        reval_config=r_cfg,
        integration_config=i_cfg,
        qa_config=q_cfg,
        dataset_fingerprint=compute_dataset_fingerprint(p_cfg, pbf_path),
        source_output_fingerprints=source_fps,
        baseline_index=baseline_idx,
        historical_qc_index=hist_qc_idx,
        shape_audits=shape_audits,
    )
    summary = runner.run(all_patterns, shapes_map=shapes_map)
    summary["initialization_sec"] = init_sec
    summary["restriction_load_and_validate_ms"] = restr_ms
    return summary

