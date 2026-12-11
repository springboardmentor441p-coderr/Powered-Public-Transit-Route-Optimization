"""Pydantic v2 request/response schemas for the RouteRanker FastAPI backend."""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator


class ErrorResponse(BaseModel):
    error_code: str
    message: str
    detail: Optional[Any] = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    backend_version: str
    dataset_ready: bool
    road_graph_ready: bool
    optimization_engine_ready: bool
    active_patterns_loaded: int
    urban_stops_loaded: int


class QualityDistribution(BaseModel):
    ACCEPT_FOR_NETWORK_EVALUATION: int
    ACCEPT_WITH_REVIEW_FLAG: int
    HOLD_FOR_REMEDIATION: int
    REJECT_INVALID_SOURCE_DATA: int
    HOLD_COMPLETE_SUBSET: int
    HOLD_INCOMPLETE_SUBSET: int
    operational_status: str = "NOT_OPERATIONALLY_VALIDATED"


class DashboardSummaryResponse(BaseModel):
    active_route_count: int
    stop_count: int
    scheduled_trips_per_day: int
    scheduled_vehicle_kilometres_per_day: float
    vkt_note: str
    stop_coverage_pct: float
    route_coverage_pct: float
    network_connectivity: Dict[str, Any]
    route_overlap_patterns_per_edge: float
    corridor_redundancy_pct: float
    quality_distribution: QualityDistribution
    metric_definitions: Dict[str, str]
    data_quality_warnings: List[str]


class PaginationMeta(BaseModel):
    page: int
    page_size: int
    total_items: int
    total_pages: int


class RouteListItem(BaseModel):
    route_id: str
    route_short_name: Optional[str] = None
    pattern_count: int
    complete_pattern_count: int
    incomplete_pattern_count: int
    total_trips: int
    qc_decisions: Dict[str, int]


class PaginatedRoutesResponse(BaseModel):
    pagination: PaginationMeta
    items: List[RouteListItem]


class StopListItem(BaseModel):
    stop_id: str
    stop_name: str
    lat: float
    lon: float
    snap_status: str
    terminal_classification: Optional[str] = None
    routable: bool


class PaginatedStopsResponse(BaseModel):
    pagination: PaginationMeta
    items: List[StopListItem]


class PatternDetail(BaseModel):
    pattern_id: str
    route_id: str
    route_short_name: Optional[str] = None
    direction_id: Optional[str] = None
    trip_count: int
    stop_count: int
    ordered_stop_ids: List[str]
    integration_status: str
    is_complete_route: bool
    reconstructed_distance_m: float
    total_road_edges: int
    topology_status: Optional[str] = None
    endpoint_status: Optional[str] = None
    geometry_status: Optional[str] = None
    shape_alignment_status: Optional[str] = None
    restriction_status: Optional[str] = None
    restriction_compliance_status: Optional[str] = None
    operational_status: Optional[str] = None
    updated_qc_decision: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)
    failure_reasons: List[str] = Field(default_factory=list)
    shape_comparison: Dict[str, Any] = Field(default_factory=dict)


class RouteDetailResponse(BaseModel):
    route_id: str
    route_short_name: Optional[str] = None
    pattern_count: int
    patterns: List[PatternDetail]


class GeoJSONFeature(BaseModel):
    type: Literal["Feature"] = "Feature"
    id: Optional[str] = None
    geometry: Optional[Dict[str, Any]] = None
    properties: Dict[str, Any] = Field(default_factory=dict)


class GeoJSONFeatureCollection(BaseModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: List[GeoJSONFeature] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class OptimizationEvaluateRequest(BaseModel):
    origin_stop_id: str = Field(..., min_length=1)
    destination_stop_id: str = Field(..., min_length=1)
    pattern_id: Optional[str] = None
    route_id: Optional[str] = None
    max_detour_ratio: float = Field(1.50, ge=1.0, le=3.0)
    target_candidates: int = Field(3, ge=1, le=5)
    detour_weight: float = Field(0.60, ge=0.0, le=1.0)
    diversity_weight: float = Field(0.40, ge=0.0, le=1.0)
    async_mode: bool = False

    @field_validator("origin_stop_id", "destination_stop_id")
    @classmethod
    def _strip_non_empty(cls, v: str) -> str:
        s = v.strip()
        if not s:
            raise ValueError("Stop ID must not be empty.")
        return s


class AlternativeResponseItem(BaseModel):
    rank: int
    candidate_id: str
    distance_m: float
    detour_ratio: float
    symmetric_overlap_with_baseline: float
    unique_corridor_distance_m: float
    turn_restrictions_enforced: bool
    restriction_compliant: bool
    score: float
    ranking_explanation: str
    osm_way_ids: List[int] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)


class OptimizationEvaluateResponse(BaseModel):
    status: str
    origin_stop_id: str
    destination_stop_id: str
    baseline_distance_m: float
    baseline_edge_count: int
    baseline_preserved: bool = True
    alternatives: List[AlternativeResponseItem] = Field(default_factory=list)
    geojson: GeoJSONFeatureCollection
    restriction_warnings: List[str] = Field(default_factory=list)
    failure_reason: Optional[str] = None


class JobStatusResponse(BaseModel):
    job_id: str
    job_type: str
    status: Literal["PENDING", "RUNNING", "COMPLETED", "FAILED"]
    created_at_utc: str
    completed_at_utc: Optional[str] = None
    result: Optional[Any] = None
    error: Optional[str] = None


class ScenarioCreateRequest(BaseModel):
    scenario_name: str = Field(..., min_length=1, max_length=120)
    selected_pattern_ids: List[str] = Field(..., min_length=1, max_length=50)
    baseline_reference: str = "Task_3_6_6_Restriction_Aware_Revalidation"
    detour_weight: float = Field(0.60, ge=0.0, le=1.0)
    diversity_weight: float = Field(0.40, ge=0.0, le=1.0)
    max_detour_ratio: float = Field(1.50, ge=1.0, le=3.0)


class ScenarioEvaluateRequest(BaseModel):
    async_mode: bool = False


class TrafficStatusResponse(BaseModel):
    provider: str
    provider_status: str
    connected: bool
    last_successful_observation_utc: Optional[str] = None
    observation_freshness_sec: Optional[int] = None
    is_stale: bool
    data_mode: str
    error_message: Optional[str] = None


class TrafficSegmentMatchItem(BaseModel):
    matched: bool
    segment_id: Optional[str] = None
    u_node_id: Optional[int] = None
    v_node_id: Optional[int] = None
    edge_key: Optional[int] = None
    osm_way_id: Optional[int] = None
    match_confidence: str
    distance_to_edge_m: Optional[float] = None
    bearing_diff_deg: Optional[float] = None
    candidate_count: int
    ambiguity_reason: Optional[str] = None


class TrafficObservationItem(BaseModel):
    record_id: str
    observed_at_utc: str
    received_at_utc: Optional[str] = None
    source_provider: str
    data_mode: str
    quality_flag: str
    latitude: float
    longitude: float
    current_speed_kmh: float
    free_flow_speed_kmh: Optional[float] = None
    current_travel_time_sec: Optional[float] = None
    free_flow_travel_time_sec: Optional[float] = None
    congestion_ratio: Optional[float] = None
    confidence_score: Optional[float] = None
    road_closure: Optional[bool] = None
    match: TrafficSegmentMatchItem


class PaginatedTrafficObservationsResponse(BaseModel):
    pagination: PaginationMeta
    items: List[TrafficObservationItem]


class SegmentTrafficResponse(BaseModel):
    segment_id: str
    observation_count: int
    observations: List[TrafficObservationItem]


class TrafficCoverageResponse(BaseModel):
    study_area: str
    total_observations: int
    matched_road_segments: int
    unmatched_observations: int
    matching_confidence_distribution: Dict[str, int]
    freshness_ttl_sec: int
    stale_observations: int


class TrafficForecastResponse(BaseModel):
    forecast_id: str
    segment_id: str
    forecast_horizon_minutes: int
    predicted_speed_kmh: Optional[float] = None
    model_version: str
    dataset_fingerprint: str
    data_source: str
    data_mode: str
    quality_flag: str
    prediction_timestamp_utc: str
    training_period_utc: Optional[str] = None
    data_freshness_sec: Optional[int] = None
    confidence_note: str


class TravelTimePredictionResponse(BaseModel):
    segment_id: str
    segment_length_m: Optional[float] = None
    predicted_speed_kmh: Optional[float] = None
    predicted_speed_mps: Optional[float] = None
    predicted_travel_time_sec: Optional[float] = None
    forecast_horizon_minutes: int
    prediction_timestamp_utc: str
    model_version: str
    data_source: str
    data_mode: str
    training_period_utc: Optional[str] = None
    prediction_status: str
    confidence_note: str
    data_freshness_sec: Optional[int] = None
    quality_flag: str
    reason: Optional[str] = None


class TrafficModelStatusResponse(BaseModel):
    model_available: bool
    model_version: Optional[str] = None
    validation_status: str
    dataset_available: bool
    dataset_fingerprint: Optional[str] = None
    historical_record_count: int
    last_trained_at_utc: Optional[str] = None
    supported_horizons: List[int] = Field(default_factory=list)
    forecast_capable: bool
    metrics_by_horizon: Dict[str, Any] = Field(default_factory=dict)
    message: Optional[str] = None


class TrafficModelTrainRequest(BaseModel):
    dataset_filename: Optional[str] = Field(default=None, min_length=1, max_length=128)
    model_version: str = Field(default="traffic-v0.1", min_length=1, max_length=64)


class DemandForecastResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    forecast_id: str
    route_id: str
    stop_id: Optional[str] = None
    target_field: str
    forecast_horizon_minutes: int
    predicted_value: Optional[float] = None
    model_version: str
    dataset_fingerprint: str
    data_source: str
    data_mode: str
    quality_flag: str
    prediction_timestamp_utc: str
    training_period_utc: Optional[str] = None
    confidence_note: str


class DemandModelStatusResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    target_field: str
    model_available: bool
    dataset_available: bool
    dataset_period_utc: Optional[str] = None
    dataset_fingerprint: Optional[str] = None
    historical_record_count: int
    model_version: Optional[str] = None
    validation_status: str
    last_trained_at_utc: Optional[str] = None
    supported_horizons: List[int] = Field(default_factory=list)
    forecast_capable: bool
    metrics_by_horizon: Dict[str, Any] = Field(default_factory=dict)
    message: Optional[str] = None


class DemandModelTrainRequest(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    dataset_filename: Optional[str] = Field(default=None, min_length=1, max_length=128)
    target: Literal["boarding_count", "alighting_count", "onboard_load"] = "boarding_count"
    model_version: str = Field(default="demand-v0.1", min_length=1, max_length=64)


class VehicleTrackingStatusResponse(BaseModel):
    provider: str
    provider_status: str
    connected: bool
    data_mode: str
    last_poll_utc: Optional[str] = None
    total_observed_vehicles: int
    fresh_vehicles: int
    stale_vehicles: int
    matched_vehicles: int
    unmatched_vehicles: int
    polling_active: bool
    poll_interval_sec: int
    freshness_ttl_sec: int
    error_message: Optional[str] = None


class VehicleSummaryItem(BaseModel):
    vehicle_id: str
    route_id: Optional[str] = None
    trip_id: Optional[str] = None
    direction_id: Optional[int] = None
    latitude: float
    longitude: float
    bearing_deg: Optional[float] = None
    speed_mps: Optional[float] = None
    observed_at_utc: str
    data_mode: str
    quality_flag: str
    matching_status: str
    segment_id: Optional[str] = None
    route_association_status: str
    next_stop_id: Optional[str] = None
    next_stop_name: Optional[str] = None


class PaginatedVehiclesResponse(BaseModel):
    pagination: PaginationMeta
    items: List[VehicleSummaryItem]


class UpcomingStopsResponse(BaseModel):
    vehicle_id: str
    available: bool
    route_id: Optional[str] = None
    trip_id: Optional[str] = None
    pattern_id: Optional[str] = None
    current_stop_index: Optional[int] = None
    next_stop_id: Optional[str] = None
    next_stop_name: Optional[str] = None
    upcoming_stop_ids: List[str] = Field(default_factory=list)
    association_confidence: str
    unavailable_reason: Optional[str] = None


class StopETAResponseItem(BaseModel):
    vehicle_id: str
    route_id: Optional[str] = None
    trip_id: Optional[str] = None
    stop_id: str
    stop_name: Optional[str] = None
    predicted_arrival_utc: Optional[str] = None
    remaining_travel_time_sec: Optional[float] = None
    prediction_timestamp_utc: str
    forecast_horizon_minutes: int
    data_source: str
    data_mode: str
    quality_flag: str
    prediction_status: str
    eta_method: str
    confidence_note: str
    reason: Optional[str] = None


class ArrivalPredictionResponse(BaseModel):
    items: List[StopETAResponseItem]
    data_mode: str
    message: Optional[str] = None


class PredictiveOptimizationEvaluateRequest(BaseModel):
    origin_stop_id: str = Field(..., min_length=1)
    destination_stop_id: str = Field(..., min_length=1)
    candidate_count: int = Field(3, ge=1, le=10)
    forecast_horizon_minutes: Literal[15, 30, 60] = 15
    profile: Literal[
        "BALANCED",
        "FASTEST",
        "SHORTEST",
        "LOW_RISK",
        "TRAFFIC_RESILIENT",
        "DEMAND_AWARE",
    ] = "BALANCED"
    custom_weights: Optional[Dict[str, float]] = None
    max_detour_ratio: float = Field(1.50, ge=1.0, le=3.0)
    route_id: Optional[str] = None
    scenario_id: Optional[str] = None
    require_live_evidence: bool = False
    async_mode: bool = False


class PredictiveObjectiveItem(BaseModel):
    objective_id: str
    raw_value: Optional[float] = None
    unit: str
    direction: str
    data_source: str
    data_mode: str
    quality_status: str
    observed_at_utc: Optional[str] = None
    available: bool
    unavailable_reason: Optional[str] = None
    normalized_value: Optional[float] = None
    weight: Optional[float] = None
    weighted_contribution: Optional[float] = None


class PredictiveCandidateResponseItem(BaseModel):
    rank: int
    candidate_id: str
    distance_m: float
    predicted_travel_time_sec: Optional[float] = None
    traffic_exposure: Optional[float] = None
    operational_risk_score: float
    demand_suitability: Optional[float] = None
    vehicle_suitability: Optional[float] = None
    weighted_score: float
    pareto_status: str
    pareto_explanation: str
    delta_distance_m: Optional[float] = None
    applied_weights: Dict[str, float]
    excluded_objectives: Dict[str, str]
    objectives: Dict[str, PredictiveObjectiveItem]
    explanation: str


class PredictiveOptimizationResponse(BaseModel):
    optimization_id: str
    timestamp_utc: str
    profile: str
    forecast_horizon_minutes: int
    evaluation_mode: str
    production_evidence_backed: bool
    baseline_distance_m: Optional[float] = None
    baseline_predicted_travel_time_sec: Optional[float] = None
    baseline_operational_risk_score: Optional[float] = None
    candidates: List[PredictiveCandidateResponseItem]
    pareto_non_dominated_ids: List[str]
    pareto_dominated_ids: List[str]
    rejected_candidates: List[Dict[str, str]] = Field(default_factory=list)
    missing_evidence: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    geojson: Optional[GeoJSONFeatureCollection] = None


class NetworkEdgeInput(BaseModel):
    u: int
    v: int
    key: int = 0
    length_m: float = Field(..., gt=0.0)
    bus_accessible: bool = True


class NetworkRouteInput(BaseModel):
    route_id: str = Field(..., min_length=1)
    pattern_id: str = Field(..., min_length=1)
    route_short_name: str = ""
    ordered_stop_ids: List[str] = Field(..., min_length=2)
    ordered_nodes: List[int] = Field(..., min_length=2)
    edges: List[NetworkEdgeInput] = Field(..., min_length=1)
    distance_m: float = Field(..., gt=0.0)
    scheduled_trips_per_day: float = Field(0.0, ge=0.0)
    is_complete_topology: bool = True
    terminal_verified: bool = True
    restriction_compliant: bool = True
    detour_ratio_vs_baseline: float = Field(1.0, ge=1.0)


class NetworkScenarioOperationInput(BaseModel):
    operation_id: str = Field(..., min_length=1)
    operation_type: Literal["ADD_ROUTE", "REMOVE_ROUTE", "REPLACE_ROUTE", "MODIFY_ROUTE"]
    target_route_id: str = Field(..., min_length=1)
    target_pattern_id: Optional[str] = None
    replacement_route: Optional[NetworkRouteInput] = None
    reason: str = ""


class NetworkScenarioConstraintsInput(BaseModel):
    max_detour_ratio: float = Field(1.50, ge=1.0, le=3.0)
    min_stop_coverage_ratio: float = Field(0.0, ge=0.0, le=1.0)
    max_route_overlap_ratio: float = Field(1.0, ge=0.0, le=1.0)
    min_connectivity_ratio: float = Field(0.0, ge=0.0, le=1.0)
    min_geometry_quality_ratio: float = Field(0.0, ge=0.0, le=1.0)
    require_turn_restriction_compliance: bool = True
    require_terminal_access: bool = True


class NetworkScenarioCreateRequest(BaseModel):
    scenario_name: str = Field(..., min_length=1, max_length=120)
    description: str = ""
    baseline_version: str = "Task_3_6_6_Baseline"
    profile: Literal[
        "BALANCED",
        "FASTEST",
        "SHORTEST",
        "LOW_RISK",
        "TRAFFIC_RESILIENT",
        "DEMAND_AWARE",
    ] = "BALANCED"
    operations: List[NetworkScenarioOperationInput] = Field(default_factory=list, max_length=200)
    constraints: NetworkScenarioConstraintsInput = Field(default_factory=NetworkScenarioConstraintsInput)


class NetworkScenarioCompareRequest(BaseModel):
    scenario_ids: List[str] = Field(..., min_length=1, max_length=50)






