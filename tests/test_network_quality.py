"""Deterministic unit tests for network quality assessment and remediation (Milestone 3, Task 3.6.4)."""

import csv
import hashlib
import json
from pathlib import Path
import pytest

from routeranker.config import NetworkQualityConfig
from routeranker.network_quality import (
    audit_gtfs_shapes,
    build_quality_controlled_dataset,
    classify_geometry_record,
    classify_repeated_stop_pattern,
    classify_terminal_remediation_candidate,
    compute_qa_config_fingerprint,
    decide_pattern_qc,
    run_terminal_access_remediation,
)
from routeranker.route_patterns import RoutePattern
from routeranker.turn_restrictions import classify_restriction_relation


def _snap(sid: str, status: str = "HIGH_CONFIDENCE", dist: str = "4.0") -> dict:
    return {
        "stop_id": sid,
        "stop_name": f"Stop_{sid}",
        "stop_lat": "12.97",
        "stop_lon": "77.57",
        "matching_status": status,
        "osm_way_id": "1001",
        "proj_lat": "12.97001",
        "proj_lon": "77.57001",
        "snap_distance_m": dist,
        "directional_compatibility": "COMPATIBLE",
        "top_candidates_json": '[{"osm_way_id": 1001}]',
    }


def _term(
    sid: str,
    cls_name: str,
    access_restr: str,
    routable: str = "False",
    entrance_id: str = "",
    pub_way: str = "",
) -> dict:
    return {
        "stop_id": sid,
        "stop_name": f"Term_{sid}",
        "stop_lat": "12.97",
        "stop_lon": "77.57",
        "access_classification": cls_name,
        "connector_id": f"TERM_CONN_{sid}",
        "connector_geometry_wkt": "LINESTRING (77.57 12.97, 77.5701 12.9701)",
        "connector_length_m": "12.0",
        "source_node_id": "1",
        "target_node_id": "2",
        "public_road_osm_way_id": pub_way,
        "entrance_node_id": entrance_id,
        "access_restrictions": access_restr,
        "candidate_entrances_count": "1" if entrance_id else "0",
        "evidence_description": "Synthetic terminal evidence",
        "routable": routable,
    }


class TestWorkstreamATerminalRemediation:
    def test_terminal_evidence_classifications_and_no_auto_promotion(self):
        """Private -> REJECTED_ACCESS; UNKNOWN_ACCESS -> UNKNOWN_ACCESS; disconnected -> POTENTIAL_ACCESS_REQUIRES_REVIEW; entrance+pub -> VERIFIED_ACCESS."""
        r_priv = classify_terminal_remediation_candidate(
            _snap("S1", "HIGH_CONFIDENCE"),
            _term("S1", "POTENTIAL_ACCESS", "private (restricted_access:private)"),
        )
        assert r_priv["remediation_classification"] == "REJECTED_ACCESS"
        assert r_priv["remediated_routable"] is False

        r_unk = classify_terminal_remediation_candidate(
            _snap("S2", "MEDIUM_CONFIDENCE"),
            _term("S2", "UNKNOWN_ACCESS", "unverified_offstreet_or_roadside_bay"),
        )
        assert r_unk["remediation_classification"] == "UNKNOWN_ACCESS"
        assert r_unk["remediated_routable"] is False

        r_pot = classify_terminal_remediation_candidate(
            _snap("S3", "HIGH_CONFIDENCE"),
            _term("S3", "POTENTIAL_ACCESS", "none (disconnected_from_public_road)"),
        )
        assert r_pot["remediation_classification"] == "POTENTIAL_ACCESS_REQUIRES_REVIEW"
        assert r_pot["remediated_routable"] is False

        r_ver = classify_terminal_remediation_candidate(
            _snap("S4", "HIGH_CONFIDENCE"),
            _term("S4", "POTENTIAL_ACCESS", "none", entrance_id="999", pub_way="1001"),
        )
        assert r_ver["remediation_classification"] == "VERIFIED_ACCESS"
        assert r_ver["remediated_routable"] is True
        assert r_ver["allows_ingress"] is True
        assert r_ver["allows_egress"] is True

    def test_terminal_remediation_csv_and_json_deterministic_and_non_mutating(self, tmp_path: Path):
        snap_csv = tmp_path / "stop_snap.csv"
        term_csv = tmp_path / "term_access.csv"
        out_dir = tmp_path / "nq"
        with open(snap_csv, "w", encoding="utf-8", newline="") as f:
            row = _snap("S1", "HIGH_CONFIDENCE")
            w = csv.DictWriter(f, fieldnames=list(row.keys()))
            w.writeheader()
            w.writerow(row)
        with open(term_csv, "w", encoding="utf-8", newline="") as f:
            row = _term("S1", "POTENTIAL_ACCESS", "private")
            w = csv.DictWriter(f, fieldnames=list(row.keys()))
            w.writeheader()
            w.writerow(row)

        snap_hash_before = hashlib.sha256(snap_csv.read_bytes()).hexdigest()
        term_hash_before = hashlib.sha256(term_csv.read_bytes()).hexdigest()

        s1 = run_terminal_access_remediation(snap_csv, term_csv, out_dir)
        s2 = run_terminal_access_remediation(snap_csv, term_csv, out_dir)
        assert s1 == s2
        assert s1["total_targeted_stops"] == 1
        assert (out_dir / "terminal_access_remediation.json").exists()
        assert (out_dir / "terminal_access_remediation.csv").exists()
        assert hashlib.sha256(snap_csv.read_bytes()).hexdigest() == snap_hash_before
        assert hashlib.sha256(term_csv.read_bytes()).hexdigest() == term_hash_before


class TestWorkstreamBGeometryAudit:
    def test_corrupted_shape_detection_out_of_region_and_jump(self, tmp_path: Path):
        shapes_txt = tmp_path / "shapes.txt"
        with open(shapes_txt, "w", encoding="utf-8", newline="") as f:
            f.write("shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\n")
            f.write("SHP_GOOD,12.970,77.570,1\n")
            f.write("SHP_GOOD,12.972,77.570,2\n")
            f.write("SHP_CORRUPT,0.0,0.0,1\n")
            f.write("SHP_CORRUPT,12.972,77.570,2\n")
            f.write("SHP_JUMP,12.970,77.570,1\n")
            f.write("SHP_JUMP,13.500,77.570,2\n")

        cfg = NetworkQualityConfig()
        aud = audit_gtfs_shapes(shapes_txt, {"SHP_GOOD", "SHP_CORRUPT", "SHP_JUMP"}, cfg)
        assert aud["SHP_GOOD"]["is_corrupt"] is False
        assert aud["SHP_CORRUPT"]["is_corrupt"] is True
        assert "OUT_OF_REGION_COORDINATES" in aud["SHP_CORRUPT"]["issues"]
        assert aud["SHP_JUMP"]["is_corrupt"] is True
        assert any(i.startswith("IMPLAUSIBLE_POINT_JUMP") for i in aud["SHP_JUMP"]["issues"])

    def test_geometry_classifications_pass_review_error_corrupt_and_insufficient(self):
        cfg = NetworkQualityConfig()
        base = {
            "pattern_id": "P1",
            "route_id": "R1",
            "direction_id": "0",
            "is_complete_route": True,
            "reconstructed_distance_m": 10000.0,
            "shape_comparison": {
                "shape_id": "SH1",
                "status": "COMPARED",
                "gtfs_shape_length_m": 10000.0,
                "length_ratio": 1.0,
                "shape_coverage_by_road_pct": 98.0,
                "road_coverage_by_shape_pct": 98.0,
                "max_deviation_m": 15.0,
                "shape_to_road_max_m": 15.0,
                "repeated_physical_distance_m": 0.0,
                "has_redundant_loop_or_backtrack": False,
                "has_reversed_progression": False,
                "has_large_gap": False,
            },
        }
        assert classify_geometry_record(base, {"is_corrupt": False, "issues": []}, cfg)["geometry_classification"] == "PASS"

        # Corrupt source shape -> INVALID_SOURCE_GEOMETRY
        assert (
            classify_geometry_record(base, {"is_corrupt": True, "issues": ["EXTREME_SHAPE_LENGTH_200000.0M"]}, cfg)[
                "geometry_classification"
            ]
            == "INVALID_SOURCE_GEOMETRY"
        )

        # Minor divided carriageway backtrack + aligned reversed projection -> PASS_WITH_REVIEW
        rev_rec = json.loads(json.dumps(base))
        rev_rec["shape_comparison"]["has_redundant_loop_or_backtrack"] = True
        rev_rec["shape_comparison"]["repeated_physical_distance_m"] = 200.0
        rev_rec["shape_comparison"]["has_reversed_progression"] = True
        r_rev = classify_geometry_record(rev_rec, {"is_corrupt": False, "issues": []}, cfg)
        assert r_rev["geometry_classification"] == "PASS_WITH_REVIEW"
        assert r_rev["loop_backtrack_classification"] == "MINOR_DIVIDED_CARRIAGEWAY_OR_TERMINAL_TURN"
        assert r_rev["reversed_progression_classification"] == "PROJECTION_JUMP_ON_ALIGNED_LOOP_OR_DIVIDED_ROAD"

        # Excessive backtrack -> SUSPECTED_RECONSTRUCTION_ERROR
        bad_rec = json.loads(json.dumps(base))
        bad_rec["shape_comparison"]["has_redundant_loop_or_backtrack"] = True
        bad_rec["shape_comparison"]["repeated_physical_distance_m"] = 2500.0
        assert (
            classify_geometry_record(bad_rec, {"is_corrupt": False, "issues": []}, cfg)["geometry_classification"]
            == "SUSPECTED_RECONSTRUCTION_ERROR"
        )

        # Incomplete -> INSUFFICIENT_GEOMETRY_EVIDENCE
        inc_rec = json.loads(json.dumps(base))
        inc_rec["is_complete_route"] = False
        assert classify_geometry_record(inc_rec, None, cfg)["geometry_classification"] == "INSUFFICIENT_GEOMETRY_EVIDENCE"


class TestWorkstreamCAndDAndE:
    def test_repeated_stop_classification_preserves_circular_and_duplicates(self):
        p_circ = RoutePattern("P_CIRC", "R1", "10", "Loop", "0", ["S1", "S2", "S3", "S1"], [1, 2, 3, 4], ["T1"], ["SH1"], 5, 4, True, "VALID_WITH_REPEATED_STOPS")
        r_circ = classify_repeated_stop_pattern(p_circ)
        assert r_circ["repeated_pattern_classification"] == "CIRCULAR_LOOP_FIRST_EQ_LAST"
        assert r_circ["batch_2_eligibility"] == "ELIGIBLE_CONTROLLED_BATCH_2"

        p_dup = RoutePattern("P_DUP", "R1", "10", "Dup", "0", ["S1", "S2", "S2", "S3"], [1, 2, 3, 4], ["T2"], ["SH1"], 2, 4, True, "VALID_WITH_REPEATED_STOPS")
        r_dup = classify_repeated_stop_pattern(p_dup)
        assert r_dup["repeated_pattern_classification"] == "CONSECUTIVE_DUPLICATE_STOP"
        assert r_dup["batch_2_eligibility"] == "ELIGIBLE_WITH_REVIEW"

    def test_malformed_and_via_way_restriction_classification(self):
        r_via_way = classify_restriction_relation(
            101, {"type": "restriction", "restriction": "no_u_turn"}, [("w", 1, "from"), ("w", 2, "via"), ("w", 3, "to")]
        )
        assert r_via_way.support_status == "UNSUPPORTED_VIA_WAY"

        r_mal = classify_restriction_relation(
            102, {"type": "restriction", "restriction": "no_left_turn"}, [("w", 1, "from")]
        )
        assert r_mal.support_status == "MALFORMED_RELATION"

    def test_qc_decision_precedence_reconciliation_and_duplicate_prevention(self, tmp_path: Path):
        # Precedence checks
        assert decide_pattern_qc({"is_complete_route": True}, {"geometry_classification": "INVALID_SOURCE_GEOMETRY", "reasons": "X"})[0] == "REJECT_INVALID_SOURCE_DATA"
        assert decide_pattern_qc({"is_complete_route": False, "failure_reasons": ["UNKNOWN_TERMINAL_ACCESS"]}, {"geometry_classification": "INSUFFICIENT_GEOMETRY_EVIDENCE", "reasons": "X"})[0] == "HOLD_FOR_REMEDIATION"
        assert decide_pattern_qc({"is_complete_route": True}, {"geometry_classification": "SUSPECTED_RECONSTRUCTION_ERROR", "reasons": "X"})[0] == "HOLD_FOR_REMEDIATION"
        assert decide_pattern_qc({"is_complete_route": True, "has_manual_review_endpoints": True}, {"geometry_classification": "PASS", "reasons": "CLEAN"})[0] == "ACCEPT_WITH_REVIEW_FLAG"
        assert decide_pattern_qc({"is_complete_route": True, "has_manual_review_endpoints": False, "unsupported_restrictions_encountered": []}, {"geometry_classification": "PASS", "reasons": "CLEAN"})[0] == "ACCEPT_FOR_NETWORK_EVALUATION"

        # Duplicate pattern prevention + reconciliation
        res_jsonl = tmp_path / "results.jsonl"
        rec = {
            "pattern_id": "P1",
            "route_id": "R1",
            "is_complete_route": True,
            "has_manual_review_endpoints": False,
            "unsupported_restrictions_encountered": [],
            "shape_comparison": {"status": "COMPARED"},
        }
        with open(res_jsonl, "w", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
            f.write(json.dumps(rec) + "\n")

        geom_by_pid = {
            "P1": {
                "geometry_classification": "PASS",
                "loop_backtrack_classification": "NONE",
                "reversed_progression_classification": "NONE",
                "reasons": "CLEAN",
            }
        }
        with pytest.raises(ValueError, match="Duplicate pattern_id"):
            build_quality_controlled_dataset(
                res_jsonl, geom_by_pid, tmp_path / "nq", "ds", "pop",
                compute_qa_config_fingerprint(NetworkQualityConfig()), {}, 1, 0, 0
            )

