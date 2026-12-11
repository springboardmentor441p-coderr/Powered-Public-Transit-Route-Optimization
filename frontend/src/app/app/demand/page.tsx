"use client";

import React, { useCallback, useEffect, useState } from "react";
import { AlertCircle, RefreshCw } from "lucide-react";
import { apiClient } from "@/lib/api";
import type { DemandForecastResponse, DemandModelStatusResponse } from "@/types/api";
import { ErrorBanner, KpiCard, LoadingSkeleton, StatusBadge, formatStatusLabel } from "@/components/UiPrimitives";

const TARGETS = [
  { id: "boarding_count", label: "Boarding Count" },
  { id: "alighting_count", label: "Alighting Count" },
  { id: "onboard_load", label: "Onboard Passenger Load" },
] as const;

const HORIZONS = [15, 30, 60, 1440] as const;

export default function PassengerDemandPage() {
  const [target, setTarget] = useState<(typeof TARGETS)[number]["id"]>("boarding_count");
  const [horizon, setHorizon] = useState<(typeof HORIZONS)[number]>(15);
  const [routeId, setRouteId] = useState("1030");
  const [stopId, setStopId] = useState("");
  const [modelStatus, setModelStatus] = useState<DemandModelStatusResponse | null>(null);
  const [forecast, setForecast] = useState<DemandForecastResponse | null>(null);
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
    apiClient
      .getDemandModelStatus(target, ac.signal)
      .then((ms) => {
        setModelStatus(ms);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (ac.signal.aborted) return;
        setError(err instanceof Error ? err.message : "Failed to load passenger-demand status.");
        setLoading(false);
      });
    return () => ac.abort();
  }, [target, reloadTick]);

  const queryForecast = useCallback(() => {
    apiClient
      .getDemandForecast({
        route_id: routeId.trim() || undefined,
        stop_id: stopId.trim() || undefined,
        horizon_minutes: horizon,
        target,
      })
      .then(setForecast)
      .catch(() => setForecast(null));
  }, [routeId, stopId, horizon, target]);

  if (loading) return <LoadingSkeleton rows={4} />;
  if (error || !modelStatus) {
    return <ErrorBanner message={error || "Passenger-demand status unavailable."} onRetry={reload} />;
  }

  const unavailable = !modelStatus.forecast_capable;

  return (
    <div className="space-y-6">
      {unavailable ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3.5 text-amber-950">
          <div className="flex items-start gap-2.5">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
            <div>
              <p className="text-sm font-bold">
                PASSENGER-DEMAND FORECAST UNAVAILABLE — AUTHORIZED HISTORICAL RIDERSHIP DATA REQUIRED
              </p>
              <p className="mt-0.5 text-xs text-amber-900">
                No authorized BMTC ETM/APC boarding, alighting, or passenger-load dataset is loaded.
                Scheduled GTFS trips are never substituted for passenger demand.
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
      ) : null}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          title="Demand Model Status"
          value={formatStatusLabel(modelStatus.validation_status)}
          subtitle={`Target: ${modelStatus.target_field}`}
          badge={modelStatus.forecast_capable ? "Forecast Active" : "Unavailable"}
        />
        <KpiCard
          title="Historical Records"
          value={modelStatus.historical_record_count.toLocaleString()}
          subtitle={modelStatus.dataset_period_utc || "No dataset loaded"}
        />
        <KpiCard
          title="Supported Horizons"
          value={
            modelStatus.supported_horizons.length
              ? modelStatus.supported_horizons.map((h) => (h === 1440 ? "1d" : `${h}m`)).join(", ")
              : "None"
          }
          subtitle={`Model: ${modelStatus.model_version || "Untrained"}`}
        />
        <KpiCard
          title="Data Availability"
          value={modelStatus.dataset_available ? "Loaded" : "Unavailable"}
          subtitle="Requires authorized BMTC/DULT ETM or APC"
        />
      </div>

      {/* Target & Horizon Controls */}
      <div className="rounded-lg border border-slate-200 bg-white p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-[#0f294a]">
              Route &amp; Stop Demand Forecast Explorer
            </h2>
            <p className="text-xs text-slate-500">
              Boarding count, alighting count, and onboard load are modeled independently.
            </p>
          </div>
          <StatusBadge status={modelStatus.forecast_capable ? "FORECAST" : "UNAVAILABLE"} />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {TARGETS.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTarget(t.id)}
              className={`rounded px-3 py-1.5 text-xs font-semibold ${
                target === t.id
                  ? "bg-[#0f294a] text-white"
                  : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {HORIZONS.map((h) => (
            <button
              key={h}
              type="button"
              onClick={() => setHorizon(h)}
              className={`rounded px-2.5 py-1 font-semibold ${
                horizon === h
                  ? "bg-slate-800 text-white"
                  : "border border-slate-200 bg-slate-50 text-slate-700"
              }`}
            >
              {h === 1440 ? "1 day" : `${h} min`}
            </button>
          ))}
          <input
            type="text"
            value={routeId}
            onChange={(e) => setRouteId(e.target.value)}
            placeholder="Route ID (e.g. 1030)"
            className="rounded border border-slate-300 px-3 py-1.5 text-xs"
          />
          <input
            type="text"
            value={stopId}
            onChange={(e) => setStopId(e.target.value)}
            placeholder="Optional Stop ID"
            className="rounded border border-slate-300 px-3 py-1.5 text-xs"
          />
          <button
            type="button"
            onClick={queryForecast}
            className="rounded bg-[#0f294a] px-3 py-1.5 font-semibold text-white hover:bg-[#173a66]"
          >
            Check Forecast
          </button>
        </div>

        {forecast ? (
          <div className="rounded border border-slate-200 bg-slate-50 p-3 text-xs">
            <p className="font-semibold text-[#0f294a]">
              Route {forecast.route_id} · Target: {forecast.target_field} · Horizon:{" "}
              {forecast.forecast_horizon_minutes === 1440
                ? "1 day"
                : `${forecast.forecast_horizon_minutes} min`}
            </p>
            <p className="mt-1 text-slate-700">
              Mode: <strong>{forecast.data_mode}</strong> · Predicted:{" "}
              <strong>{forecast.predicted_value ?? "Unavailable"}</strong> · Model:{" "}
              {forecast.model_version}
            </p>
            <p className="mt-0.5 text-[11px] text-slate-500">{forecast.confidence_note}</p>
          </div>
        ) : null}
      </div>
    </div>
  );
}

