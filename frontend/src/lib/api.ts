import type {
  ApiErrorPayload,
  ArrivalPredictionResponse,
  DashboardSummaryResponse,
  DemandForecastResponse,
  DemandModelStatusResponse,
  GeoJSONFeatureCollection,
  HealthResponse,
  JobStatusResponse,
  NetworkEvaluationSummary,
  NetworkScenarioComparisonResponse,
  NetworkScenarioCreateRequest,
  NetworkScenarioEvaluation,
  NetworkScenarioSummary,
  OptimizationEvaluateRequest,
  OptimizationEvaluateResponse,
  PaginatedRoutesResponse,
  PaginatedStopsResponse,
  PaginatedTrafficObservationsResponse,
  PaginatedVehiclesResponse,
  PredictiveOptimizationEvaluateRequest,
  PredictiveOptimizationResponse,
  RouteDetailResponse,
  ScenarioComparisonResponse,
  ScenarioCreateRequest,
  ScenarioDetail,
  ScenarioSummaryItem,
  TrafficCoverageResponse,
  TrafficForecastResponse,
  TrafficModelStatusResponse,
  TrafficStatusResponse,
  VehicleTrackingStatusResponse,
} from "@/types/api";

const API_BASE =
  (process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/$/, "") +
  "/api/v1";

export class ApiClientError extends Error {
  status: number;
  errorCode: string;
  detail?: unknown;

  constructor(status: number, errorCode: string, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.errorCode = errorCode;
    this.detail = detail;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });

  if (!res.ok) {
    let payload: ApiErrorPayload | null = null;
    try {
      payload = (await res.json()) as ApiErrorPayload;
    } catch {
      payload = null;
    }
    throw new ApiClientError(
      res.status,
      payload?.error_code || `HTTP_${res.status}`,
      payload?.message || `Request failed with status ${res.status}`,
      payload?.detail
    );
  }
  return (await res.json()) as T;
}

function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") {
      sp.set(k, String(v));
    }
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export const apiClient = {
  getHealth: (signal?: AbortSignal) => request<HealthResponse>("/health", { signal }),

  getDashboardSummary: (signal?: AbortSignal) =>
    request<DashboardSummaryResponse>("/dashboard/summary", { signal }),

  getNetworkSummary: (signal?: AbortSignal) =>
    request<Record<string, unknown>>("/network/summary", { signal }),

  getNetworkMetrics: (signal?: AbortSignal) =>
    request<NetworkEvaluationSummary>("/network/metrics", { signal }),

  getRoutes: (
    params: { page?: number; page_size?: number; qc_decision?: string; has_incomplete?: boolean; search?: string },
    signal?: AbortSignal
  ) => request<PaginatedRoutesResponse>(`/network/routes${qs(params)}`, { signal }),

  getStops: (
    params: { page?: number; page_size?: number; routable?: boolean; snap_status?: string; bbox?: string; search?: string },
    signal?: AbortSignal
  ) => request<PaginatedStopsResponse>(`/network/stops${qs(params)}`, { signal }),

  getStopsGeoJSON: (
    params: { bbox?: string; routable?: boolean; limit?: number },
    signal?: AbortSignal
  ) => request<GeoJSONFeatureCollection>(`/network/stops/geojson${qs(params)}`, { signal }),

  getRouteDetail: (routeId: string, signal?: AbortSignal) =>
    request<RouteDetailResponse>(`/routes/${encodeURIComponent(routeId)}`, { signal }),

  getRouteGeoJSON: (routeId: string, patternId?: string, signal?: AbortSignal) =>
    request<GeoJSONFeatureCollection>(
      `/routes/${encodeURIComponent(routeId)}/geojson${qs({ pattern_id: patternId })}`,
      { signal }
    ),

  getRouteAlternatives: (
    routeId: string,
    params: { pattern_id?: string; max_detour_ratio?: number; target_candidates?: number },
    signal?: AbortSignal
  ) =>
    request<OptimizationEvaluateResponse>(
      `/routes/${encodeURIComponent(routeId)}/alternatives${qs(params)}`,
      { signal }
    ),

  evaluateOptimization: (body: OptimizationEvaluateRequest) =>
    request<OptimizationEvaluateResponse | JobStatusResponse>("/optimization/evaluate", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  getJobStatus: (jobId: string) =>
    request<JobStatusResponse>(`/optimization/jobs/${encodeURIComponent(jobId)}`),

  createScenario: (body: ScenarioCreateRequest) =>
    request<ScenarioDetail>("/scenarios", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  listScenarios: (signal?: AbortSignal) =>
    request<ScenarioSummaryItem[]>("/scenarios", { signal }),

  getScenario: (scenarioId: string, signal?: AbortSignal) =>
    request<ScenarioDetail>(`/scenarios/${encodeURIComponent(scenarioId)}`, { signal }),

  evaluateScenario: (scenarioId: string, asyncMode = false) =>
    request<ScenarioDetail | JobStatusResponse>(
      `/scenarios/${encodeURIComponent(scenarioId)}/evaluate`,
      { method: "POST", body: JSON.stringify({ async_mode: asyncMode }) }
    ),

  compareScenario: (scenarioId: string, againstScenarioId?: string) =>
    request<ScenarioComparisonResponse>(
      `/scenarios/${encodeURIComponent(scenarioId)}/comparison${qs({ against_scenario_id: againstScenarioId })}`
    ),

  createNetworkScenario: (body: NetworkScenarioCreateRequest) =>
    request<NetworkScenarioSummary>("/scenarios/network", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  listNetworkScenarios: (signal?: AbortSignal) =>
    request<NetworkScenarioSummary[]>("/scenarios/network", { signal }),

  evaluateNetworkScenario: (scenarioId: string) =>
    request<NetworkScenarioEvaluation>(
      `/scenarios/network/${encodeURIComponent(scenarioId)}/evaluate`,
      { method: "POST" }
    ),

  compareNetworkScenarios: (scenarioIds: string[]) =>
    request<NetworkScenarioComparisonResponse>("/scenarios/network/compare", {
      method: "POST",
      body: JSON.stringify({ scenario_ids: scenarioIds }),
    }),

  getTrafficStatus: (signal?: AbortSignal) =>
    request<TrafficStatusResponse>("/traffic/status", { signal }),

  getTrafficCoverage: (signal?: AbortSignal) =>
    request<TrafficCoverageResponse>("/traffic/coverage", { signal }),

  getTrafficObservations: (
    params: { page?: number; page_size?: number; data_mode?: string; matched_only?: boolean } = {},
    signal?: AbortSignal
  ) => request<PaginatedTrafficObservationsResponse>(`/traffic/observations${qs(params)}`, { signal }),

  getTrafficModelStatus: (signal?: AbortSignal) =>
    request<TrafficModelStatusResponse>("/predictions/models/status", { signal }),

  getTrafficForecast: (segmentId: string, horizonMinutes = 15, signal?: AbortSignal) =>
    request<TrafficForecastResponse>(
      `/traffic/forecast${qs({ segment_id: segmentId, horizon_minutes: horizonMinutes })}`,
      { signal }
    ),

  getDemandModelStatus: (target = "boarding_count", signal?: AbortSignal) =>
    request<DemandModelStatusResponse>(`/predictions/demand/models/status${qs({ target })}`, { signal }),

  getDemandForecast: (
    params: { route_id?: string; stop_id?: string; horizon_minutes?: number; target?: string } = {},
    signal?: AbortSignal
  ) => request<DemandForecastResponse>(`/predictions/demand${qs(params)}`, { signal }),

  getVehiclesStatus: (signal?: AbortSignal) =>
    request<VehicleTrackingStatusResponse>("/vehicles/status", { signal }),

  getVehicles: (params: { route_id?: string; page?: number; page_size?: number } = {}, signal?: AbortSignal) =>
    request<PaginatedVehiclesResponse>(`/vehicles${qs(params)}`, { signal }),

  getVehiclesGeoJSON: (routeId?: string, signal?: AbortSignal) =>
    request<GeoJSONFeatureCollection>(`/vehicles/geojson${qs({ route_id: routeId })}`, { signal }),

  getArrivalPredictions: (
    params: { vehicle_id?: string; route_id?: string; max_stops?: number } = {},
    signal?: AbortSignal
  ) => request<ArrivalPredictionResponse>(`/predictions/arrival${qs(params)}`, { signal }),

  evaluatePredictiveOptimization: (body: PredictiveOptimizationEvaluateRequest) =>
    request<PredictiveOptimizationResponse | JobStatusResponse>("/optimization/predictive", {
      method: "POST",
      body: JSON.stringify(body),
    }),
};

