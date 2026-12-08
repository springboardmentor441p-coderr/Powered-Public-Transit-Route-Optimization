/**
 * API Client for RouteRanker v2.0
 */

const BASE_URL = '/api';

export interface SourceRecord {
  dataset_id: string;
  snapshot_id: string;
  catalog_retrieved_date: string;
  sha256: string;
  status: string;
  byte_size: number;
  source_url?: string;
}

export interface SnapshotWindow {
  snapshot_id: string;
  catalog_retrieved_date: string;
  service_date_from: string;
  service_date_to: string;
}

export interface DataCoverage {
  total_sources: number;
  sources: SourceRecord[];
  snapshot_windows: SnapshotWindow[];
  matched_rows_count: number;
  unmatched_schedule_rows_count: number;
  total_service_dates: number;
  total_routes: number;
  zero_rides_count: number;
  quality_checks: Record<string, string>;
}

export interface RouteSummary {
  route: string;
  route_short_name: string;
  total_boardings: number;
  avg_daily_boardings: number;
  service_days: number;
  served_stops_count: number;
  exclusive_stops_count: number;
  cluster_id?: number;
}

export interface RouteHistoryItem {
  route: string;
  service_date: string;
  daytype: string;
  rides: number;
  scheduled_trips?: number;
  scheduled_service_hours?: number;
  source_snapshot?: string;
  lag_7d?: number;
  seasonal_mean?: number;
}

export interface RouteHistoryResponse {
  route: string;
  total_observations: number;
  date_from: string;
  date_to: string;
  latest_available_date?: string | null;
  release_delay_assumption?: string | null;
  history: RouteHistoryItem[];
}

export interface RouteGroupSummary {
  cluster_id: number;
  route_count: number;
  routes: string[];
  mean_rides: number;
  mean_wd_we_ratio: number;
  mean_scheduled_trips?: number | null;
  mean_scheduled_service_hours?: number | null;
}

export interface RouteGroupsResponse {
  n_clusters: number;
  total_routes: number;
  model_version: string;
  note: string;
  groups: RouteGroupSummary[];
}

export interface RankingItem {
  route: string;
  daytype: string;
  observed_demand: number;
  n_obs: number;
  scheduled_trips: number;
  scheduled_service_hours: number;
  boardings_per_scheduled_trip: number;
  boardings_per_scheduled_service_hour: number;
  service_productivity_metric_rank?: number;
  is_eligible: boolean;
  demand_trend: number;
  overlap_review_flag: boolean;
  planner_review_reasons: string[];
  cluster_id?: number;
}

export interface RankingsResponse {
  daytype: string;
  total_routes: number;
  eligible_routes_count: number;
  rankings: RankingItem[];
}

export interface PairwiseOverlap {
  route_a: string;
  route_b: string;
  shared_stops_count: number;
  jaccard_similarity: number;
  smaller_route_overlap: number;
  stops_count_a: number;
  stops_count_b: number;
  shared_stops_list?: string;
}

export interface RouteCompareResponse {
  routes: Array<{
    route: string;
    total_boardings: number;
    avg_daily_boardings: number;
    total_scheduled_trips: number;
    total_scheduled_service_hours: number;
    boardings_per_scheduled_trip: number;
    boardings_per_scheduled_service_hour: number;
    served_stops_count: number;
    exclusive_stops_count: number;
  }>;
  pairwise_overlaps: PairwiseOverlap[];
  geometry_snapshot_version: string;
}

export interface ForecastDataPoint {
  service_date: string;
  daytype: string;
  actual_rides?: number | null;
  predicted_rides?: number | null;
  lag_7d?: number | null;
  seasonal_mean?: number | null;
  rides_28_days_before?: number | null;
  rides_28_days_before_available?: number;
  status?: 'ok' | 'fallback' | 'insufficient_history' | string;
  reason_code?: string;
  actual_revealed?: boolean;
}

export interface ForecastsResponse {
  route: string;
  status: 'ok' | 'fallback' | 'insufficient_history' | string;
  reason_code: string;
  model_version: string;
  issued_at: string;
  latest_available_date?: string | null;
  release_delay_assumption: string;
  pooled_metrics: Record<string, any>;
  route_metrics?: Record<string, any>;
  data_points: ForecastDataPoint[];
}

export interface ReplayStateResponse {
  replay_id: string;
  route: string;
  experiment: string;
  status: 'paused' | 'running' | 'completed' | string;
  virtual_date: string;
  start_date: string;
  end_date: string;
  playback_speed: number;
  reporting_delay_days: number;
  latest_available_date: string;
  release_delay_assumption: string;
  model_version: string;
  issued_at: string;
  target_day?: ForecastDataPoint | null;
  timeline: ForecastDataPoint[];
}

export interface ScenarioRequest {
  route: string;
  daytype?: string;
  service_date?: string;
  proposed_trips?: number;
  frequency_change_pct?: number;
  duration_assumption?: number;
}

export interface ScenarioResponse {
  route: string;
  daytype: string;
  service_date?: string;
  trip_duration_hours_assumed: number;
  boardings_held_constant: number;
  baseline: {
    scheduled_trips: number;
    scheduled_service_hours: number;
    boardings_per_scheduled_trip: number;
    boardings_per_scheduled_service_hour: number;
  };
  scenario: {
    scheduled_trips: number;
    scheduled_service_hours: number;
    boardings_per_scheduled_trip: number;
    boardings_per_scheduled_service_hour: number;
  };
  difference: {
    trips_delta: number;
    service_hours_delta: number;
    frequency_change_pct: number;
    boardings_per_trip_delta: number;
    boardings_per_hour_delta: number;
  };
  missing_operational_constraints: string[];
}

export interface MetricScore {
  label: string;
  n: number;
  mae: number;
  rmse: number;
  wape: number | null;
  wape_available: boolean;
}

export interface ModelValTest {
  val: MetricScore;
  test: MetricScore;
}

export interface ExperimentSummary {
  split: string;
  split_sizes: {
    train: number;
    val: number;
    test: number;
  };
  baselines: Record<string, ModelValTest>;
  models: Record<string, ModelValTest>;
  route_level_summary?: {
    best_model: string | null;
    route_count: number;
    median_mae: number | null;
    median_rmse: number | null;
    median_wape: number | null;
  };
}

export interface ModelEvaluationResponse {
  artifact_version: string;
  generated_at: string;
  metadata: {
    artifact_version?: string;
    release_delay_assumption?: string;
    exclude_lag1?: boolean;
    release_delay_days?: number;
    feature_schema?: Record<string, string[]>;
    training_date_ranges?: Record<string, { train: string[]; val: string[]; test: string[] }>;
  };
  demand_only: ExperimentSummary | null;
  matched_service: ExperimentSummary | null;
  controlled_comparison: {
    split: string;
    demand_only_aligned: ExperimentSummary | null;
    demand_plus_service: ExperimentSummary | null;
    comparison: {
      rf_test_wape_demand_only?: number | null;
      rf_test_wape_with_service?: number | null;
      wape_delta?: number | null;
    };
  } | null;
  productivity_summary?: {
    n_routes_total: number;
    n_eligible_wd: number;
    top5_weekday: Array<{
      route_short_name: string;
      daytype: string;
      boardings_per_scheduled_service_hour: number;
      service_productivity_metric_rank: number;
    }>;
  } | null;
  clustering_summary?: {
    n_clusters: number;
    cluster_sizes: Record<string, number>;
  } | null;
}

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  mode: string;
}

export const api = {
  async getHealth(): Promise<HealthResponse> {
    const res = await fetch(`${BASE_URL}/health`);
    if (!res.ok) throw new Error('Backend health check failed');
    return res.json();
  },

  async getModelEvaluation(): Promise<ModelEvaluationResponse> {
    const res = await fetch(`${BASE_URL}/models/evaluation`);
    if (!res.ok) throw new Error('Failed to fetch model evaluation metrics');
    return res.json();
  },
  async getCoverage(): Promise<DataCoverage> {
    const res = await fetch(`${BASE_URL}/data/coverage`);
    if (!res.ok) throw new Error('Failed to fetch coverage data');
    return res.json();
  },

  async getRoutes(daytype?: string): Promise<{ total_routes: number; routes: RouteSummary[] }> {
    const url = daytype ? `${BASE_URL}/routes?daytype=${daytype}` : `${BASE_URL}/routes`;
    const res = await fetch(url);
    if (!res.ok) throw new Error('Failed to fetch routes');
    return res.json();
  },

  async getRouteHistory(
    route: string,
    daytype?: string,
    asOfDate?: string,
    reportingDelayDays?: number
  ): Promise<RouteHistoryResponse> {
    const params = new URLSearchParams();
    if (daytype) params.set('daytype', daytype);
    if (asOfDate) params.set('as_of_date', asOfDate);
    if (reportingDelayDays !== undefined) params.set('reporting_delay_days', String(reportingDelayDays));
    const qs = params.toString();
    const url = qs ? `${BASE_URL}/routes/${route}/history?${qs}` : `${BASE_URL}/routes/${route}/history`;
    const res = await fetch(url);
    if (!res.ok) throw new Error(`Failed to fetch history for route ${route}`);
    return res.json();
  },

  async getRouteGroups(): Promise<RouteGroupsResponse> {
    const res = await fetch(`${BASE_URL}/route-groups`);
    if (!res.ok) throw new Error('Failed to fetch route groups');
    return res.json();
  },

  async getRankings(daytype: string = 'W', sortBy: string = 'service_productivity_metric_rank', order: string = 'asc', eligibleOnly: boolean = false): Promise<RankingsResponse> {
    const res = await fetch(`${BASE_URL}/rankings?daytype=${daytype}&sort_by=${sortBy}&order=${order}&eligible_only=${eligibleOnly}`);
    if (!res.ok) throw new Error('Failed to fetch rankings');
    return res.json();
  },

  async compareRoutes(routes: string[]): Promise<RouteCompareResponse> {
    const query = routes.map(r => `routes=${encodeURIComponent(r)}`).join('&');
    const res = await fetch(`${BASE_URL}/routes/compare?${query}`);
    if (!res.ok) throw new Error('Failed to compare routes');
    return res.json();
  },

  async getForecasts(route: string, experiment: string = 'matched_service'): Promise<ForecastsResponse> {
    const res = await fetch(`${BASE_URL}/forecasts?route=${encodeURIComponent(route)}&experiment=${experiment}`);
    if (!res.ok) throw new Error(`Failed to fetch forecasts for route ${route}`);
    return res.json();
  },

  async runScenario(payload: ScenarioRequest): Promise<ScenarioResponse> {
    const res = await fetch(`${BASE_URL}/scenarios`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error('Failed to execute scenario calculation');
    return res.json();
  },

  async createReplay(payload: {
    route: string;
    experiment?: string;
    start_date?: string;
    end_date?: string;
    playback_speed?: number;
    reporting_delay_days?: number;
  }): Promise<ReplayStateResponse> {
    const res = await fetch(`${BASE_URL}/replays`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error('Failed to initialize historical replay');
    return res.json();
  },

  async getReplay(replayId: string): Promise<ReplayStateResponse> {
    const res = await fetch(`${BASE_URL}/replays/${encodeURIComponent(replayId)}`);
    if (!res.ok) throw new Error('Failed to fetch replay state');
    return res.json();
  },

  async controlReplay(
    replayId: string,
    payload: {
      action: 'start' | 'pause' | 'advance' | 'reset';
      days?: number;
      playback_speed?: number;
      reporting_delay_days?: number;
    }
  ): Promise<ReplayStateResponse> {
    const res = await fetch(`${BASE_URL}/replays/${encodeURIComponent(replayId)}/control`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error('Failed to update replay state');
    return res.json();
  },
};
