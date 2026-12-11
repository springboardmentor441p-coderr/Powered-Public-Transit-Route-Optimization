"use client";

import React, { useCallback, useEffect, useState } from "react";
import { AlertCircle, RefreshCw } from "lucide-react";
import { apiClient } from "@/lib/api";
import type {
  TrafficCoverageResponse,
  TrafficForecastResponse,
  TrafficModelStatusResponse,
  TrafficObservationItem,
  TrafficStatusResponse,
} from "@/types/api";
import { EmptyState, ErrorBanner, KpiCard, LoadingSkeleton, StatusBadge, formatStatusLabel } from "@/components/UiPrimitives";

export default function TrafficIntelligencePage() {
  const [status, setStatus] = useState<TrafficStatusResponse | null>(null);
  const [coverage, setCoverage] = useState<TrafficCoverageResponse | null>(null);
  const [observations, setObservations] = useState<TrafficObservationItem[]>([]);
  const [modelStatus, setModelStatus] = useState<TrafficModelStatusResponse | null>(null);
  const [horizon, setHorizon] = useState<15 | 30 | 60>(15);
  const [segmentQuery, setSegmentQuery] = useState("1:2:0");
  const [forecast, setForecast] = useState<TrafficForecastResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);

  const reload = useCallback(() => {
    setLoading(true);
    setError(null);
    setReloadTick((t) => t + 1);
  }, []);

  useEffect(() => {
    const ac = new AbortController();
    Promise.all([
      apiClient.getTrafficStatus(ac.signal),
      apiClient.getTrafficCoverage(ac.signal),
      apiClient.getTrafficObservations({ page: 1, page_size: 25 }, ac.signal),
      apiClient.getTrafficModelStatus(ac.signal),
    ])
      .then(([st, cov, obs, ms]) => {
        setStatus(st);
        setCoverage(cov);
        setObservations(obs.items);
        setModelStatus(ms);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (ac.signal.aborted) return;
        setError(err instanceof Error ? err.message : "Failed to load traffic intelligence status.");
        setLoading(false);
      });
    return () => ac.abort();
  }, [reloadTick]);

  const checkForecast = useCallback(() => {
    if (!segmentQuery.trim()) return;
    apiClient
      .getTrafficForecast(segmentQuery.trim(), horizon)
      .then(setForecast)
      .catch(() => setForecast(null));
  }, [segmentQuery, horizon]);

  if (loading) return <LoadingSkeleton rows={5} />;
  if (error || !status || !coverage) {
    return <ErrorBanner message={error || "Traffic status unavailable."} onRetry={reload} />;
  }

  const providerDisabled =
    status.provider_status === "DISABLED" || status.data_mode === "UNAVAILABLE";
  const forecastUnavailable = !modelStatus || !modelStatus.forecast_capable;

  return (
    <div className="space-y-6">
      {/* Live Traffic Provider Status */}
      {providerDisabled ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3.5 text-amber-950">
          <div className="flex items-start gap-2.5">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
            <div>
              <p className="text-sm font-bold">
                LIVE TRAFFIC UNAVAILABLE — PROVIDER NOT CONFIGURED
              </p>
              <p className="mt-0.5 text-xs text-amber-900">
                {status.error_message ||
                  "Live road-flow feeds are not currently connected. Connect an authorized traffic feed in your deployment settings to view real-time segment speeds; synthetic speeds are never substituted."}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={reload}
            className="inline-flex items-center gap-1.5 rounded border border-amber-400 bg-white px-3 py-1.5 text-xs font-semibold text-amber-900 hover:bg-amber-100"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh Status
          </button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3">
          <div>
            <p className="text-sm font-semibold text-[#0f294a]">
              Traffic Provider: {status.provider}
            </p>
            <p className="text-xs text-slate-600">
              Last observation: {status.last_successful_observation_utc || "None recorded"}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <StatusBadge status={status.data_mode} />
            <StatusBadge status={status.provider_status} />
          </div>
        </div>
      )}

      {/* Coverage & Freshness KPIs */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          title="Provider Status"
          value={status.provider_status}
          subtitle={`Provider: ${status.provider}`}
          badge={status.data_mode}
        />
        <KpiCard
          title="Stored Observations"
          value={coverage.total_observations.toLocaleString()}
          subtitle={`Freshness TTL: ${coverage.freshness_ttl_sec}s`}
        />
        <KpiCard
          title="Matched Road Segments"
          value={coverage.matched_road_segments.toLocaleString()}
          subtitle={`Unmatched: ${coverage.unmatched_observations.toLocaleString()}`}
        />
        <KpiCard
          title="Forecast Model Status"
          value={formatStatusLabel(modelStatus?.validation_status || "UNAVAILABLE")}
          subtitle={`Historical records: ${modelStatus?.historical_record_count ?? 0}`}
          badge={modelStatus?.forecast_capable ? "Forecast Active" : "Unavailable"}
        />
      </div>

      {/* Traffic Forecasting Section (Milestone 4.3) */}
      <div className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-[#0f294a]">
              Traffic Forecasting &amp; Travel-Time Prediction (15 / 30 / 60 min)
            </h2>
            <p className="text-xs text-slate-500">
              Chronologically evaluated speed forecasts; requires validated historical traffic observations.
            </p>
          </div>
          <div className="flex items-center gap-1.5">
            {([15, 30, 60] as const).map((h) => (
              <button
                key={h}
                type="button"
                onClick={() => setHorizon(h)}
                className={`rounded px-2.5 py-1 text-xs font-semibold ${
                  horizon === h
                    ? "bg-[#0f294a] text-white"
                    : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                {h} min
              </button>
            ))}
          </div>
        </div>

        {forecastUnavailable ? (
          <div className="rounded-lg border border-slate-300 bg-slate-50 px-4 py-3 text-xs text-slate-700">
            <p className="font-bold text-[#0f294a]">
              TRAFFIC FORECAST UNAVAILABLE — INSUFFICIENT VALIDATED HISTORICAL DATA
            </p>
            <p className="mt-1">
              {modelStatus?.message ||
                "No validated historical traffic dataset is available. Synthetic or invented forecasts are never shown."}
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <input
                type="text"
                value={segmentQuery}
                onChange={(e) => setSegmentQuery(e.target.value)}
                placeholder="Segment ID (e.g. 1:2:0)"
                className="rounded border border-slate-300 px-3 py-1.5 text-xs"
              />
              <button
                type="button"
                onClick={checkForecast}
                className="rounded bg-[#0f294a] px-3 py-1.5 font-semibold text-white hover:bg-[#173a66]"
              >
                Query {horizon}-min Forecast
              </button>
            </div>
            {forecast ? (
              <div className="rounded border border-slate-200 bg-slate-50 p-3 text-xs">
                <p className="font-semibold text-[#0f294a]">
                  Segment {forecast.segment_id} · {forecast.forecast_horizon_minutes}-min Horizon
                </p>
                <p className="mt-1 text-slate-700">
                  Mode: <strong>{forecast.data_mode}</strong> · Speed:{" "}
                  <strong>{forecast.predicted_speed_kmh ?? "Unavailable"} km/h</strong> · Model:{" "}
                  {forecast.model_version} ({forecast.data_source})
                </p>
                <p className="mt-0.5 text-[11px] text-slate-500">{forecast.confidence_note}</p>
              </div>
            ) : null}
          </div>
        )}
      </div>

      {/* Observations Table */}
      <div className="rounded-lg border border-slate-200 bg-white p-5">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold text-[#0f294a]">
              Normalized Road-Segment Traffic Observations
            </h2>
            <p className="text-xs text-slate-500">{coverage.study_area}</p>
          </div>
          <StatusBadge status={status.data_mode} />
        </div>

        {observations.length === 0 ? (
          <EmptyState
            title="No traffic observations recorded"
            description="Observations appear only when a traffic provider is configured and queried. Simulated congestion data is never substituted."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-2 pr-4 font-semibold">Observed (UTC)</th>
                  <th className="py-2 pr-4 font-semibold">Mode / Quality</th>
                  <th className="py-2 pr-4 font-semibold">Speed (km/h)</th>
                  <th className="py-2 pr-4 font-semibold">Free-Flow (km/h)</th>
                  <th className="py-2 pr-4 font-semibold">Road Match</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {observations.map((obs) => (
                  <tr key={obs.record_id}>
                    <td className="py-2.5 pr-4 font-mono text-[11px] text-slate-700">
                      {obs.observed_at_utc}
                    </td>
                    <td className="py-2.5 pr-4">
                      <span className="mr-1.5 font-semibold text-[#0f294a]">{obs.data_mode}</span>
                      <span className="text-slate-500">({obs.quality_flag})</span>
                    </td>
                    <td className="py-2.5 pr-4 font-semibold text-slate-800">
                      {obs.current_speed_kmh}
                    </td>
                    <td className="py-2.5 pr-4 text-slate-600">
                      {obs.free_flow_speed_kmh ?? "—"}
                    </td>
                    <td className="py-2.5 pr-4 text-slate-600">
                      {obs.match.matched
                        ? `${obs.match.segment_id} (${obs.match.match_confidence})`
                        : `Unmatched (${obs.match.match_confidence})`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
