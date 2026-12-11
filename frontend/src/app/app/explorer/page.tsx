"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import { apiClient } from "@/lib/api";
import type { GeoJSONFeatureCollection, RouteListItem, StopListItem } from "@/types/api";
import { MapLibreView } from "@/components/MapLibreView";
import { EmptyState, ErrorBanner, LoadingSkeleton } from "@/components/UiPrimitives";

export default function NetworkExplorerPage() {
  const [routes, setRoutes] = useState<RouteListItem[]>([]);
  const [routePage, setRoutePage] = useState(1);
  const [routeTotalPages, setRouteTotalPages] = useState(1);
  const [routeSearch, setRouteSearch] = useState("");
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null);
  const [routeGeoJSON, setRouteGeoJSON] = useState<GeoJSONFeatureCollection | null>(null);

  const [stops, setStops] = useState<StopListItem[]>([]);
  const [stopSearch, setStopSearch] = useState("");
  const [routableFilter, setRoutableFilter] = useState<string>("all");
  const [stopsGeoJSON, setStopsGeoJSON] = useState<GeoJSONFeatureCollection | null>(null);
  const [bbox, setBbox] = useState<string | undefined>(undefined);

  const [showRoutes, setShowRoutes] = useState(true);
  const [showStops, setShowStops] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);

  const retryRoutes = useCallback(() => {
    setLoading(true);
    setError(null);
    setReloadTick((t) => t + 1);
  }, []);

  useEffect(() => {
    const ac = new AbortController();
    apiClient
      .getRoutes({ page: routePage, page_size: 12, search: routeSearch || undefined }, ac.signal)
      .then((res) => {
        setRoutes(res.items);
        setRouteTotalPages(res.pagination.total_pages);
        setLoading(false);
      })
      .catch((err: unknown) => {
        if (ac.signal.aborted) return;
        setError(err instanceof Error ? err.message : "Failed to load routes.");
        setLoading(false);
      });
    return () => ac.abort();
  }, [routePage, routeSearch, reloadTick]);

  useEffect(() => {
    const ac = new AbortController();
    const routable = routableFilter === "all" ? undefined : routableFilter === "true";
    Promise.all([
      apiClient.getStops({ page: 1, page_size: 12, routable, bbox, search: stopSearch || undefined }, ac.signal),
      apiClient.getStopsGeoJSON({ bbox, routable, limit: 400 }, ac.signal),
    ])
      .then(([stList, stGeo]) => {
        setStops(stList.items);
        setStopsGeoJSON(stGeo);
      })
      .catch(() => {
        /* ignore aborted requests during pan */
      });
    return () => ac.abort();
  }, [bbox, routableFilter, stopSearch]);

  useEffect(() => {
    if (!selectedRouteId) return;
    const ac = new AbortController();
    apiClient
      .getRouteGeoJSON(selectedRouteId, undefined, ac.signal)
      .then(setRouteGeoJSON)
      .catch((err: unknown) => {
        if (!ac.signal.aborted) {
          setError(err instanceof Error ? err.message : "Failed to load route geometry.");
        }
      });
    return () => ac.abort();
  }, [selectedRouteId]);

  const handleBoundsChange = useCallback((b: string) => {
    setBbox(b);
  }, []);

  return (
    <div className="space-y-5">
      {error ? <ErrorBanner message={error} onRetry={retryRoutes} /> : null}

      {/* Layer Controls */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white p-3.5 text-xs">
        <div className="flex flex-wrap items-center gap-4">
          <label className="inline-flex cursor-pointer items-center gap-2 font-medium text-slate-700">
            <input
              type="checkbox"
              checked={showRoutes}
              onChange={(e) => setShowRoutes(e.target.checked)}
              className="accent-[#0f294a]"
            />
            Show Selected Route Geometry
          </label>
          <label className="inline-flex cursor-pointer items-center gap-2 font-medium text-slate-700">
            <input
              type="checkbox"
              checked={showStops}
              onChange={(e) => setShowStops(e.target.checked)}
              className="accent-[#0f294a]"
            />
            Show Urban Stops (Max 400 in viewport)
          </label>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-slate-500">Stop Filter:</span>
          <select
            value={routableFilter}
            onChange={(e) => setRoutableFilter(e.target.value)}
            className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-800"
          >
            <option value="all">All Stops</option>
            <option value="true">Routable Only</option>
            <option value="false">Non-Routable Only</option>
          </select>
        </div>
      </div>

      {/* Main Split View: Map occupies majority of workspace + Route/Stop Explorer */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        <div className="lg:col-span-8 xl:col-span-9">
          <MapLibreView
            routeGeoJSON={routeGeoJSON}
            stopsGeoJSON={stopsGeoJSON}
            showRoutes={showRoutes}
            showStops={showStops}
            heightClass="h-[580px] lg:h-[640px]"
            onBoundsChange={handleBoundsChange}
          />
        </div>

        <div className="flex flex-col gap-4 lg:col-span-4 xl:col-span-3">
          {selectedRouteId ? (
            <div className="rounded-lg border border-[#0f294a]/20 bg-[#0f294a]/5 p-3.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <p className="font-semibold text-[#0f294a]">
                  Selected Route: {routes.find((r) => r.route_id === selectedRouteId)?.route_short_name || selectedRouteId}
                </p>
                <button
                  type="button"
                  onClick={() => {
                    setSelectedRouteId(null);
                    setRouteGeoJSON(null);
                  }}
                  className="rounded border border-slate-300 bg-white px-2 py-0.5 text-[10px] font-medium text-slate-600 hover:bg-slate-50"
                >
                  Clear
                </button>
              </div>
              <p className="mt-1 text-[11px] text-slate-600">
                ID: <code>{selectedRouteId}</code> · {routeGeoJSON?.features?.length ?? 0} geometry feature(s)
              </p>
            </div>
          ) : null}
          {/* Route Search & Paginated List */}
          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-semibold text-[#0f294a]">Bus Routes</h2>
            <div className="relative mt-2">
              <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-400" />
              <input
                type="text"
                value={routeSearch}
                onChange={(e) => {
                  setRouteSearch(e.target.value);
                  setRoutePage(1);
                }}
                placeholder="Search route ID or short name..."
                className="w-full rounded border border-slate-300 py-1.5 pl-8 pr-3 text-xs focus:border-[#0f294a] focus:outline-none"
              />
            </div>

            {loading ? (
              <div className="mt-3">
                <LoadingSkeleton rows={3} />
              </div>
            ) : routes.length === 0 ? (
              <div className="mt-3">
                <EmptyState title="No routes found" description="Adjust your search filter." />
              </div>
            ) : (
              <div className="mt-3 max-h-60 space-y-1.5 overflow-y-auto pr-1">
                {routes.map((rt) => {
                  const active = selectedRouteId === rt.route_id;
                  return (
                    <div
                      key={rt.route_id}
                      onClick={() => setSelectedRouteId(rt.route_id)}
                      className={`flex cursor-pointer items-center justify-between rounded border px-3 py-2 text-xs transition-colors ${
                        active
                          ? "border-[#0f294a] bg-[#0f294a]/5 text-[#0f294a]"
                          : "border-slate-200 hover:bg-slate-50"
                      }`}
                    >
                      <div>
                        <p className="font-semibold">
                          {rt.route_short_name || rt.route_id}{" "}
                          <span className="font-normal text-slate-500">({rt.route_id})</span>
                        </p>
                        <p className="text-[11px] text-slate-500">
                          {rt.complete_pattern_count}/{rt.pattern_count} complete · {rt.total_trips} trips
                        </p>
                      </div>
                      <Link
                        href={`/app/routes?routeId=${encodeURIComponent(rt.route_id)}`}
                        onClick={(e) => e.stopPropagation()}
                        className="rounded border border-slate-300 bg-white px-2 py-1 text-[10px] font-semibold text-[#0f294a] hover:bg-slate-100"
                      >
                        Analyze
                      </Link>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="mt-3 flex items-center justify-between border-t border-slate-100 pt-2 text-xs text-slate-600">
              <span>
                Page {routePage} of {routeTotalPages}
              </span>
              <div className="flex gap-1">
                <button
                  type="button"
                  disabled={routePage <= 1}
                  onClick={() => setRoutePage((p) => Math.max(1, p - 1))}
                  className="rounded border border-slate-300 p-1 disabled:opacity-40"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  disabled={routePage >= routeTotalPages}
                  onClick={() => setRoutePage((p) => p + 1)}
                  className="rounded border border-slate-300 p-1 disabled:opacity-40"
                >
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </div>

          {/* Stop Search */}
          <div className="rounded-lg border border-slate-200 bg-white p-4">
            <h2 className="text-sm font-semibold text-[#0f294a]">Viewport Stops</h2>
            <div className="relative mt-2">
              <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-400" />
              <input
                type="text"
                value={stopSearch}
                onChange={(e) => setStopSearch(e.target.value)}
                placeholder="Search stop ID or name..."
                className="w-full rounded border border-slate-300 py-1.5 pl-8 pr-3 text-xs focus:border-[#0f294a] focus:outline-none"
              />
            </div>
            <div className="mt-3 max-h-44 space-y-1 overflow-y-auto text-xs">
              {stops.map((st) => (
                <div key={st.stop_id} className="flex items-center justify-between rounded border border-slate-100 px-2.5 py-1.5">
                  <div className="truncate pr-2">
                    <p className="truncate font-medium text-slate-800">{st.stop_name || st.stop_id}</p>
                    <p className="text-[10px] text-slate-500">
                      ID: {st.stop_id} · {st.snap_status}
                    </p>
                  </div>
                  <span
                    className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                      st.routable ? "bg-emerald-50 text-emerald-700" : "bg-rose-50 text-rose-700"
                    }`}
                  >
                    {st.routable ? "Routable" : "Blocked"}
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

