"""Configuration module for RouteRanker transit data processing and baseline modeling.

All paths are relative to the repository root to ensure portability across environments.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple


@dataclass
class PipelineConfig:
    """Configuration parameters for the RouteRanker pipeline."""

    # Base paths relative to repository root
    repo_root: Path = field(default_factory=lambda: Path("."))
    gtfs_dir: Path = field(default_factory=lambda: Path("dataset/bmtc"))
    output_dir: Path = field(default_factory=lambda: Path("outputs"))

    # Auxiliary datasets
    osm_pbf_path: Path = field(default_factory=lambda: Path("dataset/india-261024.osm.pbf"))
    bmtc_kpis_path: Path = field(default_factory=lambda: Path("dataset/fda5d502-4e92-4616-a9a1-bd5d2abfb3f7.csv"))
    bmtc_divisions_path: Path = field(default_factory=lambda: Path("dataset/56f6deb2-c7ad-4ade-88fb-92190eafe19b.csv"))

    # Reference center for Bengaluru transit network (Kempegowda Bus Station / Majestic)
    bengaluru_center_lat: float = 12.9778
    bengaluru_center_lon: float = 77.5727

    # Spatial filtering thresholds (in kilometers from center)
    # 50 km corresponds approximately to the BMRDA boundary
    # 65 km accommodates peri-urban satellite terminals (Dabaspete, Nandi Hills)
    urban_cutoff_km: float = 50.0
    suburban_cutoff_km: float = 65.0
    outstation_cutoff_km: float = 75.0

    # Keywords indicative of inter-city / outstation state carriers
    outstation_keywords: Tuple[str, ...] = ("KSRTC", "NWKRTC", "KKRTC")

    # Filtering mode:
    # 'STRICT_URBAN': Exclude all routes with any stop > urban_cutoff_km or outstation keywords
    # 'SUBURBAN_COMMUTER': Include routes within suburban_cutoff_km without outstation keywords
    # 'ALL': Preserve all routes without filtering
    filtering_mode: str = "STRICT_URBAN"

    # Financial / Operational benchmark parameters (from BMTC FY 2024-25 reporting)
    # Cost per kilometer in INR (8304.7 paise = 83.05 INR/km)
    benchmark_cpkm_inr: float = 83.05

    # Transfer network settings (disabled by default in Milestone 2 to avoid unobserved assumptions)
    allow_synthetic_transfers: bool = False
    max_transfer_walk_distance_m: float = 150.0
    assumed_walking_speed_mps: float = 1.2

    def resolve_paths(self, base_path: Path) -> "PipelineConfig":
        """Return a copy of config with paths resolved against the provided base_path."""
        return PipelineConfig(
            repo_root=base_path,
            gtfs_dir=base_path / self.gtfs_dir,
            output_dir=base_path / self.output_dir,
            osm_pbf_path=base_path / self.osm_pbf_path,
            bmtc_kpis_path=base_path / self.bmtc_kpis_path,
            bmtc_divisions_path=base_path / self.bmtc_divisions_path,
            bengaluru_center_lat=self.bengaluru_center_lat,
            bengaluru_center_lon=self.bengaluru_center_lon,
            urban_cutoff_km=self.urban_cutoff_km,
            suburban_cutoff_km=self.suburban_cutoff_km,
            outstation_cutoff_km=self.outstation_cutoff_km,
            outstation_keywords=self.outstation_keywords,
            filtering_mode=self.filtering_mode,
            benchmark_cpkm_inr=self.benchmark_cpkm_inr,
            allow_synthetic_transfers=self.allow_synthetic_transfers,
            max_transfer_walk_distance_m=self.max_transfer_walk_distance_m,
            assumed_walking_speed_mps=self.assumed_walking_speed_mps,
        )


@dataclass
class TerminalAccessConfig:
    """Configurable engineering thresholds for terminal and depot access modelling (Task 3.4).

    Note: Distance thresholds are engineering parameters for OSM/GTFS reconciliation,
    not official BMTC operational standards.
    """

    # Search radii in EPSG:32643 metres
    internal_road_search_radius_m: float = 75.0
    entrance_search_radius_m: float = 150.0
    entrance_to_road_snap_radius_m: float = 30.0
    public_road_search_radius_m: float = 250.0
    max_routable_connector_length_m: float = 300.0

    # Graph connectivity traversal limit along internal roads to reach a bus-accessible public road
    max_bfs_hops_to_public_road: int = 15

    # Terminal/depot identification keywords for audit grouping
    terminal_keywords: Tuple[str, ...] = (
        "BUS STATION",
        "TTMC",
        "DEPOT",
        "TERMINAL",
        "BUS STAND",
        "KEMPEGOWDA BUS",
        "MAJESTIC",
    )


@dataclass
class RoadRouterConfig:
    """Configurable policy and validation parameters for directed road-network routing (Task 3.5.1)."""

    require_bus_accessible: bool = True
    allow_service_without_bus_tag: bool = False
    min_valid_edge_length_m: float = 0.0  # Strictly greater than 0.0 required
    max_valid_edge_length_m: float = 50000.0  # Sanity upper bound for a single OSM segment


@dataclass
class TurnRestrictionConfig:
    """Configurable policy for OSM turn-restriction enforcement (Task 3.5.2)."""

    enforce_turn_restrictions: bool = True
    enforce_via_way_restrictions: bool = False
    vehicle_mode: str = "bus"
    unsupported_via_way_policy: str = "WARN_AND_TRACK"
    conditional_restriction_policy: str = "WARN_AND_IGNORE"
    malformed_relation_policy: str = "SKIP_AND_AUDIT"


@dataclass
class KShortestPathConfig:
    """Configurable parameters for Yen's K-shortest loopless path generation (Task 3.5.3).

    Thresholds are engineering parameters, not official BMTC operational standards.
    """

    k: int = 3
    max_detour_ratio: float = 1.5
    max_candidate_distance_m: Optional[float] = None
    deduplication_policy: str = "EXACT_EDGE_SEQUENCE"  # "EXACT_EDGE_SEQUENCE" or "OSM_WAY_SEQUENCE"
    max_spur_nodes_per_path: Optional[int] = None
    max_total_spur_searches: Optional[int] = None
    use_geodesic_astar: bool = False  # Enable only when edge length_m >= geodesic distance (e.g. real OSM graphs)


@dataclass
class CandidateFilterConfig:
    """Configurable corridor diversity and overlap filtering parameters (Task 3.5.4).

    Thresholds are exploratory engineering parameters, not official BMTC standards.
    """

    max_symmetric_overlap_ratio: float = 0.70
    min_unique_corridor_distance_m: float = 200.0
    physical_segment_identity_policy: str = "UNDIRECTED_NODE_PAIR"  # "UNDIRECTED_NODE_PAIR", "DIRECTED_EDGE", "DIRECTED_EDGE_KEY"
    max_retained_candidates: int = 3


@dataclass
class DiversePathConfig:
    """Configurable parameters for diversity-aware road path generation (Task 3.5.5).

    Thresholds are exploratory engineering parameters, not official BMTC standards.
    """

    target_candidate_count: int = 3
    max_detour_ratio: float = 1.5
    max_symmetric_overlap_ratio: float = 0.70
    min_unique_corridor_distance_m: float = 200.0
    strategy: str = "CORRIDOR_PENALTY"  # "CORRIDOR_PENALTY", "CORRIDOR_EXCLUSION", or "HYBRID"
    corridor_penalty_multiplier: float = 3.0
    penalty_escalation_factor: float = 1.5
    exclusion_interior_fraction: float = 0.50
    max_search_attempts: int = 8
    prioritize_diversity: bool = True
    segment_penalty_scope: str = "DIRECTED_EDGE"  # "DIRECTED_EDGE", "DIRECTED_EDGE_KEY", "OSM_WAY"
    use_geodesic_astar: bool = False  # Enable only when edge length_m >= geodesic distance (e.g. real OSM graphs)


@dataclass
class GTFSIntegrationConfig:
    """Configurable parameters for GTFS route-pattern extraction and road integration (Task 3.6.1)."""

    accept_low_confidence_snaps: bool = False
    accept_incompatible_heading_snaps: bool = False
    allow_unknown_terminal_roadside_fallback: bool = False
    generate_segment_alternatives: bool = True
    min_segment_length_for_alternatives_m: float = 500.0
    use_geodesic_astar: bool = True
    shape_coverage_tolerance_m: float = 25.0  # Engineering parameter in EPSG:32643 metres
    shape_resample_step_m: float = 10.0  # Length-weighted resampling interval in metres


@dataclass
class BatchIntegrationConfig:
    """Configurable parameters for controlled, resumable batch GTFS-to-road integration (Task 3.6.3)."""

    batch_size: int = 25
    output_dir: Path = field(default_factory=lambda: Path("outputs/batch_integration"))
    max_batches: Optional[int] = None
    resume: bool = True
    reprocess_completed: bool = False
    generate_segment_alternatives: bool = False
    geometry_format: str = "geojsonl"
    schema_version: str = "1.0.0"


@dataclass
class NetworkQualityConfig:
    """Configurable QA thresholds for network quality assessment and remediation (Task 3.6.4)."""

    output_dir: Path = field(default_factory=lambda: Path("outputs/network_quality"))
    max_plausible_shape_length_m: float = 100_000.0
    max_shape_point_jump_m: float = 2_000.0
    min_valid_shape_length_m: float = 50.0
    max_shape_length_ratio: float = 1.35
    min_shape_length_ratio: float = 0.65
    large_gap_threshold_m: float = 100.0
    extreme_gap_threshold_m: float = 1_000.0
    excessive_backtrack_distance_m: float = 1_000.0
    max_backtrack_ratio: float = 0.15
    min_pass_coverage_pct: float = 90.0
    min_review_coverage_pct: float = 70.0
    schema_version: str = "1.0.0"


@dataclass
class RevalidationConfig:
    """Configurable parameters for Task 3.6.6 restriction-aware GTFS route revalidation."""

    batch_size: int = 25
    output_dir: Path = field(default_factory=lambda: Path("outputs/restriction_aware_revalidation"))
    max_batches: Optional[int] = None
    resume: bool = True
    reprocess_completed: bool = False
    enforce_turn_restrictions: bool = True
    enforce_via_way_restrictions: bool = True
    generate_segment_alternatives: bool = False
    geometry_format: str = "geojsonl"
    schema_version: str = "1.0.0"



