"use client";

import React, { useCallback, useEffect, useState } from "react";
import { AlertCircle, RefreshCw } from "lucide-react";
import { apiClient } from "@/lib/api";
import type {
  GeoJSONFeatureCollection,
  StopETAResponseItem,
  VehicleSummaryItem,
  VehicleTrackingStatusResponse,
} from "@/types/api";
import { MapLibreView } from "@/components/MapLibreView";
import { EmptyState, ErrorBanner, KpiCard, LoadingSkeleton, StatusBadge } from "@/components/UiPrimitives";

export default function LiveBusTrackingPage() {
  const [status, setStatus] = useState<VehicleTrackingStatusResponse | null>(null);
  const [vehicles, setVehicles] = useState<VehicleSummaryItem[]>([]);
  const [vehiclesGeoJSON, setVehiclesGeoJSON] = useState<GeoJSONFeatureCollection | null>(null);
  const [selectedVehicle, setSelectedVehicle] = useState<VehicleSummaryItem | null>(null);
  const [etas, setEtas] = useState<StopETAResponseItem[]>([]);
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
      apiClient.getVehiclesStatus(ac.signal),
      apiClient.getVehicles({ page: 1, page_size: 50 }, ac.signal),
      apiClient.getVehiclesGeoJSON(undefined, ac.signal),
    ])
      .then(([st, vRes, gRes]) => {
        setStatus(st);
        setVehicles(vRes.items);
        setVehiclesGeoJSON(gRes);
        if (vRes.items.length > 0) {
          setSelectedVehicle((prev) => prev || vRes.items[0]);
        }
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (ac.signal.aborted) return;
        setError(err instanceof Error ? err.message : "Failed to load vehicle tracking status.");
        setLoading(false);
      });
    return () => ac.abort();
  }, [reloadTick]);

  useEffect(() => {
    if (!selectedVehicle) return;
    const ac = new AbortController();
    apiClient
      .getArrivalPredictions({ vehicle_id: selectedVehicle.vehicle_id, max_stops: 5 }, ac.signal)
      .then((res) => setEtas(res.items))
      .catch(() => setEtas([]));
    return () => ac.abort();
  }, [selectedVehicle]);

  if (loading) return <LoadingSkeleton rows={5} />;
  if (error || !status) {
    return <ErrorBanner message={error || "Vehicle tracking status unavailable."} onRetry={reload} />;
  }

  const unavailable =
    status.provider_status === "DISABLED" || status.data_mode === "UNAVAILABLE";

  return (
    <div className="space-y-6">
      {unavailable ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3.5 text-amber-950">
          <div className="flex items-start gap-2.5">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
            <div>
              <p className="text-sm font-bold">
                LIVE BUS TRACKING UNAVAILABLE — AUTHORIZED BMTC AVL/GPS FEED REQUIRED
              </p>
              <p className="mt-0.5 text-xs text-amber-900">
                {status.error_message ||
                  "Live fleet telemetry is not currently connected. Connect an authorized BMTC GTFS-RT or AVL vehicle feed in your deployment settings to track active buses; simulated vehicles are never substituted."}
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

      {/* Tracking Overview KPIs */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <KpiCard
          title="Observed Vehicles"
          value={status.total_observed_vehicles.toLocaleString()}
          subtitle={`Provider: ${status.provider}`}
          badge={status.data_mode}
        />
        <KpiCard
          title="Fresh Positions"
          value={status.fresh_vehicles.toLocaleString()}
          subtitle={`TTL: ${status.freshness_ttl_sec}s`}
        />
        <KpiCard
          title="Stale Positions"
          value={status.stale_vehicles.toLocaleString()}
          subtitle="Exceeds freshness TTL"
        />
        <KpiCard
          title="Matched Vehicles"
          value={status.matched_vehicles.toLocaleString()}
          subtitle={`Unmatched: ${status.unmatched_vehicles.toLocaleString()}`}
        />
        <KpiCard
          title="AVL Provider Status"
          value={status.provider_status}
          subtitle={status.polling_active ? `Polling every ${status.poll_interval_sec}s` : "Polling inactive"}
        />
      </div>

      {/* Live Map + Vehicle Details & ETA Panel */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="lg:col-span-8">
          <MapLibreView
            stopsGeoJSON={vehiclesGeoJSON}
            showRoutes={false}
            showStops={true}
            heightClass="h-[520px]"
          />
        </div>

        <div className="flex flex-col gap-4 lg:col-span-4">
          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-[#0f294a]">Tracked Vehicles</h2>
              <StatusBadge status={status.data_mode} />
            </div>
            {vehicles.length === 0 ? (
              <EmptyState
                title="No live vehicles observed"
                description="Validated vehicle positions will appear here when an authorized BMTC AVL/GPS feed is active."
              />
            ) : (
              <div className="max-h-48 space-y-1.5 overflow-y-auto text-xs">
                {vehicles.map((v) => (
                  <button
                    key={v.vehicle_id}
                    type="button"
                    onClick={() => setSelectedVehicle(v)}
                    className={`flex w-full items-center justify-between rounded border px-3 py-2 text-left ${
                      selectedVehicle?.vehicle_id === v.vehicle_id
                        ? "border-[#0f294a] bg-[#0f294a]/5 text-[#0f294a]"
                        : "border-slate-200 hover:bg-slate-50"
                    }`}
                  >
                    <div>
                      <p className="font-semibold">{v.vehicle_id}</p>
                      <p className="text-[11px] text-slate-500">
                        Route: {v.route_id || "Unknown"} · {v.matching_status}
                      </p>
                    </div>
                    <StatusBadge status={v.quality_flag} />
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="rounded-lg border border-slate-200 bg-white p-4 text-xs">
            <h2 className="text-sm font-semibold text-[#0f294a]">Vehicle Details &amp; Upcoming ETAs</h2>
            {!selectedVehicle ? (
              <p className="mt-2 text-slate-500">Select a vehicle to inspect telemetry and stop ETAs.</p>
            ) : (
              <div className="mt-2 space-y-2">
                <p>
                  <strong>Vehicle:</strong> {selectedVehicle.vehicle_id} · <strong>Route:</strong>{" "}
                  {selectedVehicle.route_id || "Unknown"} · <strong>Trip:</strong>{" "}
                  {selectedVehicle.trip_id || "Unknown"}
                </p>
                <p>
                  <strong>Speed:</strong>{" "}
                  {selectedVehicle.speed_mps != null ? `${selectedVehicle.speed_mps} m/s` : "—"} ·{" "}
                  <strong>Bearing:</strong>{" "}
                  {selectedVehicle.bearing_deg != null ? `${selectedVehicle.bearing_deg}°` : "—"}
                </p>
                <p className="text-[11px] text-slate-500">
                  Observed: {selectedVehicle.observed_at_utc} · Next Stop:{" "}
                  {selectedVehicle.next_stop_name || selectedVehicle.next_stop_id || "Unavailable"}
                </p>

                <div className="border-t border-slate-100 pt-2">
                  {etas.length === 0 ? (
                    <p className="text-slate-500">No upcoming stop ETAs available.</p>
                  ) : (
                    <ul className="space-y-1.5">
                      {etas.map((e) => (
                        <li key={e.stop_id} className="rounded border border-slate-100 bg-slate-50 p-2">
                          <div className="flex items-center justify-between font-medium text-slate-800">
                            <span>{e.stop_name || e.stop_id}</span>
                            <span>
                              {e.remaining_travel_time_sec != null
                                ? `${Math.round(e.remaining_travel_time_sec / 60)} min`
                                : "Unavailable"}
                            </span>
                          </div>
                          <p className="text-[10px] text-slate-500">
                            {e.eta_method} · {e.data_mode} · {e.quality_flag}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

