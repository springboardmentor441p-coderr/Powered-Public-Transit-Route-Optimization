"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Search } from "lucide-react";
import { apiClient } from "@/lib/api";
import type { GeoJSONFeatureCollection, RouteDetailResponse } from "@/types/api";
import { MapLibreView } from "@/components/MapLibreView";
import { EmptyState, ErrorBanner, LoadingSkeleton, StatusBadge } from "@/components/UiPrimitives";

function RouteAnalysisInner() {
  const searchParams = useSearchParams();
  const initialRouteId = searchParams.get("routeId") || "1030";

  const [routeInput, setRouteInput] = useState(initialRouteId);
  const [activeRouteQuery, setActiveRouteQuery] = useState(initialRouteId);
  const [routeDetail, setRouteDetail] = useState<RouteDetailResponse | null>(null);
  const [selectedPatternId, setSelectedPatternId] = useState<string>("");
  const [routeGeoJSON, setRouteGeoJSON] = useState<GeoJSONFeatureCollection | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const triggerLoad = (rid: string) => {
    if (!rid.trim()) return;
    setLoading(true);
    setError(null);
    setActiveRouteQuery(rid.trim());
  };

  useEffect(() => {
    const ac = new AbortController();
    apiClient
      .getRouteDetail(activeRouteQuery, ac.signal)
      .then((det) => {
        setRouteDetail(det);
        const firstPid = det.patterns[0]?.pattern_id || "";
        setSelectedPatternId(firstPid);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (ac.signal.aborted) return;
        setRouteDetail(null);
        setRouteGeoJSON(null);
        setError(err instanceof Error ? err.message : "Route not found.");
        setLoading(false);
      });
    return () => ac.abort();
  }, [activeRouteQuery]);

  useEffect(() => {
    if (!routeDetail || !selectedPatternId) return;
    const ac = new AbortController();
    apiClient
      .getRouteGeoJSON(routeDetail.route_id, selectedPatternId, ac.signal)
      .then(setRouteGeoJSON)
      .catch(() => {
        /* handled cleanly */
      });
    return () => ac.abort();
  }, [routeDetail, selectedPatternId]);

  const activePattern = routeDetail?.patterns.find((p) => p.pattern_id === selectedPatternId) || routeDetail?.patterns[0];

  return (
    <div className="space-y-5">
      {/* Route Selector Bar */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          triggerLoad(routeInput);
        }}
        className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 bg-white p-4"
      >
        <div className="relative flex-1 min-w-[220px]">
          <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            value={routeInput}
            onChange={(e) => setRouteInput(e.target.value)}
            placeholder="Enter GTFS route_id (e.g. 1030, 1007)..."
            className="w-full rounded border border-slate-300 py-1.5 pl-9 pr-3 text-sm focus:border-[#0f294a] focus:outline-none"
          />
        </div>
        <button
          type="submit"
          className="rounded bg-[#0f294a] px-4 py-1.5 text-sm font-semibold text-white hover:bg-[#1e3a5f]"
        >
          Load Route
        </button>
      </form>

      {loading ? <LoadingSkeleton rows={5} /> : null}
      {error ? <ErrorBanner message={error} onRetry={() => triggerLoad(routeInput)} /> : null}

      {!loading && !error && routeDetail && activePattern ? (
        <div className="space-y-5">
          {/* Pattern Tabs */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white p-4">
            <div>
              <h2 className="text-base font-bold text-[#0f294a]">
                Route {routeDetail.route_short_name || routeDetail.route_id} (ID: {routeDetail.route_id})
              </h2>
              <p className="text-xs text-slate-500">{routeDetail.pattern_count} extracted VALID pattern(s)</p>
            </div>
            <div className="flex flex-wrap gap-2">
              {routeDetail.patterns.map((p) => (
                <button
                  key={p.pattern_id}
                  type="button"
                  onClick={() => setSelectedPatternId(p.pattern_id)}
                  className={`rounded border px-3 py-1 text-xs font-medium ${
                    p.pattern_id === activePattern.pattern_id
                      ? "border-[#0f294a] bg-[#0f294a] text-white"
                      : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  Dir {p.direction_id ?? "?"} · {p.stop_count} stops
                </button>
              ))}
            </div>
          </div>

          {/* 7-Dimension Validation Matrix */}
          <div className="grid grid-cols-1 gap-3 rounded-lg border border-slate-200 bg-white p-4 sm:grid-cols-2 lg:grid-cols-4">
            <div className="min-w-0">
              <p className="text-[11px] font-semibold uppercase text-slate-500">Topology</p>
              <div className="mt-1"><StatusBadge status={activePattern.topology_status} /></div>
            </div>
            <div className="min-w-0">
              <p className="text-[11px] font-semibold uppercase text-slate-500">Geometry Validation</p>
              <div className="mt-1"><StatusBadge status={activePattern.geometry_status} /></div>
            </div>
            <div className="min-w-0">
              <p className="text-[11px] font-semibold uppercase text-slate-500">Restriction Compliance</p>
              <div className="mt-1"><StatusBadge status={activePattern.restriction_compliance_status} /></div>
            </div>
            <div className="min-w-0">
              <p className="text-[11px] font-semibold uppercase text-slate-500">Operational Status</p>
              <div className="mt-1"><StatusBadge status={activePattern.operational_status} /></div>
            </div>
          </div>

          {/* Map & Ordered Stop Sequence */}
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
            <div className="lg:col-span-2">
              <MapLibreView
                routeGeoJSON={routeGeoJSON}
                showRoutes={true}
                showStops={false}
                heightClass="h-[420px]"
              />
            </div>

            <div className="rounded-lg border border-slate-200 bg-white p-4">
              <h3 className="text-sm font-semibold text-[#0f294a]">
                Pattern Metrics &amp; Ordered Stops ({activePattern.stop_count})
              </h3>
              <dl className="mt-2 grid grid-cols-2 gap-2 border-b border-slate-100 pb-3 text-xs">
                <div>
                  <dt className="text-slate-500">Reconstructed Dist</dt>
                  <dd className="font-semibold">{(activePattern.reconstructed_distance_m / 1000).toFixed(2)} km</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Directed Edges</dt>
                  <dd className="font-semibold">{activePattern.total_road_edges}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Scheduled Trips</dt>
                  <dd className="font-semibold">{activePattern.trip_count}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">QC Decision</dt>
                  <dd><StatusBadge status={activePattern.updated_qc_decision} /></dd>
                </div>
              </dl>

              {activePattern.failure_reasons.length > 0 ? (
                <div className="mt-3 rounded border border-rose-200 bg-rose-50 p-2.5 text-xs text-rose-900">
                  <strong>Incomplete Reasons:</strong> {activePattern.failure_reasons.join(", ")}
                </div>
              ) : null}

              <ol className="mt-3 max-h-60 space-y-1 overflow-y-auto text-xs text-slate-700">
                {activePattern.ordered_stop_ids.map((sid, idx) => (
                  <li key={`${sid}-${idx}`} className="flex items-center gap-2 rounded bg-slate-50 px-2.5 py-1">
                    <span className="w-5 text-[10px] font-semibold text-slate-400">{idx + 1}.</span>
                    <span className="font-mono">{sid}</span>
                  </li>
                ))}
              </ol>
            </div>
          </div>
        </div>
      ) : !loading && !error ? (
        <EmptyState title="Select a route" description="Enter a GTFS route_id above to inspect its patterns." />
      ) : null}
    </div>
  );
}

export default function RouteAnalysisPage() {
  return (
    <Suspense fallback={<LoadingSkeleton rows={4} />}>
      <RouteAnalysisInner />
    </Suspense>
  );
}

