"""Network quality assessment and targeted remediation module (Milestone 3, Task 3.6.4).

Performs additive, deterministic, non-destructive QA across five workstreams:
- Workstream A: Terminal-access remediation for the 83 stops with valid HIGH/MEDIUM
  road snaps blocked by POTENTIAL_ACCESS or UNKNOWN_ACCESS terminal classifications.
- Workstream B: Route geometry quality audit (corrupted GTFS shapes, loops/backtracking,
  reversed progression, large gaps, and skipped comparisons).
- Workstream C: Repeated-stop pattern audit (110 VALID_WITH_REPEATED_STOPS patterns).
- Workstream D: Turn-restriction and routing-compliance audit (204 via-way, 10 malformed,
  229 supported via-node).
- Workstream E: Consolidated quality-controlled dataset (7,263 VALID patterns) with
  explicit quality-control decisions and fingerprinted manifest.
"""

from collections import Counter, defaultdict
import csv
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
import psutil

from routeranker.batch_integrator import (
    atomic_write_json,
    compute_dataset_fingerprint,
)
from routeranker.config import NetworkQualityConfig, PipelineConfig
from routeranker.route_patterns import RoutePattern, extract_urban_route_patterns
from routeranker.stop_snapper import wgs84_to_utm43n
from routeranker.turn_restrictions import (
    ONLY_RESTRICTION_TYPES,
    ParsedTurnRestriction,
    load_turn_restrictions_from_pbf,
)

logger = logging.getLogger(__name__)


def _atomic_write_csv(path: Path, fieldnames: List[str], rows: List[Dict[str, Any]]) -> None:
    """Atomically write a CSV file using a temporary file and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, path)


def _file_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of a file (or MISSING sentinel)."""
    if not path.exists():
        return "MISSING"
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def compute_qa_config_fingerprint(cfg: NetworkQualityConfig) -> str:
    """Compute deterministic SHA-256 fingerprint of NetworkQualityConfig thresholds."""
    payload = {
        "schema_version": cfg.schema_version,
        "max_plausible_shape_length_m": cfg.max_plausible_shape_length_m,
        "max_shape_point_jump_m": cfg.max_shape_point_jump_m,
        "min_valid_shape_length_m": cfg.min_valid_shape_length_m,
        "max_shape_length_ratio": cfg.max_shape_length_ratio,
        "min_shape_length_ratio": cfg.min_shape_length_ratio,
        "large_gap_threshold_m": cfg.large_gap_threshold_m,
        "extreme_gap_threshold_m": cfg.extreme_gap_threshold_m,
        "excessive_backtrack_distance_m": cfg.excessive_backtrack_distance_m,
        "max_backtrack_ratio": cfg.max_backtrack_ratio,
        "min_pass_coverage_pct": cfg.min_pass_coverage_pct,
        "min_review_coverage_pct": cfg.min_review_coverage_pct,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


# =============================================================================
# Workstream A — Terminal Access Remediation
# =============================================================================

TERMINAL_REMEDIATION_CATEGORIES = (
    "VERIFIED_ACCESS",
    "VERIFIED_INGRESS_ONLY",
    "VERIFIED_EGRESS_ONLY",
    "POTENTIAL_ACCESS_REQUIRES_REVIEW",
    "UNKNOWN_ACCESS",
    "REJECTED_ACCESS",
)


def classify_terminal_remediation_candidate(
    snap_row: Dict[str, str],
    term_row: Dict[str, str],
) -> Dict[str, Any]:
    """Classify one stop with valid HIGH/MEDIUM road snap but unresolved terminal access.

    Conservative evidence policy:
    - Never promotes a stop to VERIFIED_ACCESS merely because a nearby road snap exists.
    - Explicit `private` / `restricted_access:private` without bus/psv exemption -> REJECTED_ACCESS.
    - Unverified offstreet/roadside bay (`UNKNOWN_ACCESS`) -> UNKNOWN_ACCESS (unresolved).
    - Disconnected internal road with `none` restriction (`POTENTIAL_ACCESS`) -> POTENTIAL_ACCESS_REQUIRES_REVIEW.
    - Only if explicit public/bus/psv permission AND verified entrance/connected graph topology exist
      would a candidate be promoted (with directional ingress/egress checks).
    """
    stop_id = term_row["stop_id"]
    snap_status = snap_row.get("matching_status", "")
    term_cls = term_row.get("access_classification", "")
    access_restr = (term_row.get("access_restrictions") or "").strip().lower()
    evidence_desc = term_row.get("evidence_description") or ""
    routable_orig = term_row.get("routable") == "True"

    top_cands = snap_row.get("top_candidates_json") or "[]"
    try:
        parsed_cands = json.loads(top_cands)
        competing_count = len(parsed_cands)
    except json.JSONDecodeError:
        competing_count = 0

    has_bus_exemption = ("bus=yes" in access_restr) or ("psv=yes" in access_restr)
    has_private_restr = ("private" in access_restr) and not has_bus_exemption
    has_entrance = bool(term_row.get("entrance_node_id"))
    has_pub_way = bool(term_row.get("public_road_osm_way_id"))

    if has_private_restr:
        remediation_cls = "REJECTED_ACCESS"
        allows_ingress = False
        allows_egress = False
        confidence = "HIGH"
        manual_review = True
        rationale = (
            f"Internal OSM way carries explicit private restriction ({access_restr}) without bus/psv exemption; "
            f"cannot promote despite {snap_status} nearby road snap at {snap_row.get('snap_distance_m')} m."
        )
    elif term_cls == "UNKNOWN_ACCESS":
        remediation_cls = "UNKNOWN_ACCESS"
        allows_ingress = False
        allows_egress = False
        confidence = "LOW"
        manual_review = True
        rationale = (
            f"Terminal/offstreet bay lacks internal road or gate evidence ({access_restr}); "
            f"nearby {snap_status} road snap (way {snap_row.get('osm_way_id')}, {snap_row.get('snap_distance_m')} m) "
            f"cannot be auto-promoted without field/entrance verification."
        )
    elif term_cls == "POTENTIAL_ACCESS":
        if has_entrance and has_pub_way and not has_private_restr:
            remediation_cls = "VERIFIED_ACCESS"
            allows_ingress = True
            allows_egress = True
            confidence = "MEDIUM"
            manual_review = True
            rationale = "Verified entrance node and unrestricted public road link present."
        else:
            remediation_cls = "POTENTIAL_ACCESS_REQUIRES_REVIEW"
            allows_ingress = False
            allows_egress = False
            confidence = "LOW"
            manual_review = True
            rationale = (
                f"Internal road has no private restriction ({access_restr}) but is disconnected from public road graph; "
                f"requires manual review against {snap_status} road snap (way {snap_row.get('osm_way_id')}, "
                f"dist={snap_row.get('snap_distance_m')} m)."
            )
    else:
        remediation_cls = "UNKNOWN_ACCESS"
        allows_ingress = False
        allows_egress = False
        confidence = "LOW"
        manual_review = True
        rationale = f"Unresolved terminal classification {term_cls} preserved as unresolved."

    return {
        "stop_id": stop_id,
        "stop_name": term_row.get("stop_name") or snap_row.get("stop_name") or "",
        "stop_lat": float(term_row.get("stop_lat") or snap_row.get("stop_lat") or 0.0),
        "stop_lon": float(term_row.get("stop_lon") or snap_row.get("stop_lon") or 0.0),
        "road_snap_status": snap_status,
        "road_snap_osm_way_id": snap_row.get("osm_way_id") or "",
        "road_snap_lat": snap_row.get("proj_lat") or "",
        "road_snap_lon": snap_row.get("proj_lon") or "",
        "road_snap_distance_m": float(snap_row["snap_distance_m"]) if snap_row.get("snap_distance_m") else None,
        "directional_compatibility": snap_row.get("directional_compatibility") or "",
        "competing_road_candidates_count": competing_count,
        "original_terminal_classification": term_cls,
        "original_routable": routable_orig,
        "connector_id": term_row.get("connector_id") or "",
        "connector_geometry_wkt": term_row.get("connector_geometry_wkt") or "",
        "connector_length_m": float(term_row["connector_length_m"]) if term_row.get("connector_length_m") else None,
        "source_node_id": term_row.get("source_node_id") or "",
        "target_node_id": term_row.get("target_node_id") or "",
        "access_restrictions": term_row.get("access_restrictions") or "",
        "candidate_entrances_count": int(term_row.get("candidate_entrances_count") or 0),
        "existing_evidence": evidence_desc,
        "remediation_classification": remediation_cls,
        "allows_ingress": allows_ingress,
        "allows_egress": allows_egress,
        "remediated_routable": remediation_cls in ("VERIFIED_ACCESS", "VERIFIED_INGRESS_ONLY", "VERIFIED_EGRESS_ONLY"),
        "confidence": confidence,
        "manual_review_required": manual_review,
        "classification_rationale": rationale,
    }


def run_terminal_access_remediation(
    snap_csv_path: Path,
    terminal_csv_path: Path,
    output_dir: Path,
) -> Dict[str, Any]:
    """Audit and classify all 83 stops with valid HIGH/MEDIUM snaps blocked by unresolved terminal access."""
    with open(snap_csv_path, "r", encoding="utf-8") as f:
        snaps = {r["stop_id"]: r for r in csv.DictReader(f)}
    with open(terminal_csv_path, "r", encoding="utf-8") as f:
        terms = {r["stop_id"]: r for r in csv.DictReader(f)}

    records: List[Dict[str, Any]] = []
    for sid in sorted(terms.keys()):
        tr_row = terms[sid]
        sn_row = snaps.get(sid)
        if (
            sn_row is not None
            and sn_row.get("matching_status") in ("HIGH_CONFIDENCE", "MEDIUM_CONFIDENCE")
            and tr_row.get("routable") != "True"
        ):
            records.append(classify_terminal_remediation_candidate(sn_row, tr_row))

    cat_counts = Counter(r["remediation_classification"] for r in records)
    orig_counts = Counter(r["original_terminal_classification"] for r in records)
    promoted_cnt = sum(1 for r in records if r["remediated_routable"])

    summary = {
        "total_targeted_stops": len(records),
        "remediated_routable_count": promoted_cnt,
        "unresolved_or_rejected_count": len(records) - promoted_cnt,
        "counts_by_remediation_classification": dict(sorted(cat_counts.items())),
        "counts_by_original_classification": dict(sorted(orig_counts.items())),
        "records": records,
    }

    out_json = output_dir / "terminal_access_remediation.json"
    out_csv = output_dir / "terminal_access_remediation.csv"
    atomic_write_json(out_json, summary)

    fieldnames = list(records[0].keys()) if records else ["stop_id", "remediation_classification"]
    _atomic_write_csv(out_csv, fieldnames, records)
    return summary


# =============================================================================
# Workstream B — Route Geometry Quality Audit
# =============================================================================


def audit_gtfs_shapes(
    shapes_txt_path: Path,
    needed_shape_ids: Set[str],
    cfg: NetworkQualityConfig,
) -> Dict[str, Dict[str, Any]]:
    """Audit raw GTFS shapes.txt polylines for corruption, extreme jumps, duplicates, and bounds."""
    raw: Dict[str, List[Tuple[int, float, float]]] = defaultdict(list)
    if shapes_txt_path.exists():
        with open(shapes_txt_path, "r", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                sh = row["shape_id"]
                if sh in needed_shape_ids:
                    try:
                        seq = int(row["shape_pt_sequence"])
                        lat = float(row["shape_pt_lat"])
                        lon = float(row["shape_pt_lon"])
                        raw[sh].append((seq, lat, lon))
                    except (KeyError, ValueError):
                        raw[sh].append((-1, float("nan"), float("nan")))

    audits: Dict[str, Dict[str, Any]] = {}
    for sh_id in sorted(needed_shape_ids):
        pts = raw.get(sh_id, [])
        if len(pts) < 2:
            audits[sh_id] = {
                "shape_id": sh_id,
                "is_corrupt": True,
                "issues": ["MISSING_OR_INSUFFICIENT_SHAPE_POINTS"],
                "point_count": len(pts),
                "max_point_jump_m": 0.0,
                "computed_length_m": 0.0,
            }
            continue

        pts_sorted = sorted(pts, key=lambda x: x[0])
        lats = np.array([p[1] for p in pts_sorted], dtype=np.float64)
        lons = np.array([p[2] for p in pts_sorted], dtype=np.float64)
        issues: List[str] = []

        if np.any(np.isnan(lats)) or np.any(np.isnan(lons)):
            issues.append("INVALID_NAN_COORDINATES")
        elif np.any((lats < 10.0) | (lats > 16.0) | (lons < 74.0) | (lons > 81.0)):
            issues.append("OUT_OF_REGION_COORDINATES")

        seq_nums = [p[0] for p in pts_sorted]
        if len(seq_nums) != len(set(seq_nums)):
            issues.append("DUPLICATE_SHAPE_SEQUENCE")

        if not issues or issues == ["DUPLICATE_SHAPE_SEQUENCE"]:
            e, n = wgs84_to_utm43n(lats, lons)
            de = np.diff(e)
            dn = np.diff(n)
            seg_lens = np.hypot(de, dn)
            total_len = float(np.sum(seg_lens))
            max_jump = float(np.max(seg_lens)) if len(seg_lens) else 0.0
            dup_coords = int(np.sum(seg_lens < 1e-6))

            if max_jump > cfg.max_shape_point_jump_m:
                issues.append(f"IMPLAUSIBLE_POINT_JUMP_{round(max_jump, 1)}M")
            if total_len > cfg.max_plausible_shape_length_m:
                issues.append(f"EXTREME_SHAPE_LENGTH_{round(total_len, 1)}M")
            if total_len < cfg.min_valid_shape_length_m:
                issues.append("DEGENERATE_SHORT_SHAPE")
            if dup_coords > max(5, len(pts_sorted) // 2):
                issues.append("EXCESSIVE_DUPLICATE_COORDINATES")
        else:
            total_len = 0.0
            max_jump = 0.0

        is_corrupt = any(
            x.startswith(("INVALID_", "OUT_OF_REGION", "IMPLAUSIBLE_POINT_JUMP", "EXTREME_SHAPE_LENGTH", "DEGENERATE_SHORT", "MISSING_"))
            for x in issues
        )
        audits[sh_id] = {
            "shape_id": sh_id,
            "is_corrupt": is_corrupt,
            "issues": issues,
            "point_count": len(pts_sorted),
            "max_point_jump_m": round(max_jump, 2),
            "computed_length_m": round(total_len, 2),
        }
    return audits


def classify_geometry_record(
    rec: Dict[str, Any],
    shape_audit: Optional[Dict[str, Any]],
    cfg: NetworkQualityConfig,
) -> Dict[str, Any]:
    """Classify a Task 3.6.3 pattern integration record into Workstream B4 categories."""
    pid = rec["pattern_id"]
    is_complete = bool(rec.get("is_complete_route"))
    sc = rec.get("shape_comparison") or {}
    sc_status = sc.get("status")
    road_len = float(rec.get("reconstructed_distance_m") or 0.0)
    sh_len = sc.get("gtfs_shape_length_m")
    len_ratio = sc.get("length_ratio")
    sh_cov = sc.get("shape_coverage_by_road_pct")
    rd_cov = sc.get("road_coverage_by_shape_pct")
    max_dev = sc.get("max_deviation_m")
    sh_max_dev = sc.get("shape_to_road_max_m")
    rep_dist = float(sc.get("repeated_physical_distance_m") or 0.0)
    has_backtrack = bool(sc.get("has_redundant_loop_or_backtrack"))
    has_reversed = bool(sc.get("has_reversed_progression"))
    has_large_gap = bool(sc.get("has_large_gap"))

    reasons: List[str] = []
    loop_type = "NONE"
    rev_type = "NONE"

    if not is_complete or sc_status != "COMPARED":
        reasons.append("INCOMPLETE_ROUTE_OR_NO_SHAPE_COMPARISON" if not is_complete else f"SHAPE_STATUS_{sc_status}")
        return {
            "pattern_id": pid,
            "route_id": rec["route_id"],
            "direction_id": rec.get("direction_id"),
            "is_complete_route": is_complete,
            "shape_id": sc.get("shape_id"),
            "geometry_classification": "INSUFFICIENT_GEOMETRY_EVIDENCE",
            "loop_backtrack_classification": "NOT_EVALUATED",
            "reversed_progression_classification": "NOT_EVALUATED",
            "has_corrupt_source_shape": bool(shape_audit and shape_audit.get("is_corrupt")),
            "has_large_gap": has_large_gap,
            "gtfs_shape_length_m": sh_len,
            "reconstructed_distance_m": road_len,
            "length_ratio": len_ratio,
            "shape_coverage_by_road_pct": sh_cov,
            "road_coverage_by_shape_pct": rd_cov,
            "repeated_physical_distance_m": rep_dist,
            "reasons": ";".join(reasons),
        }

    # Check source shape corruption first
    corrupt_shape = bool(shape_audit and shape_audit.get("is_corrupt"))
    if corrupt_shape:
        reasons.extend(shape_audit["issues"])

    # Classify loop/backtrack nuance
    backtrack_ratio = (rep_dist / road_len) if road_len > 0 else 0.0
    if has_backtrack:
        if rep_dist > cfg.excessive_backtrack_distance_m or backtrack_ratio > cfg.max_backtrack_ratio:
            loop_type = "EXCESSIVE_BACKTRACK_OR_LOOP"
            reasons.append(f"REPEATED_PHYS_DIST_{round(rep_dist, 1)}M")
        elif len_ratio is not None and len_ratio > cfg.max_shape_length_ratio:
            loop_type = "DETOUR_LENGTH_INFLATION"
            reasons.append(f"LENGTH_RATIO_{len_ratio}")
        else:
            loop_type = "MINOR_DIVIDED_CARRIAGEWAY_OR_TERMINAL_TURN"

    # Classify reversed progression nuance (note: 10m resampled projection jump >50m often occurs on U-turns/loops or opposite-direction shape)
    if has_reversed:
        if (sh_cov or 0.0) >= cfg.min_pass_coverage_pct and (rd_cov or 0.0) >= cfg.min_pass_coverage_pct:
            rev_type = "PROJECTION_JUMP_ON_ALIGNED_LOOP_OR_DIVIDED_ROAD"
        else:
            rev_type = "REVERSED_SHAPE_OR_ORIENTATION_MISMATCH"
            reasons.append("LOW_COVERAGE_WITH_REVERSED_PROJECTION")

    # Classify large gap nuance
    eff_max_gap = max(float(max_dev or 0.0), float(sh_max_dev or 0.0))
    if has_large_gap and eff_max_gap > cfg.extreme_gap_threshold_m:
        reasons.append(f"EXTREME_GAP_{round(eff_max_gap, 1)}M")

    # Final B4 classification precedence
    if corrupt_shape:
        geom_cls = "INVALID_SOURCE_GEOMETRY"
    elif (
        (sh_cov or 0.0) < cfg.min_review_coverage_pct
        or (rd_cov or 0.0) < cfg.min_review_coverage_pct
        or (len_ratio is not None and (len_ratio > cfg.max_shape_length_ratio or len_ratio < cfg.min_shape_length_ratio))
        or loop_type == "EXCESSIVE_BACKTRACK_OR_LOOP"
    ):
        geom_cls = "SUSPECTED_RECONSTRUCTION_ERROR"
        if not reasons:
            reasons.append("LOW_BIDIRECTIONAL_COVERAGE_OR_RATIO")
    elif has_backtrack or has_reversed or has_large_gap or (sh_cov or 0.0) < cfg.min_pass_coverage_pct or (rd_cov or 0.0) < cfg.min_pass_coverage_pct:
        geom_cls = "PASS_WITH_REVIEW"
        if not reasons:
            reasons.append("MODERATE_GAP_OR_MINOR_BACKTRACK")
    else:
        geom_cls = "PASS"
        reasons.append("CLEAN_BIDIRECTIONAL_ALIGNMENT")

    return {
        "pattern_id": pid,
        "route_id": rec["route_id"],
        "direction_id": rec.get("direction_id"),
        "is_complete_route": is_complete,
        "shape_id": sc.get("shape_id"),
        "geometry_classification": geom_cls,
        "loop_backtrack_classification": loop_type,
        "reversed_progression_classification": rev_type,
        "has_corrupt_source_shape": corrupt_shape,
        "has_large_gap": has_large_gap,
        "gtfs_shape_length_m": sh_len,
        "reconstructed_distance_m": road_len,
        "length_ratio": len_ratio,
        "shape_coverage_by_road_pct": sh_cov,
        "road_coverage_by_shape_pct": rd_cov,
        "repeated_physical_distance_m": rep_dist,
        "reasons": ";".join(sorted(set(reasons))),
    }


def run_geometry_quality_audit(
    batch_results_jsonl: Path,
    batch_geom_geojsonl: Path,
    shapes_txt_path: Path,
    output_dir: Path,
    cfg: NetworkQualityConfig,
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """Stream-audit all 7,263 integrated patterns and export Workstream B deliverables."""
    # First pass: collect needed shape IDs
    needed_shapes: Set[str] = set()
    with open(batch_results_jsonl, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            sh = (rec.get("shape_comparison") or {}).get("shape_id")
            if sh:
                needed_shapes.add(sh)

    shape_audits = audit_gtfs_shapes(shapes_txt_path, needed_shapes, cfg)

    audit_rows: List[Dict[str, Any]] = []
    by_pid: Dict[str, Dict[str, Any]] = {}
    example_pids: Set[str] = set()

    with open(batch_results_jsonl, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            sh_id = (rec.get("shape_comparison") or {}).get("shape_id")
            sh_aud = shape_audits.get(sh_id) if sh_id else None
            row = classify_geometry_record(rec, sh_aud, cfg)
            audit_rows.append(row)
            by_pid[row["pattern_id"]] = row

            if row["geometry_classification"] in ("INVALID_SOURCE_GEOMETRY", "SUSPECTED_RECONSTRUCTION_ERROR") and len(example_pids) < 50:
                example_pids.add(row["pattern_id"])

    # Export anomaly geometry examples by streaming pattern_geometry.geojsonl
    ex_path = output_dir / "geometry_anomaly_examples.geojsonl"
    tmp_ex = ex_path.with_suffix(".geojsonl.tmp")
    with open(tmp_ex, "w", encoding="utf-8") as out_f:
        if batch_geom_geojsonl.exists():
            with open(batch_geom_geojsonl, "r", encoding="utf-8") as gf:
                for line in gf:
                    if not line.strip():
                        continue
                    feat = json.loads(line)
                    pid = feat.get("id") or (feat.get("properties") or {}).get("pattern_id")
                    if pid in example_pids:
                        feat["properties"]["geometry_audit"] = by_pid[pid]
                        out_f.write(json.dumps(feat) + "\n")
        out_f.flush()
        os.fsync(out_f.fileno())
    os.replace(tmp_ex, ex_path)

    cls_counts = Counter(r["geometry_classification"] for r in audit_rows)
    loop_counts = Counter(r["loop_backtrack_classification"] for r in audit_rows)
    rev_counts = Counter(r["reversed_progression_classification"] for r in audit_rows)
    corrupt_shapes = [v for v in shape_audits.values() if v["is_corrupt"]]

    summary = {
        "total_patterns_audited": len(audit_rows),
        "total_distinct_shapes_audited": len(shape_audits),
        "corrupt_shapes_count": len(corrupt_shapes),
        "corrupt_shapes_sample": corrupt_shapes[:20],
        "geometry_classification_counts": dict(sorted(cls_counts.items())),
        "loop_backtrack_classification_counts": dict(sorted(loop_counts.items())),
        "reversed_progression_classification_counts": dict(sorted(rev_counts.items())),
    }
    atomic_write_json(output_dir / "geometry_quality_audit.json", summary)

    fieldnames = list(audit_rows[0].keys()) if audit_rows else ["pattern_id", "geometry_classification"]
    _atomic_write_csv(output_dir / "geometry_quality_audit.csv", fieldnames, audit_rows)
    return summary, by_pid


# =============================================================================
# Workstream C — Repeated-Stop Pattern Audit
# =============================================================================


def classify_repeated_stop_pattern(pattern: RoutePattern) -> Dict[str, Any]:
    """Classify a VALID_WITH_REPEATED_STOPS pattern without modifying its stop sequence."""
    sids = pattern.ordered_stop_ids
    n = len(sids)
    is_loop_ends = n >= 2 and sids[0] == sids[-1]
    consec_dups = [i for i in range(n - 1) if sids[i] == sids[i + 1]]
    unique_cnt = len(set(sids))
    repeat_cnt = n - unique_cnt

    if is_loop_ends and not consec_dups and repeat_cnt == 1:
        sub_cls = "CIRCULAR_LOOP_FIRST_EQ_LAST"
        elig = "ELIGIBLE_CONTROLLED_BATCH_2"
        manual_rev = False
    elif consec_dups and not is_loop_ends and repeat_cnt == len(consec_dups):
        sub_cls = "CONSECUTIVE_DUPLICATE_STOP"
        elig = "ELIGIBLE_WITH_REVIEW"
        manual_rev = True
    elif is_loop_ends and repeat_cnt > 1:
        sub_cls = "CIRCULAR_WITH_INTERNAL_REVISITS"
        elig = "MANUAL_REVIEW_REQUIRED"
        manual_rev = True
    else:
        sub_cls = "NON_CONSECUTIVE_BRANCH_OR_REVISIT"
        elig = "MANUAL_REVIEW_REQUIRED"
        manual_rev = True

    return {
        "pattern_id": pattern.pattern_id,
        "route_id": pattern.route_id,
        "route_short_name": pattern.route_short_name,
        "direction_id": pattern.direction_id,
        "trip_count": pattern.trip_count,
        "stop_count": pattern.stop_count,
        "unique_stop_count": unique_cnt,
        "repeated_stop_occurrences": repeat_cnt,
        "consecutive_duplicate_count": len(consec_dups),
        "first_eq_last_loop": is_loop_ends,
        "repeated_pattern_classification": sub_cls,
        "batch_2_eligibility": elig,
        "manual_review_required": manual_rev,
        "ordered_stop_ids_preview": "->".join(sids[:5]) + ("..." if n > 5 else ""),
    }


def run_repeated_stop_audit(
    patterns: List[RoutePattern],
    output_dir: Path,
) -> Dict[str, Any]:
    """Audit all VALID_WITH_REPEATED_STOPS patterns without altering sequences or Task 3.6.3 outputs."""
    rep_pats = sorted(
        [p for p in patterns if p.validation_status == "VALID_WITH_REPEATED_STOPS"],
        key=lambda p: p.pattern_id,
    )
    rows = [classify_repeated_stop_pattern(p) for p in rep_pats]
    cls_counts = Counter(r["repeated_pattern_classification"] for r in rows)
    elig_counts = Counter(r["batch_2_eligibility"] for r in rows)

    summary = {
        "total_repeated_stop_patterns": len(rows),
        "total_trips_represented": sum(r["trip_count"] for r in rows),
        "classification_counts": dict(sorted(cls_counts.items())),
        "eligibility_counts": dict(sorted(elig_counts.items())),
        "records": rows,
    }
    atomic_write_json(output_dir / "repeated_stop_pattern_audit.json", summary)
    fieldnames = list(rows[0].keys()) if rows else ["pattern_id", "repeated_pattern_classification"]
    _atomic_write_csv(output_dir / "repeated_stop_pattern_audit.csv", fieldnames, rows)
    return summary


# =============================================================================
# Workstream D — Restriction & Routing-Compliance Audit
# =============================================================================


def run_restriction_compliance_audit(
    pbf_path: Path,
    batch_results_jsonl: Path,
    output_dir: Path,
) -> Dict[str, Any]:
    """Audit all OSM restriction relations and their impact across the 7,263 Task 3.6.3 routes."""
    t_idx = load_turn_restrictions_from_pbf(pbf_path)
    rels = t_idx.restrictions

    by_status = Counter(r.support_status for r in rels)
    via_way_rels = [r for r in rels if r.support_status == "UNSUPPORTED_VIA_WAY"]
    malformed_rels = [r for r in rels if r.support_status == "MALFORMED_RELATION"]
    supported_rels = [r for r in rels if r.support_status == "SUPPORTED_VIA_NODE"]

    via_way_types = Counter(r.restriction_type for r in via_way_rels)
    via_way_len_dist = Counter(len(r.via_way_ids) for r in via_way_rels)
    malformed_reasons = Counter(r.unsupported_reason or "unknown" for r in malformed_rels)
    only_count = sum(1 for r in rels if r.restriction_type in ONLY_RESTRICTION_TYPES)

    # Count route-level hits from Task 3.6.3 persisted results
    routes_with_unsup = 0
    unsup_rel_hits: Counter = Counter()
    with open(batch_results_jsonl, "r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            u_list = rec.get("unsupported_restrictions_encountered") or []
            if u_list:
                routes_with_unsup += 1
                for rid in u_list:
                    unsup_rel_hits[int(rid)] += 1

    audit_payload = {
        "total_restriction_relations": len(rels),
        "support_status_counts": dict(sorted(by_status.items())),
        "supported_via_node_count": len(supported_rels),
        "unsupported_via_way_count": len(via_way_rels),
        "malformed_relation_count": len(malformed_rels),
        "only_restriction_count": only_count,
        "via_way_restriction_types": dict(sorted(via_way_types.items())),
        "via_way_segment_count_distribution": {str(k): v for k, v in sorted(via_way_len_dist.items())},
        "malformed_reasons": dict(sorted(malformed_reasons.items())),
        "task_3_6_3_routes_touching_unsupported_via_way": routes_with_unsup,
        "top_hit_unsupported_relations": [
            {"relation_id": rid, "routes_affected": cnt}
            for rid, cnt in unsup_rel_hits.most_common(15)
        ],
        "via_way_implementation_decision": "DOCUMENTED_WITH_TECHNICAL_DESIGN",
        "rationale": (
            "Persisted batch outputs are immutable during quality auditing; changing router state mid-audit "
            "would invalidate route consistency. The multi-way prefix state design is documented in "
            "docs/system_architecture.md."
        ),
    }
    atomic_write_json(output_dir / "restriction_compliance_audit.json", audit_payload)
    return audit_payload


# =============================================================================
# Workstream E — Quality-Controlled Dataset
# =============================================================================

QC_DECISIONS = (
    "ACCEPT_FOR_NETWORK_EVALUATION",
    "ACCEPT_WITH_REVIEW_FLAG",
    "HOLD_FOR_REMEDIATION",
    "REJECT_INVALID_SOURCE_DATA",
)


def decide_pattern_qc(
    batch_rec: Dict[str, Any],
    geom_row: Dict[str, Any],
) -> Tuple[str, List[str]]:
    """Assign an explicit, evidence-backed quality-control decision for one VALID pattern."""
    reasons: List[str] = []
    geom_cls = geom_row["geometry_classification"]
    is_complete = bool(batch_rec.get("is_complete_route"))
    has_manual_ep = bool(batch_rec.get("has_manual_review_endpoints"))
    has_unsup_restr = bool(batch_rec.get("unsupported_restrictions_encountered"))

    if geom_cls == "INVALID_SOURCE_GEOMETRY":
        reasons.append(f"GEOMETRY:{geom_row['reasons']}")
        return "REJECT_INVALID_SOURCE_DATA", reasons

    if not is_complete:
        reasons.extend(batch_rec.get("failure_reasons") or ["INCOMPLETE_ROUTE"])
        return "HOLD_FOR_REMEDIATION", reasons

    if geom_cls == "SUSPECTED_RECONSTRUCTION_ERROR":
        reasons.append(f"GEOMETRY:{geom_row['reasons']}")
        return "HOLD_FOR_REMEDIATION", reasons

    # Topologically complete and geometry is PASS or PASS_WITH_REVIEW
    if geom_cls == "PASS_WITH_REVIEW" or has_manual_ep or has_unsup_restr:
        if geom_cls == "PASS_WITH_REVIEW":
            reasons.append(f"GEOMETRY_REVIEW:{geom_row['reasons']}")
        if has_manual_ep:
            reasons.append("MANUAL_REVIEW_ENDPOINTS_PRESENT")
        if has_unsup_restr:
            reasons.append("UNSUPPORTED_VIA_WAY_RESTRICTIONS_ENCOUNTERED")
        return "ACCEPT_WITH_REVIEW_FLAG", reasons

    reasons.append("CLEAN_TOPOLOGY_ENDPOINTS_AND_GEOMETRY")
    return "ACCEPT_FOR_NETWORK_EVALUATION", reasons


def build_quality_controlled_dataset(
    batch_results_jsonl: Path,
    geom_by_pid: Dict[str, Dict[str, Any]],
    output_dir: Path,
    dataset_fp: str,
    pop_fp: str,
    qa_cfg_fp: str,
    source_fps: Dict[str, str],
    total_extracted_patterns: int,
    repeated_count: int,
    invalid_count: int,
) -> Dict[str, Any]:
    """Stream-build pattern_quality_index.jsonl, network_quality_summary.json, and network_quality_manifest.json."""
    output_dir.mkdir(parents=True, exist_ok=True)
    index_path = output_dir / "pattern_quality_index.jsonl"
    tmp_index = index_path.with_suffix(".jsonl.tmp")

    seen_pids: Set[str] = set()
    qc_counts: Counter = Counter()
    geom_counts: Counter = Counter()
    topo_counts: Counter = Counter()

    with open(tmp_index, "w", encoding="utf-8") as out_f:
        with open(batch_results_jsonl, "r", encoding="utf-8") as in_f:
            for line in in_f:
                if not line.strip():
                    continue
                rec = json.loads(line)
                pid = rec["pattern_id"]
                if pid in seen_pids:
                    raise ValueError(f"Duplicate pattern_id in batch results: {pid}")
                seen_pids.add(pid)

                geom_row = geom_by_pid[pid]
                qc_dec, qc_reasons = decide_pattern_qc(rec, geom_row)

                qc_counts[qc_dec] += 1
                geom_counts[geom_row["geometry_classification"]] += 1
                topo_counts[rec.get("topology_status") or "UNKNOWN"] += 1

                entry = {
                    "pattern_id": pid,
                    "route_id": rec["route_id"],
                    "route_short_name": rec.get("route_short_name"),
                    "direction_id": rec.get("direction_id"),
                    "trip_count": rec.get("trip_count"),
                    "ordered_stop_ids_count": rec.get("stop_count"),
                    "stop_sequence_reference": f"pattern_integration_results.jsonl#{pid}",
                    "task_3_6_3_integration_status": rec.get("integration_status"),
                    "topology_status": rec.get("topology_status"),
                    "endpoint_status": rec.get("endpoint_status"),
                    "geometry_quality_classification": geom_row["geometry_classification"],
                    "shape_comparison_status": (rec.get("shape_comparison") or {}).get("status"),
                    "loop_backtracking_classification": geom_row["loop_backtrack_classification"],
                    "reversed_progression_classification": geom_row["reversed_progression_classification"],
                    "restriction_compliance_status": rec.get("restriction_status"),
                    "operational_status": rec.get("operational_status"),
                    "manual_review_required": bool(rec.get("has_manual_review_endpoints")) or qc_dec != "ACCEPT_FOR_NETWORK_EVALUATION",
                    "quality_control_decision": qc_dec,
                    "explicit_reasons": qc_reasons,
                }
                out_f.write(json.dumps(entry) + "\n")
        out_f.flush()
        os.fsync(out_f.fileno())
    os.replace(tmp_index, index_path)

    summary = {
        "total_valid_patterns_reconciled": len(seen_pids),
        "no_duplicate_pattern_ids": True,
        "quality_control_decision_counts": {k: qc_counts.get(k, 0) for k in QC_DECISIONS},
        "geometry_classification_counts": dict(sorted(geom_counts.items())),
        "topology_status_counts": dict(sorted(topo_counts.items())),
        "operational_approval_status": "NOT_OPERATIONALLY_VALIDATED",
    }
    atomic_write_json(output_dir / "network_quality_summary.json", summary)

    manifest = {
        "schema_version": "1.0.0",
        "processing_timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "dataset_fingerprint": dataset_fp,
        "population_fingerprint": pop_fp,
        "qa_configuration_fingerprint": qa_cfg_fp,
        "source_output_fingerprints": source_fps,
        "reconciliation_totals": {
            "total_extracted_urban_patterns": total_extracted_patterns,
            "selected_valid_patterns": len(seen_pids),
            "excluded_repeated_stop_patterns": repeated_count,
            "excluded_invalid_patterns": invalid_count,
            "reconciled_ok": (len(seen_pids) + repeated_count + invalid_count) == total_extracted_patterns,
        },
        "quality_control_decision_counts": summary["quality_control_decision_counts"],
    }
    atomic_write_json(output_dir / "network_quality_manifest.json", manifest)
    return summary


# =============================================================================
# End-to-End Runner
# =============================================================================


def run_network_quality_assessment(
    pipeline_cfg: Optional[PipelineConfig] = None,
    qa_cfg: Optional[NetworkQualityConfig] = None,
    pbf_path: Path = Path("dataset/processed/bengaluru_roads.osm.pbf"),
    snap_csv_path: Path = Path("outputs/stop_snap_results.csv"),
    terminal_csv_path: Path = Path("outputs/terminal_access_results.csv"),
    batch_dir: Path = Path("outputs/batch_integration"),
) -> Dict[str, Any]:
    """Execute all 5 Task 3.6.4 network quality workstreams without mutating source or Task 3.6.3 outputs."""
    t0 = time.perf_counter()
    proc = psutil.Process(os.getpid())
    p_cfg = pipeline_cfg or PipelineConfig()
    q_cfg = qa_cfg or NetworkQualityConfig()
    out_dir = Path(q_cfg.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    batch_results_jsonl = batch_dir / "pattern_integration_results.jsonl"
    batch_geom_geojsonl = batch_dir / "pattern_geometry.geojsonl"
    batch_manifest_path = batch_dir / "batch_manifest.json"
    with open(batch_manifest_path, "r", encoding="utf-8") as f:
        b_manifest = json.load(f)

    # Workstream A
    term_summary = run_terminal_access_remediation(snap_csv_path, terminal_csv_path, out_dir)
    # Workstream B
    geom_summary, geom_by_pid = run_geometry_quality_audit(
        batch_results_jsonl, batch_geom_geojsonl, p_cfg.gtfs_dir / "shapes.txt", out_dir, q_cfg
    )
    # Workstream C
    all_patterns, _ = extract_urban_route_patterns(p_cfg, output_summary_path=None)
    rep_summary = run_repeated_stop_audit(all_patterns, out_dir)
    # Workstream D
    restr_summary = run_restriction_compliance_audit(pbf_path, batch_results_jsonl, out_dir)
    # Workstream E
    source_fps = {
        "batch_results_jsonl_sha256": _file_sha256(batch_results_jsonl),
        "batch_manifest_sha256": _file_sha256(batch_manifest_path),
        "stop_snap_results_sha256": _file_sha256(snap_csv_path),
        "terminal_access_results_sha256": _file_sha256(terminal_csv_path),
    }
    qc_summary = build_quality_controlled_dataset(
        batch_results_jsonl=batch_results_jsonl,
        geom_by_pid=geom_by_pid,
        output_dir=out_dir,
        dataset_fp=compute_dataset_fingerprint(p_cfg, pbf_path, snap_csv_path, terminal_csv_path),
        pop_fp=b_manifest["population_fingerprint"],
        qa_cfg_fp=compute_qa_config_fingerprint(q_cfg),
        source_fps=source_fps,
        total_extracted_patterns=b_manifest["total_pattern_population"],
        repeated_count=b_manifest["excluded_population_counts"]["VALID_WITH_REPEATED_STOPS"],
        invalid_count=b_manifest["excluded_population_counts"]["INVALID"],
    )

    elapsed = round(time.perf_counter() - t0, 2)
    peak_rss = round(proc.memory_info().rss / (1024 * 1024), 2)
    return {
        "elapsed_sec": elapsed,
        "peak_rss_mb": peak_rss,
        "workstream_a_terminal_remediation": {
            "total": term_summary["total_targeted_stops"],
            "counts": term_summary["counts_by_remediation_classification"],
        },
        "workstream_b_geometry_audit": {
            "total": geom_summary["total_patterns_audited"],
            "corrupt_shapes": geom_summary["corrupt_shapes_count"],
            "counts": geom_summary["geometry_classification_counts"],
        },
        "workstream_c_repeated_stops": {
            "total": rep_summary["total_repeated_stop_patterns"],
            "counts": rep_summary["classification_counts"],
        },
        "workstream_d_restrictions": {
            "total": restr_summary["total_restriction_relations"],
            "counts": restr_summary["support_status_counts"],
        },
        "workstream_e_qc_summary": qc_summary,
    }
