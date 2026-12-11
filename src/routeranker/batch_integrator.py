"""Controlled, resumable batch GTFS-to-road-network integration pipeline (Milestone 3, Task 3.6.3).

Processes the validated GTFS RoutePattern population (VALID only by default) in
deterministic, configurable batches with atomic checkpointing, incremental JSONL and
GeoJSONSeq (pattern_geometry.geojsonl) persistence, explicit failure taxonomy, and
memory monitoring.
"""

from collections import Counter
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

from routeranker.config import (
    BatchIntegrationConfig,
    GTFSIntegrationConfig,
    PipelineConfig,
)
from routeranker.gtfs_road_integrator import (
    GTFSRoadIntegrator,
    PatternIntegrationResult,
    StopEndpointResolver,
    _load_shapes_for_patterns,
)
from routeranker.road_graph import RoadGraphBuilder
from routeranker.route_patterns import RoutePattern, extract_urban_route_patterns
from routeranker.turn_restrictions import TurnRestrictionIndex, load_turn_restrictions_from_pbf

logger = logging.getLogger(__name__)


class CheckpointCompatibilityError(ValueError):
    """Raised when an existing checkpoint is incompatible with current dataset, population, or config."""


FAILURE_TAXONOMY = (
    "UNMATCHED_STOP",
    "LOW_CONFIDENCE_ENDPOINT",
    "UNKNOWN_TERMINAL_ACCESS",
    "POTENTIAL_TERMINAL_ACCESS",
    "NON_ROUTABLE_CONNECTOR",
    "INGRESS_NOT_ALLOWED",
    "EGRESS_NOT_ALLOWED",
    "UNREACHABLE_ROAD_SEGMENT",
    "TURN_RESTRICTION_BLOCKED",
    "UNSUPPORTED_RESTRICTION_WARNING",
    "GEOMETRY_ASSEMBLY_FAILURE",
    "DATA_VALIDATION_FAILURE",
    "OTHER",
)


def atomic_write_json(path: Path, payload: Any) -> None:
    """Atomically write JSON to disk using a temporary file and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, path)


def compute_dataset_fingerprint(
    pipeline_cfg: Optional[PipelineConfig] = None,
    pbf_path: Optional[Path] = None,
    snap_csv_path: Path = Path("outputs/stop_snap_results.csv"),
    terminal_csv_path: Path = Path("outputs/terminal_access_results.csv"),
) -> str:
    """Compute a deterministic fingerprint from source GTFS, PBF, and endpoint CSV metadata."""
    cfg = pipeline_cfg or PipelineConfig()
    pbf = Path(pbf_path) if pbf_path is not None else Path("dataset/processed/bengaluru_roads.osm.pbf")
    tracked_files = [
        cfg.gtfs_dir / "agency.txt",
        cfg.gtfs_dir / "calendar.txt",
        cfg.gtfs_dir / "routes.txt",
        cfg.gtfs_dir / "stops.txt",
        cfg.gtfs_dir / "trips.txt",
        cfg.gtfs_dir / "stop_times.txt",
        cfg.gtfs_dir / "shapes.txt",
        pbf,
        snap_csv_path,
        terminal_csv_path,
    ]
    h = hashlib.sha256()
    for fp in tracked_files:
        if fp.exists():
            st = fp.stat()
            h.update(f"{fp.as_posix()}|{st.st_size}|{int(st.st_mtime)}".encode("utf-8"))
        else:
            h.update(f"{fp.as_posix()}|MISSING".encode("utf-8"))
    return h.hexdigest()


def compute_population_fingerprint(pattern_ids: List[str]) -> str:
    """Compute SHA-256 fingerprint of the deterministically ordered selected pattern IDs."""
    h = hashlib.sha256()
    for pid in pattern_ids:
        h.update((pid + "\n").encode("utf-8"))
    return h.hexdigest()


def compute_config_fingerprint(
    batch_cfg: BatchIntegrationConfig,
    integration_cfg: GTFSIntegrationConfig,
) -> str:
    """Compute SHA-256 fingerprint of semantic integration settings (excluding batch_size/max_batches/resume)."""
    semantic = {
        "schema_version": batch_cfg.schema_version,
        "geometry_format": batch_cfg.geometry_format,
        "generate_segment_alternatives": integration_cfg.generate_segment_alternatives,
        "accept_low_confidence_snaps": integration_cfg.accept_low_confidence_snaps,
        "accept_incompatible_heading_snaps": integration_cfg.accept_incompatible_heading_snaps,
        "allow_unknown_terminal_roadside_fallback": integration_cfg.allow_unknown_terminal_roadside_fallback,
        "use_geodesic_astar": integration_cfg.use_geodesic_astar,
        "shape_coverage_tolerance_m": integration_cfg.shape_coverage_tolerance_m,
        "shape_resample_step_m": integration_cfg.shape_resample_step_m,
    }
    raw = json.dumps(semantic, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def select_batch_population(
    all_patterns: List[RoutePattern],
) -> Tuple[List[RoutePattern], List[RoutePattern], List[RoutePattern]]:
    """Deterministically partition patterns into (valid_selected, repeated_stops_excluded, invalid_excluded).

    Verifies zero duplicate pattern_ids in the selected VALID population.
    """
    ordered = sorted(all_patterns, key=lambda p: p.pattern_id)
    selected: List[RoutePattern] = []
    repeated: List[RoutePattern] = []
    invalid: List[RoutePattern] = []
    seen_selected: Set[str] = set()

    for p in ordered:
        if p.validation_status == "VALID":
            if p.pattern_id in seen_selected:
                raise ValueError(f"Duplicate VALID pattern_id detected: {p.pattern_id}")
            seen_selected.add(p.pattern_id)
            selected.append(p)
        elif p.validation_status == "VALID_WITH_REPEATED_STOPS":
            repeated.append(p)
        else:
            invalid.append(p)

    return selected, repeated, invalid


def classify_pattern_failures(res: PatternIntegrationResult) -> Tuple[List[str], List[str]]:
    """Classify route failure reasons and non-fatal warning categories using the explicit taxonomy.

    Returns:
        (failure_reasons, warning_categories)
    """
    reasons: Set[str] = set()
    warn_cats: Set[str] = set()

    if res.unsupported_restrictions_encountered:
        warn_cats.add("UNSUPPORTED_RESTRICTION_WARNING")

    if res.is_complete_route:
        return [], sorted(warn_cats)

    # 1. Inspect stop resolutions for endpoint failures
    for sr in res.stop_resolutions:
        if not sr.routable:
            if sr.snap_status == "UNMATCHED" and sr.resolution_source == "ROAD_SNAP":
                reasons.add("UNMATCHED_STOP")
            elif sr.snap_status == "LOW_CONFIDENCE" and sr.resolution_source == "ROAD_SNAP":
                reasons.add("LOW_CONFIDENCE_ENDPOINT")
            elif sr.terminal_classification == "UNKNOWN_ACCESS":
                reasons.add("UNKNOWN_TERMINAL_ACCESS")
            elif sr.terminal_classification == "POTENTIAL_ACCESS":
                reasons.add("POTENTIAL_TERMINAL_ACCESS")
            elif sr.resolution_source == "TERMINAL_CONNECTOR":
                reasons.add("NON_ROUTABLE_CONNECTOR")
            else:
                reasons.add("OTHER")

            rej = (sr.rejection_reason or "").lower()
            if "ingress" in rej:
                reasons.add("INGRESS_NOT_ALLOWED")
            if "egress" in rej:
                reasons.add("EGRESS_NOT_ALLOWED")

    # 2. Inspect segment-level failures
    for seg in res.segment_results:
        if seg.status == "SUCCESS":
            continue
        st_upper = (seg.status or "").upper()
        freason = (seg.failure_reason or "").lower()
        if st_upper in ("ORIGIN_STOP_UNRESOLVED", "DESTINATION_STOP_UNRESOLVED"):
            continue  # Already classified via stop_resolutions above
        if "ingress" in freason:
            reasons.add("INGRESS_NOT_ALLOWED")
        elif "egress" in freason:
            reasons.add("EGRESS_NOT_ALLOWED")
        elif "restriction" in freason or "turn" in freason:
            reasons.add("TURN_RESTRICTION_BLOCKED")
        elif "NO_PATH" in st_upper or "UNREACHABLE" in st_upper or "DISCONNECTED" in st_upper or "no path" in freason:
            reasons.add("UNREACHABLE_ROAD_SEGMENT")
        else:
            reasons.add("UNREACHABLE_ROAD_SEGMENT")

    # 3. Continuity or assembly failures when all segments succeeded
    if res.failed_segments == 0 and not res.endpoint_continuity_ok:
        reasons.add("GEOMETRY_ASSEMBLY_FAILURE")

    if not reasons:
        reasons.add("OTHER")

    return sorted(reasons), sorted(warn_cats)


def _build_geojson_feature(
    graph: nx.MultiDiGraph,
    pattern: RoutePattern,
    res: PatternIntegrationResult,
    provenance: str,
) -> Dict[str, Any]:
    """Assemble a GeoJSON Feature for incremental persistence without retaining geometries in memory."""
    coords_lines: List[List[List[float]]] = []

    if res.is_complete_route and res.segment_results:
        line_coords: List[List[float]] = []
        for idx, seg in enumerate(res.segment_results):
            nodes = seg.ordered_nodes if idx == 0 else seg.ordered_nodes[1:]
            for n in nodes:
                nd = graph.nodes[n]
                line_coords.append([round(float(nd["lon"]), 7), round(float(nd["lat"]), 7)])
        if len(line_coords) >= 2:
            geometry: Optional[Dict[str, Any]] = {"type": "LineString", "coordinates": line_coords}
        else:
            geometry = None
    else:
        for seg in res.segment_results:
            if seg.status == "SUCCESS" and len(seg.ordered_nodes) >= 2:
                seg_coords = [
                    [round(float(graph.nodes[n]["lon"]), 7), round(float(graph.nodes[n]["lat"]), 7)]
                    for n in seg.ordered_nodes
                ]
                coords_lines.append(seg_coords)
        if coords_lines:
            geometry = {"type": "MultiLineString", "coordinates": coords_lines}
        else:
            geometry = None

    return {
        "type": "Feature",
        "id": res.pattern_id,
        "geometry": geometry,
        "properties": {
            "pattern_id": res.pattern_id,
            "route_id": res.route_id,
            "route_short_name": res.route_short_name,
            "direction_id": res.direction_id,
            "ordered_stop_ids": pattern.ordered_stop_ids,
            "reconstructed_distance_m": res.total_road_distance_m,
            "metric_crs": "EPSG:32643",
            "geometry_crs": "EPSG:4326",
            "integration_status": res.integration_status,
            "is_complete_route": res.is_complete_route,
            "validation_status": asdict(res.validation_status) if res.validation_status else None,
            "source_provenance": provenance,
        },
    }


def _build_result_record(
    pattern: RoutePattern,
    res: PatternIntegrationResult,
    failure_reasons: List[str],
    warn_cats: List[str],
    geom_filename: str,
) -> Dict[str, Any]:
    """Build the standardized route-level JSONL record (Section 7)."""
    resolved_cnt = sum(1 for sr in res.stop_resolutions if sr.routable)
    unresolved_cnt = len(res.stop_resolutions) - resolved_cnt

    ordered_edges: List[List[Any]] = []
    for seg in res.segment_results:
        for e in seg.ordered_edges:
            ordered_edges.append([e.source_node, e.target_node, e.edge_key, e.osm_way_id, round(e.length_m, 2)])

    vs = res.validation_status
    combined_warnings = sorted(set(res.warnings) | set(warn_cats))

    return {
        "pattern_id": res.pattern_id,
        "route_id": res.route_id,
        "route_short_name": res.route_short_name,
        "direction_id": res.direction_id,
        "trip_count": res.trip_count,
        "shape_ids": pattern.shape_ids,
        "ordered_stop_ids": pattern.ordered_stop_ids,
        "stop_count": res.stop_count,
        "resolved_endpoint_count": resolved_cnt,
        "unresolved_endpoint_count": unresolved_cnt,
        "successful_segment_count": res.successful_segments,
        "failed_segment_count": res.failed_segments,
        "reconstructed_distance_m": res.total_road_distance_m,
        "total_road_edges": res.total_road_edges,
        "ordered_edge_sequence": ordered_edges,
        "route_geometry_reference": f"{geom_filename}#{res.pattern_id}",
        "integration_status": res.integration_status,
        "is_complete_route": res.is_complete_route,
        "topology_status": vs.topology_status if vs else None,
        "endpoint_status": vs.endpoint_status if vs else None,
        "geometry_status": vs.geometry_status if vs else None,
        "shape_alignment_status": vs.shape_alignment_status if vs else None,
        "restriction_status": vs.restriction_status if vs else None,
        "operational_status": vs.operational_status if vs else None,
        "has_manual_review_endpoints": vs.has_manual_review_endpoints if vs else False,
        "shape_comparison": asdict(res.shape_comparison),
        "unsupported_restrictions_encountered": res.unsupported_restrictions_encountered,
        "warnings": combined_warnings,
        "failure_reasons": failure_reasons,
        "failed_segment_details": res.failed_segment_details,
        "runtime_ms": res.runtime_ms,
    }


def _sanitize_jsonl_against_checkpoint(path: Path, valid_ids: Set[str]) -> Set[str]:
    """Remove any incomplete trailing line or uncommitted pattern_ids from a JSONL/GeoJSONL file.

    Returns the set of pattern_ids confirmed present in the file.
    """
    if not path.exists():
        return set()

    kept_lines: List[str] = []
    present_ids: Set[str] = set()
    dirty = False

    with open(path, "r", encoding="utf-8") as f:
        for raw_line in f:
            if not raw_line.endswith("\n"):
                dirty = True
                break
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError:
                dirty = True
                break
            pid = obj.get("pattern_id") or (obj.get("properties") or {}).get("pattern_id")
            if pid not in valid_ids or pid in present_ids:
                dirty = True
                continue
            present_ids.add(pid)
            kept_lines.append(stripped + "\n")

    if dirty:
        tmp = path.with_suffix(path.suffix + ".clean.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.writelines(kept_lines)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)

    return present_ids


class BatchRouteIntegrator:
    """Orchestrates controlled, resumable batch integration over VALID GTFS RoutePatterns."""

    def __init__(
        self,
        graph: nx.MultiDiGraph,
        resolver: StopEndpointResolver,
        turn_index: Optional[TurnRestrictionIndex] = None,
        batch_config: Optional[BatchIntegrationConfig] = None,
        integration_config: Optional[GTFSIntegrationConfig] = None,
        dataset_fingerprint: Optional[str] = None,
        source_provenance: str = "BMTC_GTFS + Bengaluru_OSM_PBF",
    ) -> None:
        self.graph = graph
        self.resolver = resolver
        self.turn_index = turn_index
        self.batch_cfg = batch_config or BatchIntegrationConfig()
        self.integration_cfg = integration_config or GTFSIntegrationConfig(
            generate_segment_alternatives=self.batch_cfg.generate_segment_alternatives
        )
        self.dataset_fingerprint = dataset_fingerprint or compute_dataset_fingerprint()
        self.source_provenance = source_provenance
        self.integrator = GTFSRoadIntegrator(
            graph=self.graph,
            resolver=self.resolver,
            turn_index=self.turn_index,
            config=self.integration_cfg,
        )

    def run(
        self,
        all_patterns: List[RoutePattern],
        shapes_map: Optional[Dict[str, List[Tuple[float, float]]]] = None,
    ) -> Dict[str, Any]:
        """Execute or resume controlled batch integration and export all audit deliverables."""
        if self.batch_cfg.batch_size < 1:
            raise ValueError("batch_size must be >= 1")

        t_run_start = time.perf_counter()
        proc = psutil.Process(os.getpid())
        out_dir = Path(self.batch_cfg.output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        selected, repeated_excl, invalid_excl = select_batch_population(all_patterns)
        selected_ids = [p.pattern_id for p in selected]
        pop_fp = compute_population_fingerprint(selected_ids)
        cfg_fp = compute_config_fingerprint(self.batch_cfg, self.integration_cfg)

        manifest_path = out_dir / "batch_manifest.json"
        ckpt_path = out_dir / "batch_checkpoint.json"
        results_path = out_dir / "pattern_integration_results.jsonl"
        geom_filename = "pattern_geometry.geojsonl"
        geom_path = out_dir / geom_filename

        # Write manifest (immutable population record)
        manifest = {
            "schema_version": self.batch_cfg.schema_version,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "dataset_fingerprint": self.dataset_fingerprint,
            "population_fingerprint": pop_fp,
            "config_fingerprint": cfg_fp,
            "total_pattern_population": len(all_patterns),
            "selected_batch_population": len(selected),
            "excluded_population_total": len(repeated_excl) + len(invalid_excl),
            "excluded_population_counts": {
                "VALID_WITH_REPEATED_STOPS": len(repeated_excl),
                "INVALID": len(invalid_excl),
            },
            "no_duplicate_pattern_ids": len(selected_ids) == len(set(selected_ids)),
            "selected_patterns": [
                {"pattern_id": p.pattern_id, "route_id": p.route_id, "direction_id": p.direction_id}
                for p in selected
            ],
            "excluded_repeated_stop_patterns": [
                {
                    "pattern_id": p.pattern_id,
                    "route_id": p.route_id,
                    "direction_id": p.direction_id,
                    "exclusion_reason": "VALID_WITH_REPEATED_STOPS excluded from Batch 1 baseline",
                }
                for p in repeated_excl
            ],
            "excluded_invalid_patterns": [
                {
                    "pattern_id": p.pattern_id,
                    "route_id": p.route_id,
                    "direction_id": p.direction_id,
                    "validation_status": p.validation_status,
                    "exclusion_reason": "; ".join(p.warnings) or p.validation_status,
                }
                for p in invalid_excl
            ],
        }
        atomic_write_json(manifest_path, manifest)

        completed_ids: List[str] = []
        failed_ids: List[str] = []
        batch_number = 0

        if self.batch_cfg.resume and ckpt_path.exists() and not self.batch_cfg.reprocess_completed:
            with open(ckpt_path, "r", encoding="utf-8") as f:
                ckpt = json.load(f)
            if ckpt.get("dataset_fingerprint") != self.dataset_fingerprint:
                raise CheckpointCompatibilityError("Dataset fingerprint mismatch with existing checkpoint.")
            if ckpt.get("population_fingerprint") != pop_fp:
                raise CheckpointCompatibilityError("Pattern population fingerprint mismatch with existing checkpoint.")
            if ckpt.get("config_fingerprint") != cfg_fp:
                raise CheckpointCompatibilityError("Integration configuration mismatch with existing checkpoint.")

            completed_ids = list(ckpt.get("completed_pattern_ids", []))
            failed_ids = list(ckpt.get("failed_pattern_ids", []))
            batch_number = int(ckpt.get("batch_number", 0))
            committed_set = set(completed_ids) | set(failed_ids)
            _sanitize_jsonl_against_checkpoint(results_path, committed_set)
            _sanitize_jsonl_against_checkpoint(geom_path, committed_set)
        else:
            # Fresh run or explicit reprocess: truncate incremental result/geometry files
            for p_clean in (results_path, geom_path):
                if p_clean.exists():
                    p_clean.unlink()

        processed_set = set(completed_ids) | set(failed_ids)
        pending_patterns = [p for p in selected if p.pattern_id not in processed_set]
        pending_ids = [p.pattern_id for p in pending_patterns]

        batches_executed_this_run = 0
        patterns_processed_this_run = 0
        peak_rss_mb = round(proc.memory_info().rss / (1024 * 1024), 2)

        for offset in range(0, len(pending_patterns), self.batch_cfg.batch_size):
            if self.batch_cfg.max_batches is not None and batches_executed_this_run >= self.batch_cfg.max_batches:
                break

            batch = pending_patterns[offset : offset + self.batch_cfg.batch_size]
            batch_number += 1
            batches_executed_this_run += 1

            result_lines: List[str] = []
            geom_lines: List[str] = []
            batch_completed: List[str] = []
            batch_failed: List[str] = []

            for pat in batch:
                try:
                    res = self.integrator.integrate_pattern(pat, shapes_map=shapes_map)
                    f_reasons, w_cats = classify_pattern_failures(res)
                    rec = _build_result_record(pat, res, f_reasons, w_cats, geom_filename)
                    feat = _build_geojson_feature(self.graph, pat, res, self.source_provenance)

                    result_lines.append(json.dumps(rec) + "\n")
                    geom_lines.append(json.dumps(feat) + "\n")

                    if res.is_complete_route:
                        batch_completed.append(pat.pattern_id)
                    else:
                        batch_failed.append(pat.pattern_id)
                except Exception as exc:
                    err_rec = {
                        "pattern_id": pat.pattern_id,
                        "route_id": pat.route_id,
                        "route_short_name": pat.route_short_name,
                        "direction_id": pat.direction_id,
                        "trip_count": pat.trip_count,
                        "shape_ids": pat.shape_ids,
                        "ordered_stop_ids": pat.ordered_stop_ids,
                        "stop_count": pat.stop_count,
                        "resolved_endpoint_count": 0,
                        "unresolved_endpoint_count": pat.stop_count,
                        "successful_segment_count": 0,
                        "failed_segment_count": max(0, pat.stop_count - 1),
                        "reconstructed_distance_m": 0.0,
                        "total_road_edges": 0,
                        "ordered_edge_sequence": [],
                        "route_geometry_reference": f"{geom_filename}#{pat.pattern_id}",
                        "integration_status": "INCOMPLETE_ROUTE",
                        "is_complete_route": False,
                        "topology_status": "INCOMPLETE_TOPOLOGY",
                        "endpoint_status": "HAS_UNRESOLVED_ENDPOINTS",
                        "geometry_status": "DISCONTINUOUS_OR_MISSING",
                        "shape_alignment_status": "UNAVAILABLE",
                        "restriction_status": "DISABLED",
                        "operational_status": "NOT_OPERATIONALLY_VALIDATED",
                        "has_manual_review_endpoints": False,
                        "shape_comparison": {"status": "INCOMPLETE_ROUTE_SKIPPED"},
                        "unsupported_restrictions_encountered": [],
                        "warnings": [f"Unhandled exception: {exc}"],
                        "failure_reasons": ["OTHER"],
                        "failed_segment_details": [{"reason": str(exc)}],
                        "runtime_ms": 0.0,
                    }
                    result_lines.append(json.dumps(err_rec) + "\n")
                    geom_lines.append(
                        json.dumps(
                            {
                                "type": "Feature",
                                "id": pat.pattern_id,
                                "geometry": None,
                                "properties": {
                                    "pattern_id": pat.pattern_id,
                                    "route_id": pat.route_id,
                                    "direction_id": pat.direction_id,
                                    "is_complete_route": False,
                                    "source_provenance": self.source_provenance,
                                },
                            }
                        )
                        + "\n"
                    )
                    batch_failed.append(pat.pattern_id)

                patterns_processed_this_run += 1

            # Append batch lines and fsync BEFORE updating checkpoint
            with open(results_path, "a", encoding="utf-8") as rf:
                rf.writelines(result_lines)
                rf.flush()
                os.fsync(rf.fileno())
            with open(geom_path, "a", encoding="utf-8") as gf:
                gf.writelines(geom_lines)
                gf.flush()
                os.fsync(gf.fileno())

            completed_ids.extend(batch_completed)
            failed_ids.extend(batch_failed)
            processed_now = set(completed_ids) | set(failed_ids)
            pending_ids = [pid for pid in selected_ids if pid not in processed_now]

            rss_now = round(proc.memory_info().rss / (1024 * 1024), 2)
            peak_rss_mb = max(peak_rss_mb, rss_now)

            ckpt_payload = {
                "schema_version": self.batch_cfg.schema_version,
                "dataset_fingerprint": self.dataset_fingerprint,
                "population_fingerprint": pop_fp,
                "config_fingerprint": cfg_fp,
                "integration_config": asdict(self.integration_cfg),
                "batch_number": batch_number,
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "completed_pattern_ids": completed_ids,
                "failed_pattern_ids": failed_ids,
                "pending_pattern_ids": pending_ids,
            }
            atomic_write_json(ckpt_path, ckpt_payload)

            progress_payload = {
                "batch_number": batch_number,
                "total_selected": len(selected_ids),
                "completed_count": len(completed_ids),
                "failed_count": len(failed_ids),
                "pending_count": len(pending_ids),
                "completion_pct": round((len(processed_now) / len(selected_ids)) * 100.0, 2) if selected_ids else 100.0,
                "peak_rss_mb": peak_rss_mb,
                "elapsed_sec": round(time.perf_counter() - t_run_start, 2),
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            }
            atomic_write_json(out_dir / "batch_progress.json", progress_payload)
            logger.info(
                f"Batch {batch_number}: +{len(batch_completed)} complete, +{len(batch_failed)} incomplete/failed | "
                f"Total {len(processed_now)}/{len(selected_ids)} ({progress_payload['completion_pct']}%) | "
                f"RSS={rss_now} MB"
            )

        # Ensure checkpoint exists even if 0 patterns pending
        if not ckpt_path.exists():
            atomic_write_json(
                ckpt_path,
                {
                    "schema_version": self.batch_cfg.schema_version,
                    "dataset_fingerprint": self.dataset_fingerprint,
                    "population_fingerprint": pop_fp,
                    "config_fingerprint": cfg_fp,
                    "integration_config": asdict(self.integration_cfg),
                    "batch_number": batch_number,
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                    "completed_pattern_ids": completed_ids,
                    "failed_pattern_ids": failed_ids,
                    "pending_pattern_ids": pending_ids,
                },
            )

        # Stream-aggregate summaries from persisted JSONL without holding all geometries in memory
        summary, failure_audit, shape_summary = _aggregate_batch_summaries(
            results_path=results_path,
            total_selected=len(selected_ids),
            pending_count=len(pending_ids),
            batches_executed_this_run=batches_executed_this_run,
            patterns_processed_this_run=patterns_processed_this_run,
            peak_rss_mb=peak_rss_mb,
            elapsed_sec=round(time.perf_counter() - t_run_start, 2),
        )
        atomic_write_json(out_dir / "batch_summary.json", summary)
        atomic_write_json(out_dir / "batch_failure_audit.json", failure_audit)
        atomic_write_json(out_dir / "batch_shape_comparison_summary.json", shape_summary)

        return summary


def _aggregate_batch_summaries(
    results_path: Path,
    total_selected: int,
    pending_count: int,
    batches_executed_this_run: int,
    patterns_processed_this_run: int,
    peak_rss_mb: float,
    elapsed_sec: float,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """Stream-aggregate batch_summary.json, batch_failure_audit.json, and batch_shape_comparison_summary.json."""
    total_persisted = 0
    complete_cnt = 0
    incomplete_cnt = 0
    total_dist_m = 0.0
    total_edges = 0
    total_resolved_ep = 0
    total_unresolved_ep = 0
    manual_rev_patterns = 0
    runtimes: List[float] = []

    dim_counts: Dict[str, Counter] = {
        "topology_status": Counter(),
        "endpoint_status": Counter(),
        "geometry_status": Counter(),
        "shape_alignment_status": Counter(),
        "restriction_status": Counter(),
        "operational_status": Counter(),
    }
    failure_cat_counts: Counter = Counter()
    warning_counts: Counter = Counter()
    sample_failures: Dict[str, List[str]] = {}

    shape_status_counts: Counter = Counter()
    sh_lens: List[float] = []
    rd_lens: List[float] = []
    sh_covs: List[float] = []
    rd_covs: List[float] = []
    mean_devs: List[float] = []
    med_devs: List[float] = []
    p95_devs: List[float] = []
    max_devs: List[float] = []
    rep_dists: List[float] = []
    large_gap_cnt = 0
    backtrack_cnt = 0
    reversed_cnt = 0

    if results_path.exists():
        with open(results_path, "r", encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                rec = json.loads(s)
                total_persisted += 1
                if rec.get("is_complete_route"):
                    complete_cnt += 1
                    total_dist_m += float(rec.get("reconstructed_distance_m") or 0.0)
                    total_edges += int(rec.get("total_road_edges") or 0)
                else:
                    incomplete_cnt += 1

                total_resolved_ep += int(rec.get("resolved_endpoint_count") or 0)
                total_unresolved_ep += int(rec.get("unresolved_endpoint_count") or 0)
                if rec.get("has_manual_review_endpoints"):
                    manual_rev_patterns += 1
                runtimes.append(float(rec.get("runtime_ms") or 0.0))

                for k, ctr in dim_counts.items():
                    ctr[str(rec.get(k))] += 1

                for w in rec.get("warnings") or []:
                    if w in FAILURE_TAXONOMY:
                        warning_counts[w] += 1

                for fr in rec.get("failure_reasons") or []:
                    failure_cat_counts[fr] += 1
                    sample_failures.setdefault(fr, [])
                    if len(sample_failures[fr]) < 10:
                        sample_failures[fr].append(rec["pattern_id"])

                sc = rec.get("shape_comparison") or {}
                sc_st = str(sc.get("status"))
                shape_status_counts[sc_st] += 1
                if sc_st == "COMPARED":
                    sh_lens.append(float(sc["gtfs_shape_length_m"]))
                    rd_lens.append(float(sc["reconstructed_road_length_m"]))
                    sh_covs.append(float(sc["shape_coverage_by_road_pct"]))
                    rd_covs.append(float(sc["road_coverage_by_shape_pct"]))
                    mean_devs.append(float(sc["mean_deviation_m"]))
                    med_devs.append(float(sc["median_deviation_m"]))
                    p95_devs.append(float(sc["p95_deviation_m"]))
                    max_devs.append(float(sc["max_deviation_m"]))
                    rep_dists.append(float(sc.get("repeated_physical_distance_m") or 0.0))
                    if sc.get("has_large_gap"):
                        large_gap_cnt += 1
                    if sc.get("has_redundant_loop_or_backtrack"):
                        backtrack_cnt += 1
                    if sc.get("has_reversed_progression"):
                        reversed_cnt += 1

    rt_arr = np.array(runtimes, dtype=np.float64) if runtimes else np.array([0.0])
    summary = {
        "total_selected_population": total_selected,
        "persisted_results_count": total_persisted,
        "pending_count": pending_count,
        "is_batch_complete": pending_count == 0 and total_persisted == total_selected,
        "complete_routes_count": complete_cnt,
        "incomplete_routes_count": incomplete_cnt,
        "complete_rate_pct": round((complete_cnt / total_persisted) * 100.0, 2) if total_persisted else 0.0,
        "total_reconstructed_distance_km": round(total_dist_m / 1000.0, 2),
        "total_reconstructed_edges": total_edges,
        "endpoint_stats": {
            "total_resolved_endpoint_instances": total_resolved_ep,
            "total_unresolved_endpoint_instances": total_unresolved_ep,
            "patterns_with_manual_review_endpoints": manual_rev_patterns,
        },
        "validation_dimension_counts": {k: dict(v) for k, v in dim_counts.items()},
        "runtime_ms_stats": {
            "mean": round(float(np.mean(rt_arr)), 2),
            "median": round(float(np.median(rt_arr)), 2),
            "p95": round(float(np.percentile(rt_arr, 95)), 2),
            "max": round(float(np.max(rt_arr)), 2),
            "total_pattern_ms": round(float(np.sum(rt_arr)), 2),
        },
        "last_run_stats": {
            "batches_executed_this_run": batches_executed_this_run,
            "patterns_processed_this_run": patterns_processed_this_run,
            "elapsed_sec": elapsed_sec,
            "peak_rss_mb": peak_rss_mb,
        },
    }

    failure_audit = {
        "total_incomplete_patterns": incomplete_cnt,
        "failure_category_counts": dict(sorted(failure_cat_counts.items(), key=lambda x: (-x[1], x[0]))),
        "warning_category_counts": dict(sorted(warning_counts.items(), key=lambda x: (-x[1], x[0]))),
        "sample_pattern_ids_by_category": sample_failures,
    }

    def _stats(vals: List[float]) -> Dict[str, Optional[float]]:
        if not vals:
            return {"mean": None, "median": None, "p95": None, "max": None}
        a = np.array(vals, dtype=np.float64)
        return {
            "mean": round(float(np.mean(a)), 2),
            "median": round(float(np.median(a)), 2),
            "p95": round(float(np.percentile(a, 95)), 2),
            "max": round(float(np.max(a)), 2),
        }

    shape_summary = {
        "shape_status_counts": dict(shape_status_counts),
        "compared_patterns_count": len(sh_lens),
        "gtfs_shape_length_m": _stats(sh_lens),
        "reconstructed_road_length_m": _stats(rd_lens),
        "shape_coverage_by_road_pct": _stats(sh_covs),
        "road_coverage_by_shape_pct": _stats(rd_covs),
        "mean_deviation_m": _stats(mean_devs),
        "median_deviation_m": _stats(med_devs),
        "p95_deviation_m": _stats(p95_devs),
        "max_deviation_m": _stats(max_devs),
        "repeated_physical_distance_m": _stats(rep_dists),
        "patterns_with_large_gap": large_gap_cnt,
        "patterns_with_redundant_loop_or_backtrack": backtrack_cnt,
        "patterns_with_reversed_progression": reversed_cnt,
    }
    return summary, failure_audit, shape_summary


def run_bengaluru_batch_integration(
    batch_size: int = 25,
    max_batches: Optional[int] = None,
    resume: bool = True,
    output_dir: Path = Path("outputs/batch_integration"),
    pbf_path: Path = Path("dataset/processed/bengaluru_roads.osm.pbf"),
) -> Dict[str, Any]:
    """Load Bengaluru road graph, turn restrictions, GTFS patterns, and shapes once, then run batch integration."""
    pipeline_cfg = PipelineConfig()
    batch_cfg = BatchIntegrationConfig(
        batch_size=batch_size,
        output_dir=Path(output_dir),
        max_batches=max_batches,
        resume=resume,
        generate_segment_alternatives=False,
    )
    integration_cfg = GTFSIntegrationConfig(generate_segment_alternatives=False)

    all_patterns, _ = extract_urban_route_patterns(pipeline_cfg, output_summary_path=None)
    selected, _, _ = select_batch_population(all_patterns)
    needed_shapes = {sh for p in selected for sh in p.shape_ids}
    shapes_map = _load_shapes_for_patterns(pipeline_cfg.gtfs_dir, needed_shapes)

    turn_index = load_turn_restrictions_from_pbf(pbf_path)
    graph, _, _, _ = RoadGraphBuilder().build_from_pbf(pbf_path)
    resolver = StopEndpointResolver.from_csv_files(graph)

    runner = BatchRouteIntegrator(
        graph=graph,
        resolver=resolver,
        turn_index=turn_index,
        batch_config=batch_cfg,
        integration_config=integration_cfg,
        dataset_fingerprint=compute_dataset_fingerprint(pipeline_cfg, pbf_path),
    )
    return runner.run(all_patterns, shapes_map=shapes_map)

