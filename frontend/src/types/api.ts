export interface ApiErrorPayload {
  error_code: string;
  message: string;
  detail?: unknown;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  backend_version: string;
  dataset_ready: boolean;
  road_graph_ready: boolean;
  optimization_engine_ready: boolean;
  active_patterns_loaded: number;
  urban_stops_loaded: number;
}

export interface QualityDistribution {
  ACCEPT_FOR_NETWORK_EVALUATION: number;
  ACCEPT_WITH_REVIEW_FLAG: number;
  HOLD_FOR_REMEDIATION: number;
  REJECT_INVALID_SOURCE_DATA: number;
  HOLD_COMPLETE_SUBSET: number;
  HOLD_INCOMPLETE_SUBSET: number;
  operational_status: string;
}

export interface DashboardSummaryResponse {
  active_route_count: number;
  stop_count: number;
  scheduled_trips_per_day: number;
  scheduled_vehicle_kilometres_per_day: number;
  vkt_note: string;
  stop_coverage_pct: number;
  route_coverage_pct: number;
  network_connectivity: {
    road_largest_scc_node_ratio?: number | null;
    transit_giant_wcc_ratio?: number | null;
  };
  route_overlap_patterns_per_edge: number;
  corridor_redundancy_pct: number;
  quality_distribution: QualityDistribution;
  metric_definitions: Record<string, string>;
  data_quality_warnings: string[];
}

export interface MetricEntry {
  name: string;
  value: unknown;
  unit: string;
  calculation_method: string;
  source: string;
  limitations: string;
  confidence_status: string;
}

export interface NetworkEvaluationSummary {
  generated_at_utc: string;
  network_structure: Record<string, MetricEntry>;
  service_and_coverage: Record<string, MetricEntry>;
  geometry_and_efficiency: Record<string, MetricEntry>;
  operational_indicators: Record<string, MetricEntry>;
  warnings: string[];
  limitations: string[];
}

export interface PaginationMeta {
  page: number;
  page_size: number;
  total_items: number;
  total_pages: number;
}

export interface RouteListItem {
  route_id: string;
  route_short_name?: string | null;
  pattern_count: number;
  complete_pattern_count: number;
  incomplete_pattern_count: number;
  total_trips: number;
  qc_decisions: Record<string, number>;
}

export interface PaginatedRoutesResponse {
  pagination: PaginationMeta;
  items: RouteListItem[];
}

export interface StopListItem {
  stop_id: string;
  stop_name: string;
  lat: number;
  lon: number;
  snap_status: string;
  terminal_classification?: string | null;
  routable: boolean;
}

export interface PaginatedStopsResponse {
  pagination: PaginationMeta;
  items: StopListItem[];
}

export interface GeoJSONFeature {
  type: "Feature";
  id?: string | null;
  geometry: {
    type: string;
    coordinates: unknown;
  } | null;
  properties: Record<string, unknown>;
}

export interface GeoJSONFeatureCollection {
  type: "FeatureCollection";
  features: GeoJSONFeature[];
  metadata: Record<string, unknown>;
}

export interface PatternDetail {
  pattern_id: string;
  route_id: string;
  route_short_name?: string | null;
  direction_id?: string | null;
  trip_count: number;
  stop_count: number;
  ordered_stop_ids: string[];
  integration_status: string;
  is_complete_route: boolean;
  reconstructed_distance_m: number;
  total_road_edges: number;
  topology_status?: string | null;
  endpoint_status?: string | null;
  geometry_status?: string | null;
  shape_alignment_status?: string | null;
  restriction_status?: string | null;
  restriction_compliance_status?: string | null;
  operational_status?: string | null;
  updated_qc_decision?: string | null;
  warnings: string[];
  failure_reasons: string[];
  shape_comparison: Record<string, unknown>;
}

export interface RouteDetailResponse {
  route_id: string;
  route_short_name?: string | null;
  pattern_count: number;
  patterns: PatternDetail[];
}

export interface OptimizationEvaluateRequest {
  origin_stop_id: string;
  destination_stop_id: string;
  pattern_id?: string;
  route_id?: string;
  max_detour_ratio: number;
  target_candidates: number;
  detour_weight: number;
  diversity_weight: number;
  async_mode: boolean;
}

export interface AlternativeResponseItem {
  rank: number;
  candidate_id: string;
  distance_m: number;
  detour_ratio: number;
  symmetric_overlap_with_baseline: number;
  unique_corridor_distance_m: number;
  turn_restrictions_enforced: boolean;
  restriction_compliant: boolean;
  score: number;
  ranking_explanation: string;
  osm_way_ids: number[];
  warnings: string[];
}

export interface OptimizationEvaluateResponse {
  status: string;
  origin_stop_id: string;
  destination_stop_id: string;
  baseline_distance_m: number;
  baseline_edge_count: number;
  baseline_preserved: boolean;
  alternatives: AlternativeResponseItem[];
  geojson: GeoJSONFeatureCollection;
  restriction_warnings: string[];
  failure_reason?: string | null;
}

export interface JobStatusResponse {
  job_id: string;
  job_type: string;
  status: "PENDING" | "RUNNING" | "COMPLETED" | "FAILED";
  created_at_utc: string;
  completed_at_utc?: string | null;
  result?: unknown;
  error?: string | null;
}

export interface ScenarioSummaryItem {
  scenario_id: string;
  scenario_name: string;
  status: string;
  created_at_utc: string;
  selected_patterns_count: number;
}

export interface ScenarioCreateRequest {
  scenario_name: string;
  selected_pattern_ids: string[];
  baseline_reference?: string;
  detour_weight: number;
  diversity_weight: number;
  max_detour_ratio: number;
}

export interface ScenarioDetail {
  scenario_id: string;
  scenario_name: string;
  baseline_reference: string;
  selected_pattern_ids: string[];
  ranking_criteria: Record<string, number>;
  proposals: Array<Record<string, unknown>>;
  evaluation_metrics: Record<string, unknown>;
  changes_from_baseline: Record<string, unknown>;
  warnings: string[];
  limitations: string[];
  created_at_utc: string;
  status: string;
}

export interface ScenarioComparisonResponse {
  scenario_id?: string;
  scenario_name?: string;
  baseline_reference?: string;
  status?: string;
  changes_from_baseline?: Record<string, unknown>;
  warnings?: string[];
  limitations?: string[];
  scenario_a?: { scenario_id: string; scenario_name: string; summary: Record<string, unknown> };
  scenario_b?: { scenario_id: string; scenario_name: string; summary: Record<string, unknown> };
  delta_patterns_with_alternatives?: number;
}

export interface TrafficStatusResponse {
  provider: string;
  provider_status: string;
  connected: boolean;
  last_successful_observation_utc?: string | null;
  observation_freshness_sec?: number | null;
  is_stale: boolean;
  data_mode: string;
  error_message?: string | null;
}

export interface TrafficSegmentMatchItem {
  matched: boolean;
  segment_id?: string | null;
  u_node_id?: number | null;
  v_node_id?: number | null;
  edge_key?: number | null;
  osm_way_id?: number | null;
  match_confidence: string;
  distance_to_edge_m?: number | null;
  bearing_diff_deg?: number | null;
  candidate_count: number;
  ambiguity_reason?: string | null;
}

export interface TrafficObservationItem {
  record_id: string;
  observed_at_utc: string;
  received_at_utc?: string | null;
  source_provider: string;
  data_mode: string;
  quality_flag: string;
  latitude: number;
  longitude: number;
  current_speed_kmh: number;
  free_flow_speed_kmh?: number | null;
  current_travel_time_sec?: number | null;
  free_flow_travel_time_sec?: number | null;
  congestion_ratio?: number | null;
  confidence_score?: number | null;
  road_closure?: boolean | null;
  match: TrafficSegmentMatchItem;
}

export interface PaginatedTrafficObservationsResponse {
  pagination: PaginationMeta;
  items: TrafficObservationItem[];
}

export interface TrafficCoverageResponse {
  study_area: string;
  total_observations: number;
  matched_road_segments: number;
  unmatched_observations: number;
  matching_confidence_distribution: Record<string, number>;
  freshness_ttl_sec: number;
  stale_observations: number;
}

export interface TrafficModelStatusResponse {
  model_available: boolean;
  model_version?: string | null;
  validation_status: string;
  dataset_available: boolean;
  dataset_fingerprint?: string | null;
  historical_record_count: number;
  last_trained_at_utc?: string | null;
  supported_horizons: number[];
  forecast_capable: boolean;
  metrics_by_horizon: Record<string, Record<string, unknown>>;
  message?: string | null;
}

export interface TrafficForecastResponse {
  forecast_id: string;
  segment_id: string;
  forecast_horizon_minutes: number;
  predicted_speed_kmh?: number | null;
  model_version: string;
  dataset_fingerprint: string;
  data_source: string;
  data_mode: string;
  quality_flag: string;
  prediction_timestamp_utc: string;
  training_period_utc?: string | null;
  data_freshness_sec?: number | null;
  confidence_note: string;
}

export interface DemandModelStatusResponse {
  target_field: string;
  model_available: boolean;
  dataset_available: boolean;
  dataset_period_utc?: string | null;
  dataset_fingerprint?: string | null;
  historical_record_count: number;
  model_version?: string | null;
  validation_status: string;
  last_trained_at_utc?: string | null;
  supported_horizons: number[];
  forecast_capable: boolean;
  metrics_by_horizon: Record<string, Record<string, unknown>>;
  message?: string | null;
}

export interface DemandForecastResponse {
  forecast_id: string;
  route_id: string;
  stop_id?: string | null;
  target_field: string;
  forecast_horizon_minutes: number;
  predicted_value?: number | null;
  model_version: string;
  dataset_fingerprint: string;
  data_source: string;
  data_mode: string;
  quality_flag: string;
  prediction_timestamp_utc: string;
  training_period_utc?: string | null;
  confidence_note: string;
}

export interface VehicleTrackingStatusResponse {
  provider: string;
  provider_status: string;
  connected: boolean;
  data_mode: string;
  last_poll_utc?: string | null;
  total_observed_vehicles: number;
  fresh_vehicles: number;
  stale_vehicles: number;
  matched_vehicles: number;
  unmatched_vehicles: number;
  polling_active: boolean;
  poll_interval_sec: number;
  freshness_ttl_sec: number;
  error_message?: string | null;
}

export interface VehicleSummaryItem {
  vehicle_id: string;
  route_id?: string | null;
  trip_id?: string | null;
  direction_id?: number | null;
  latitude: number;
  longitude: number;
  bearing_deg?: number | null;
  speed_mps?: number | null;
  observed_at_utc: string;
  data_mode: string;
  quality_flag: string;
  matching_status: string;
  segment_id?: string | null;
  route_association_status: string;
  next_stop_id?: string | null;
  next_stop_name?: string | null;
}

export interface PaginatedVehiclesResponse {
  pagination: PaginationMeta;
  items: VehicleSummaryItem[];
}

export interface StopETAResponseItem {
  vehicle_id: string;
  route_id?: string | null;
  trip_id?: string | null;
  stop_id: string;
  stop_name?: string | null;
  predicted_arrival_utc?: string | null;
  remaining_travel_time_sec?: number | null;
  prediction_timestamp_utc: string;
  forecast_horizon_minutes: number;
  data_source: string;
  data_mode: string;
  quality_flag: string;
  prediction_status: string;
  eta_method: string;
  confidence_note: string;
  reason?: string | null;
}

export interface ArrivalPredictionResponse {
  items: StopETAResponseItem[];
  data_mode: string;
  message?: string | null;
}

export interface PredictiveOptimizationEvaluateRequest {
  origin_stop_id: string;
  destination_stop_id: string;
  candidate_count?: number;
  forecast_horizon_minutes?: 15 | 30 | 60;
  profile?: "BALANCED" | "FASTEST" | "SHORTEST" | "LOW_RISK" | "TRAFFIC_RESILIENT" | "DEMAND_AWARE";
  max_detour_ratio?: number;
  async_mode?: boolean;
}

export interface PredictiveCandidateResponseItem {
  rank: number;
  candidate_id: string;
  distance_m: number;
  predicted_travel_time_sec?: number | null;
  traffic_exposure?: number | null;
  operational_risk_score: number;
  demand_suitability?: number | null;
  vehicle_suitability?: number | null;
  weighted_score: number;
  pareto_status: string;
  pareto_explanation: string;
  delta_distance_m?: number | null;
  applied_weights: Record<string, number>;
  excluded_objectives: Record<string, string>;
  objectives?: Record<
    string,
    { available?: boolean; quality_status?: string; unavailable_reason?: string | null }
  >;
  explanation: string;
}

export interface PredictiveOptimizationResponse {
  optimization_id: string;
  timestamp_utc: string;
  profile: string;
  forecast_horizon_minutes: number;
  evaluation_mode: string;
  production_evidence_backed: boolean;
  baseline_distance_m?: number | null;
  baseline_predicted_travel_time_sec?: number | null;
  baseline_operational_risk_score?: number | null;
  candidates: PredictiveCandidateResponseItem[];
  pareto_non_dominated_ids: string[];
  pareto_dominated_ids: string[];
  rejected_candidates: Array<Record<string, string>>;
  missing_evidence: string[];
  warnings: string[];
  geojson?: GeoJSONFeatureCollection | null;
}

export interface NetworkScenarioCreateRequest {
  scenario_name: string;
  description?: string;
  baseline_version?: string;
  profile?: "BALANCED" | "FASTEST" | "SHORTEST" | "LOW_RISK" | "TRAFFIC_RESILIENT" | "DEMAND_AWARE";
  operations: Array<{
    operation_id: string;
    operation_type: "ADD_ROUTE" | "REMOVE_ROUTE" | "REPLACE_ROUTE" | "MODIFY_ROUTE";
    target_route_id: string;
    target_pattern_id?: string | null;
    reason?: string;
    replacement_route?: {
      route_id: string;
      pattern_id: string;
      route_short_name: string;
      ordered_stop_ids: string[];
      ordered_nodes: number[];
      edges: Array<{ u: number; v: number; key: number; length_m: number; bus_accessible: boolean }>;
      distance_m: number;
      scheduled_trips_per_day?: number;
      detour_ratio_vs_baseline?: number;
    };
  }>;
  constraints?: {
    max_detour_ratio?: number;
    min_stop_coverage_ratio?: number;
    max_route_overlap_ratio?: number;
    min_connectivity_ratio?: number;
    min_geometry_quality_ratio?: number;
    require_turn_restriction_compliance?: boolean;
    require_terminal_access?: boolean;
  };
}

export interface NetworkScenarioSummary {
  scenario_id: string;
  scenario_name: string;
  description: string;
  baseline_version: string;
  baseline_fingerprint?: string;
  profile: string;
  status: string;
  evidence_quality: string;
  created_at_utc: string;
  operations_count: number;
  warnings: string[];
  validation_errors?: string[];
}

export interface NetworkMetricsSnapshot {
  unique_stops_served: number;
  stop_coverage_ratio: number;
  route_coverage_count: number;
  unserved_stops_count: number;
  newly_served_stops: string[];
  lost_stop_coverage: string[];
  weakly_connected_components: number;
  strongly_connected_components: number;
  largest_component_ratio: number;
  reachability_pairs_ratio: number;
  route_count: number;
  pattern_count: number;
  scheduled_trips: number;
  scheduled_vkt_km: number;
  mean_route_overlap_ratio: number;
  corridor_redundancy_ratio: number;
  route_geometry_quality_ratio: number | null;
  road_access_uncertainty_ratio?: number | null;
  turn_restriction_compliant_ratio?: number | null;
  unavailable_metrics?: Record<string, string>;
  schedule_metrics_note: string;
}

export interface NetworkScenarioEvaluation {
  scenario_id: string;
  scenario_name: string;
  baseline_version: string;
  baseline_fingerprint?: string;
  status: string;
  evidence_quality: string;
  evaluated_at_utc: string;
  baseline_metrics: NetworkMetricsSnapshot;
  scenario_metrics: NetworkMetricsSnapshot;
  absolute_changes: Record<string, number | null>;
  percentage_changes: Record<string, number | null>;
  route_changes: { added: string[]; removed: string[]; modified: string[] };
  objective_raw_values: Record<string, number | null>;
  constraint_violations: string[];
  warnings: string[];
  pareto_status?: string | null;
  pareto_explanation?: string | null;
  weighted_score?: number | null;
}

export interface NetworkScenarioComparisonResponse {
  comparable: boolean;
  incompatibility_reason?: string;
  pareto_non_dominated_ids: string[];
  scenarios: NetworkScenarioEvaluation[];
  warnings: string[];
}






