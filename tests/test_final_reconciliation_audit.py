"""Deterministic unit tests for Task 3.6.6.1 final reconciliation audit."""

import json
from pathlib import Path
import pytest

from routeranker.final_reconciliation_audit import (
    audit_restriction_compliance,
    audit_route_comparison,
    audit_updated_quality_index,
)


def _write_jsonl(path: Path, rows: list) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


class TestFinalReconciliationAudit:
    def test_381_vs_343_route_vs_edge_level_classification(self, tmp_path: Path):
        """Incomplete route with changed partial-segment edges explains edge_changed > route_changed."""
        comp_jsonl = tmp_path / "route_comparison.jsonl"
        res_jsonl = tmp_path / "results.jsonl"
        summ_json = tmp_path / "revalidation_summary.json"

        rows = [
            {
                "pattern_id": "P_COMP_UNCHANGED",
                "previous_topology_status": "COMPLETE_TOPOLOGY",
                "new_topology_status": "COMPLETE_TOPOLOGY",
                "edge_sequence_changed": False,
                "osm_way_sequence_changed": False,
                "newly_unreachable": False,
                "newly_complete": False,
                "comparison_classification": "UNCHANGED_ROUTE",
            },
            {
                "pattern_id": "P_COMP_RESTR",
                "previous_topology_status": "COMPLETE_TOPOLOGY",
                "new_topology_status": "COMPLETE_TOPOLOGY",
                "edge_sequence_changed": True,
                "osm_way_sequence_changed": True,
                "newly_unreachable": False,
                "newly_complete": False,
                "comparison_classification": "ROUTE_CHANGED_DUE_TO_RESTRICTIONS",
            },
            {
                "pattern_id": "P_INC_PARTIAL_CHG",
                "previous_topology_status": "INCOMPLETE_TOPOLOGY",
                "new_topology_status": "INCOMPLETE_TOPOLOGY",
                "edge_sequence_changed": True,
                "osm_way_sequence_changed": True,
                "newly_unreachable": False,
                "newly_complete": False,
                "comparison_classification": "UNCHANGED_ROUTE",
            },
        ]
        _write_jsonl(comp_jsonl, rows)
        _write_jsonl(res_jsonl, [])
        summ_json.write_text(
            json.dumps(
                {
                    "comparison_classification_counts": {
                        "UNCHANGED_ROUTE": 2,
                        "ROUTE_CHANGED_DUE_TO_RESTRICTIONS": 1,
                    },
                    "changed_routes_distance_diff_m_stats": {"count": 2},
                }
            ),
            encoding="utf-8",
        )

        aud = audit_route_comparison(comp_jsonl, res_jsonl, summ_json, {"P_COMP_UNCHANGED", "P_COMP_RESTR", "P_INC_PARTIAL_CHG"})
        assert aud["classification_sum_equals_expected"] is True
        assert aud["edge_level_metrics"]["changed_edge_sequences_total"] == 2
        assert aud["route_level_metrics"]["route_changed_total"] == 1
        assert aud["discrepancy_381_vs_343_resolution"]["difference"] == 1
        assert aud["discrepancy_381_vs_343_resolution"]["resolved"] is True
        assert aud["matches_revalidation_summary"] is True

    def test_missing_and_duplicate_comparison_records_detected(self, tmp_path: Path):
        comp_jsonl = tmp_path / "route_comparison.jsonl"
        res_jsonl = tmp_path / "results.jsonl"
        summ_json = tmp_path / "revalidation_summary.json"
        _write_jsonl(
            comp_jsonl,
            [
                {"pattern_id": "P1", "comparison_classification": "UNCHANGED_ROUTE", "edge_sequence_changed": False, "osm_way_sequence_changed": False, "previous_topology_status": "COMPLETE_TOPOLOGY", "new_topology_status": "COMPLETE_TOPOLOGY"},
                {"pattern_id": "P1", "comparison_classification": "UNCHANGED_ROUTE", "edge_sequence_changed": False, "osm_way_sequence_changed": False, "previous_topology_status": "COMPLETE_TOPOLOGY", "new_topology_status": "COMPLETE_TOPOLOGY"},
            ],
        )
        _write_jsonl(res_jsonl, [])
        summ_json.write_text(json.dumps({"comparison_classification_counts": {}, "changed_routes_distance_diff_m_stats": {"count": 0}}), encoding="utf-8")

        aud = audit_route_comparison(comp_jsonl, res_jsonl, summ_json, {"P1", "P2"})
        assert aud["duplicate_pattern_ids_count"] == 1
        assert aud["missing_pattern_ids_count"] == 1
        assert aud["classification_sum_equals_expected"] is False

    def test_compliance_reconciliation_and_incomplete_not_compliant(self, tmp_path: Path):
        restr_jsonl = tmp_path / "restr.jsonl"
        summ_json = tmp_path / "summ.json"
        _write_jsonl(
            restr_jsonl,
            [
                {"pattern_id": "P1", "is_complete_route": True, "restriction_compliance_status": "RESTRICTION_COMPLIANT", "via_node_restrictions_encountered": 1, "via_way_restrictions_encountered": 2, "restrictions_enforced_count": 3},
                {"pattern_id": "P2", "is_complete_route": False, "restriction_compliance_status": "RESTRICTION_COMPLIANT"},  # Invalid!
            ],
        )
        summ_json.write_text(json.dumps({"restriction_compliance_counts": {}, "via_node_encounters_total": 1, "via_way_encounters_total": 2}), encoding="utf-8")
        aud = audit_restriction_compliance(restr_jsonl, summ_json, {"P1", "P2"})
        assert aud["incomplete_routes_misclassified"] == 1
        assert aud["compliance_sum_equals_expected"] is True

    def test_quality_index_reconciliation_and_consistency(self, tmp_path: Path):
        qc_jsonl = tmp_path / "qc.jsonl"
        summ_json = tmp_path / "summ.json"
        _write_jsonl(
            qc_jsonl,
            [
                {
                    "pattern_id": "P1",
                    "updated_qc_decision": "ACCEPT_FOR_NETWORK_EVALUATION",
                    "operational_status": "NOT_OPERATIONALLY_VALIDATED",
                    "new_topology_status": "COMPLETE_TOPOLOGY",
                    "new_geometry_classification": "PASS",
                    "new_restriction_compliance_status": "RESTRICTION_COMPLIANT",
                },
                {
                    "pattern_id": "P2",
                    "updated_qc_decision": "HOLD_FOR_REMEDIATION",
                    "operational_status": "NOT_OPERATIONALLY_VALIDATED",
                    "new_topology_status": "INCOMPLETE_TOPOLOGY",
                    "new_geometry_classification": "INSUFFICIENT_GEOMETRY_EVIDENCE",
                    "new_restriction_compliance_status": "NOT_EVALUATED",
                },
            ],
        )
        summ_json.write_text(json.dumps({"updated_qc_decision_counts": {"ACCEPT_FOR_NETWORK_EVALUATION": 1, "HOLD_FOR_REMEDIATION": 1}}), encoding="utf-8")
        aud = audit_updated_quality_index(qc_jsonl, summ_json, {"P1", "P2"})
        assert aud["qc_sum_equals_expected"] is True
        assert aud["consistency_errors_count"] == 0
        assert aud["matches_revalidation_summary"] is True

