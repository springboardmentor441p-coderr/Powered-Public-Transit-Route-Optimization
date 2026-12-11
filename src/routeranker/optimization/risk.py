"""Explainable engineering operational-risk indicator (Milestone 4.6).

Note: Computes an engineering quality/risk indicator from road-access, topology, detour,
and evidence-coverage factors. Does NOT model or claim accident/crash probabilities.
"""

from dataclasses import dataclass, field
import math
from typing import List


@dataclass(frozen=True)
class RiskFactor:
    """Single documented operational-risk contribution."""

    factor_id: str
    definition: str
    evidence_source: str
    severity_score: float  # [0.0, 1.0]
    weight: float
    contribution: float
    explanation: str


@dataclass(frozen=True)
class OperationalRiskAssessment:
    """Aggregated engineering risk assessment for one candidate route."""

    total_risk_score: float  # [0.0, 1.0]
    factors: List[RiskFactor] = field(default_factory=list)
    evidence_uncertainty_notes: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class OperationalRiskWeights:
    """Configurable weights for operational-risk factors (sum to 1.0)."""

    road_access_uncertainty: float = 0.25
    detour_excess: float = 0.25
    topology_or_terminal_gap: float = 0.25
    traffic_evidence_gap: float = 0.25

    def __post_init__(self) -> None:
        vals = (
            self.road_access_uncertainty,
            self.detour_excess,
            self.topology_or_terminal_gap,
            self.traffic_evidence_gap,
        )
        for v in vals:
            if not math.isfinite(float(v)) or float(v) < 0.0:
                raise ValueError(f"OperationalRiskWeights must be finite and non-negative, got {v}.")
        total = sum(float(v) for v in vals)
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"OperationalRiskWeights must sum to 1.0, got {total}.")


def assess_operational_risk(
    non_bus_accessible_ratio: float = 0.0,
    detour_ratio: float = 1.0,
    is_complete_topology: bool = True,
    terminal_verified: bool = True,
    missing_traffic_coverage_ratio: float = 1.0,
    shape_deviation_m: float = 0.0,
    weights: OperationalRiskWeights = OperationalRiskWeights(),
) -> OperationalRiskAssessment:
    """Compute bounded [0.0, 1.0] engineering operational-risk score with full factor attribution."""
    for name, val in (
        ("non_bus_accessible_ratio", non_bus_accessible_ratio),
        ("detour_ratio", detour_ratio),
        ("missing_traffic_coverage_ratio", missing_traffic_coverage_ratio),
        ("shape_deviation_m", shape_deviation_m),
    ):
        if not math.isfinite(float(val)):
            raise ValueError(f"{name} must be finite, got {val}.")
    factors: List[RiskFactor] = []
    notes: List[str] = []

    access_sev = max(0.0, min(1.0, non_bus_accessible_ratio))
    factors.append(
        RiskFactor(
            factor_id="road_access_uncertainty",
            definition="Share of directed edges with restricted or uncertain bus access.",
            evidence_source="osm_road_graph",
            severity_score=round(access_sev, 4),
            weight=weights.road_access_uncertainty,
            contribution=round(access_sev * weights.road_access_uncertainty, 4),
            explanation=f"{round(access_sev * 100.0, 1)}% of edges lack verified public bus access.",
        )
    )

    detour_sev = max(0.0, min(1.0, (detour_ratio - 1.0) / 0.5)) if detour_ratio > 1.0 else 0.0
    factors.append(
        RiskFactor(
            factor_id="detour_excess",
            definition="Normalized detour beyond baseline length (1.0x -> 0.0, >=1.5x -> 1.0).",
            evidence_source="directed_road_router",
            severity_score=round(detour_sev, 4),
            weight=weights.detour_excess,
            contribution=round(detour_sev * weights.detour_excess, 4),
            explanation=f"Detour ratio {round(detour_ratio, 4)} relative to baseline.",
        )
    )

    topo_sev = 0.0
    if not is_complete_topology:
        topo_sev += 0.6
    if not terminal_verified:
        topo_sev += 0.4
    if shape_deviation_m > 500.0:
        topo_sev = min(1.0, topo_sev + 0.2)
    factors.append(
        RiskFactor(
            factor_id="topology_or_terminal_gap",
            definition="Incomplete topological reconstruction, unverified terminal access, or >500m shape deviation.",
            evidence_source="gtfs_road_integration",
            severity_score=round(topo_sev, 4),
            weight=weights.topology_or_terminal_gap,
            contribution=round(topo_sev * weights.topology_or_terminal_gap, 4),
            explanation=(
                "Complete topology and verified terminal access."
                if topo_sev == 0.0
                else "Contains incomplete topology, unverified terminal access, or large shape deviation."
            ),
        )
    )

    cov_sev = max(0.0, min(1.0, missing_traffic_coverage_ratio))
    factors.append(
        RiskFactor(
            factor_id="traffic_evidence_uncertainty",
            definition="Share of directed edges without fresh/validated traffic speed observations.",
            evidence_source="traffic_intelligence",
            severity_score=round(cov_sev, 4),
            weight=weights.traffic_evidence_gap,
            contribution=round(cov_sev * weights.traffic_evidence_gap, 4),
            explanation=f"{round(cov_sev * 100.0, 1)}% of segments lack verified traffic evidence.",
        )
    )
    if cov_sev > 0.0:
        notes.append(
            "Missing traffic coverage reflects unconfigured or unmatched external traffic feeds, not measured congestion."
        )

    total = round(min(1.0, sum(f.contribution for f in factors)), 4)
    return OperationalRiskAssessment(
        total_risk_score=total,
        factors=factors,
        evidence_uncertainty_notes=notes,
    )

