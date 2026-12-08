import React, { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../lib/api';
import { ProvenanceBanner } from '../components/ProvenanceBanner';
import { TransitMap } from '../components/map/TransitMap';
import {
  Button,
  ErrorState,
  Input,
  LoadingState,
  Panel,
  PanelHeader,
} from '../components/ui/Primitives';

export function NetworkExplorerPage() {
  const [search, setSearch] = useState('');
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null);
  const [filterMode, setFilterMode] = useState<'active' | 'observed' | 'all'>('active');

  const { data: routesRes, isLoading, error, refetch } = useQuery({
    queryKey: ['network-routes'],
    queryFn: async () => (await api.get('/routes?limit=500')).data,
  });

  const { data: liveVehiclesRes } = useQuery({
    queryKey: ['network-live-vehicles'],
    queryFn: async () => (await api.get('/realtime/vehicles?scope=manhattan&limit=500')).data,
    refetchInterval: 15000,
  });

  const { data: liveTelemetry } = useQuery({
    queryKey: ['network-live-telemetry'],
    queryFn: async () => (await api.get('/realtime/telemetry')).data,
    refetchInterval: 30000,
  });

  const { data: coverageRes } = useQuery({
    queryKey: ['network-coverage'],
    queryFn: async () => (await api.get('/network/coverage')).data,
  });

  const activeRouteId = selectedRouteId || routesRes?.routes?.[0]?.id || null;

  const { data: detailRes } = useQuery({
    queryKey: ['route-detail', activeRouteId],
    queryFn: async () => (await api.get(`/routes/${encodeURIComponent(activeRouteId!)}`)).data,
    enabled: Boolean(activeRouteId),
  });

  const filteredRoutes = useMemo(() => {
    const items = routesRes?.routes || [];
    return items.filter((r: any) => {
      if (filterMode === 'active' && !r.has_scheduled_trips) return false;
      if (filterMode === 'observed' && !(r.observed_hours > 0)) return false;
      if (!search.trim()) return true;
      const q = search.toLowerCase();
      return (
        r.route_short_name.toLowerCase().includes(q) ||
        r.route_long_name.toLowerCase().includes(q) ||
        r.id.toLowerCase().includes(q)
      );
    });
  }, [routesRes, search, filterMode]);

  if (isLoading) return <LoadingState message="Loading GTFS routes and stop geometry..." />;
  if (error) {
    return (
      <ErrorState
        message={(error as any)?.response?.data?.error || 'Failed to load network explorer.'}
        onRetry={() => void refetch()}
      />
    );
  }

  const selectedRoute = detailRes?.route;
  const routeStops = detailRes?.stops || [];
  const stopSequence = detailRes?.stopSequence || [];
  const overlaps = detailRes?.overlaps || [];
  const gtfsQualityWarnings: string[] = detailRes?.gtfsQualityWarnings || [];
  const summaryCounts = routesRes?.summaryCounts;
  const routeLiveMetric = (liveTelemetry?.routeOperationalMetrics || []).find((m: any) => m.routeId === activeRouteId);

  const mapRoutes = useMemo(() => {
    const withGeom = filteredRoutes.filter((r: any) => r.has_geometry);
    if (selectedRoute && Array.isArray(selectedRoute.geometry) && selectedRoute.geometry.length >= 2) {
      return [selectedRoute, ...withGeom.filter((r: any) => r.id !== selectedRoute.id).slice(0, 44)];
    }
    return withGeom.slice(0, 45);
  }, [filteredRoutes, selectedRoute]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-100">Network Explorer</h1>
        <p className="text-sm text-slate-400 mt-1">
          Explore GTFS route alignments, ordered stop sequences, weekday/weekend schedules, and missing network data.
        </p>
      </div>

      <ProvenanceBanner
        categories={['SCHEDULED', 'OBSERVED']}
        note="Live GTFS-RT vehicle positions are overlaid on the static GTFS route geometry."
      />

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Route List Sidebar */}
        <Panel className="lg:col-span-4 flex flex-col max-h-[760px]">
          <PanelHeader
            title={`Routes (${filteredRoutes.length})`}
            subtitle={
              summaryCounts
                ? `${summaryCounts.withTrips} w/ trips · ${summaryCounts.observed} w/ demand · ${summaryCounts.totalAll} total`
                : 'Filter corridors by schedule or demand availability.'
            }
          />
          <div className="space-y-2.5 mb-3">
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter route short/long name..."
              className="w-full"
            />
            <div className="grid grid-cols-3 gap-1 p-1 bg-[#0F192B] rounded-lg text-[11px]">
              <button
                type="button"
                onClick={() => setFilterMode('active')}
                className={`py-1.5 rounded-md transition-colors cursor-pointer whitespace-nowrap ${
                  filterMode === 'active' ? 'bg-[#1E2D47] text-teal-300 font-medium' : 'text-slate-400'
                }`}
              >
                Active Trips
              </button>
              <button
                type="button"
                onClick={() => setFilterMode('observed')}
                className={`py-1.5 rounded-md transition-colors cursor-pointer whitespace-nowrap ${
                  filterMode === 'observed' ? 'bg-[#1E2D47] text-teal-300 font-medium' : 'text-slate-400'
                }`}
              >
                Observed
              </button>
              <button
                type="button"
                onClick={() => setFilterMode('all')}
                className={`py-1.5 rounded-md transition-colors cursor-pointer whitespace-nowrap ${
                  filterMode === 'all' ? 'bg-[#1E2D47] text-teal-300 font-medium' : 'text-slate-400'
                }`}
              >
                All GTFS
              </button>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto divide-y divide-slate-400/10 pr-1">
            {filteredRoutes.map((r: any) => {
              const active = r.id === activeRouteId;
              return (
                <button
                  key={r.id}
                  type="button"
                  onClick={() => setSelectedRouteId(r.id)}
                  className={`w-full text-left py-2.5 px-2.5 rounded-lg transition-colors cursor-pointer ${
                    active ? 'bg-teal-500/15' : 'hover:bg-slate-800/40'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-sm text-teal-400">
                      {r.route_short_name}
                    </span>
                    <span
                      className={`font-mono text-xs tabular-nums ${
                        r.has_scheduled_trips ? 'text-slate-400' : 'text-amber-400'
                      }`}
                    >
                      {r.has_scheduled_trips ? `${r.scheduled_trips_weekday} trips/day` : '0 trips'}
                    </span>
                  </div>
                  <div className="text-xs text-slate-300 truncate mt-0.5">{r.route_long_name}</div>
                  <div className="text-[11px] text-slate-500 mt-1">
                    {r.stop_count} stops · {r.route_length_km} km · {r.shared_stop_pct}% shared
                  </div>
                </button>
              );
            })}
          </div>
        </Panel>

        {/* Map & Details */}
        <div className="lg:col-span-8 space-y-6">
          <Panel>
            <PanelHeader
              title={
                selectedRoute
                  ? `${selectedRoute.route_short_name} — ${selectedRoute.route_long_name}`
                  : 'Network Corridor Map'
              }
              subtitle={
                selectedRoute
                  ? `${selectedRoute.agency_name} · ${routeStops.length} mapped stops (amber markers indicate shared stops)`
                  : 'Select a route to inspect stops and alignment.'
              }
              action={
                selectedRoute && (
                  <Link to={`/intelligence?route=${encodeURIComponent(selectedRoute.id)}`}>
                    <Button size="sm">Inspect Route Intelligence</Button>
                  </Link>
                )
              }
            />
            {gtfsQualityWarnings.length > 0 && (
              <div className="mb-3 px-3 py-2 rounded-lg bg-amber-500/10 border border-amber-400/25 text-xs text-amber-200">
                Missing / Incomplete GTFS Data: {gtfsQualityWarnings.join(' ')}
              </div>
            )}
            <TransitMap
              routes={mapRoutes}
              stops={routeStops}
              vehicles={liveVehiclesRes?.vehicles || liveVehiclesRes?.data || []}
              selectedRouteId={activeRouteId}
              onSelectRoute={(rid) => setSelectedRouteId(rid)}
              height={400}
            />
            {routeLiveMetric && (
              <div className="mt-4 grid grid-cols-2 md:grid-cols-4 gap-3">
                <div className="rounded-lg bg-slate-900/70 border border-slate-700 p-3"><div className="text-[11px] text-slate-400">Avg vehicle speed</div><div className="text-lg font-mono text-slate-100">{routeLiveMetric.avgSpeedKmh == null ? 'N/A' : `${routeLiveMetric.avgSpeedKmh.toFixed(1)} km/h`}</div><div className="text-[10px] text-slate-500">{routeLiveMetric.speedSamples} feed samples</div></div>
                <div className="rounded-lg bg-slate-900/70 border border-slate-700 p-3"><div className="text-[11px] text-slate-400">Observed segment speed</div><div className="text-lg font-mono text-slate-100">{routeLiveMetric.segmentSpeedKmh == null ? 'N/A' : `${routeLiveMetric.segmentSpeedKmh.toFixed(1)} km/h`}</div><div className="text-[10px] text-slate-500">{routeLiveMetric.segmentSpeedSamples} GPS interval samples</div></div>
                <div className="rounded-lg bg-slate-900/70 border border-slate-700 p-3"><div className="text-[11px] text-slate-400">Estimated headway</div><div className="text-lg font-mono text-slate-100">{routeLiveMetric.estimatedHeadwaySeconds == null ? 'N/A' : `${Math.round(routeLiveMetric.estimatedHeadwaySeconds)} sec`}</div><div className="text-[10px] text-slate-500">{routeLiveMetric.headwaySamples} vehicle-pair samples</div></div>
                <div className="rounded-lg bg-slate-900/70 border border-slate-700 p-3"><div className="text-[11px] text-slate-400">Telemetry timestamp</div><div className="text-xs font-mono text-slate-100 mt-1">{routeLiveMetric.timestamp ? new Date(routeLiveMetric.timestamp).toLocaleString() : 'N/A'}</div><div className="text-[10px] text-slate-500">Headway is a position/speed proxy</div></div>
              </div>
            )}
          </Panel>

          {selectedRoute && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <Panel>
                <PanelHeader
                  title="Schedule & Corridor Profile"
                  subtitle={`Span: ${selectedRoute.service_span_hours} hrs · Weekend trips: ${selectedRoute.scheduled_trips_weekend ?? 0}`}
                />
                <div className="grid grid-cols-2 gap-y-3 gap-x-4 text-sm">
                  <div>
                    <div className="text-xs text-slate-400">Weekday Trips</div>
                    <div className="font-mono font-semibold text-slate-100 tabular-nums">
                      {selectedRoute.scheduled_trips_weekday}
                    </div>
                  </div>
                  <div>
                    <div className="text-xs text-slate-400">Service Hours</div>
                    <div className="font-mono font-semibold text-slate-100 tabular-nums">
                      {selectedRoute.scheduled_service_hours_weekday} hrs
                    </div>
                  </div>
                  <div>
                    <div className="text-xs text-slate-400">Avg Trip Runtime</div>
                    <div className="font-mono font-semibold text-slate-100 tabular-nums">
                      {selectedRoute.avg_trip_duration_min} min
                    </div>
                  </div>
                  <div>
                    <div className="text-xs text-slate-400">Service Frequency</div>
                    <div className="font-mono font-semibold text-teal-400 tabular-nums">
                      {selectedRoute.service_frequency_per_hour} trips/hr
                    </div>
                  </div>
                </div>

                {overlaps.length > 0 && (
                  <div className="mt-4 pt-3 border-t border-slate-400/15 space-y-1.5 text-xs">
                    <div className="text-slate-300 font-medium mb-1">Top Shared-Stop Corridors</div>
                    {overlaps.slice(0, 4).map((o: any, idx: number) => {
                      const peerId = o.route_a === selectedRoute.id ? o.route_b : o.route_a;
                      const peerShort = peerId.split('::')[1] || peerId;
                      return (
                        <div key={idx} className="flex items-center justify-between">
                          <button
                            type="button"
                            onClick={() => setSelectedRouteId(peerId)}
                            className="font-mono font-semibold text-sky-400 hover:underline cursor-pointer"
                          >
                            {peerShort}
                          </button>
                          <span className="font-mono text-slate-400 tabular-nums">
                            {o.shared_stop_count} stops ({(o.jaccard_similarity * 100).toFixed(1)}%)
                          </span>
                        </div>
                      );
                    })}
                  </div>
                )}
              </Panel>

              <Panel className="flex flex-col max-h-[340px]">
                <PanelHeader
                  title={`Representative Stop Sequence (${stopSequence.length})`}
                  subtitle="Ordered along longest GTFS trip stop_times sequence."
                />
                {stopSequence.length === 0 ? (
                  <p className="text-xs text-amber-300">
                    No stop_times sequence recorded for this route in active GTFS.
                  </p>
                ) : (
                  <div className="overflow-y-auto pr-1 divide-y divide-slate-400/10 text-xs">
                    {stopSequence.map((st: any) => (
                      <div key={`${st.sequence}-${st.stop_id}`} className="py-2 flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="font-mono text-teal-400 w-6 shrink-0 tabular-nums">
                            #{st.sequence}
                          </span>
                          <span className="text-slate-200 truncate">{st.stop_name}</span>
                        </div>
                        <span className="font-mono text-[11px] text-slate-500 shrink-0">
                          {st.route_count > 1 ? `${st.route_count} routes` : st.stop_id}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </Panel>
            </div>
          )}

          {coverageRes && (
            <Panel>
              <PanelHeader
                title="Network Completeness & Missing GTFS Geometry Disclosure"
                subtitle={`${coverageRes.routesWithoutTripsCount} routes in routes.txt have 0 active trips in trips.txt; ${coverageRes.routesMissingGeometryCount} lack polyline coordinates.`}
              />
              {coverageRes.routesWithoutTripsSample?.length > 0 && (
                <div className="text-xs text-slate-400">
                  Sample unscheduled GTFS routes:{' '}
                  <span className="font-mono text-amber-300">
                    {coverageRes.routesWithoutTripsSample.slice(0, 12).map((r: any) => r.route_short_name).join(', ')}
                  </span>
                  {coverageRes.routesWithoutTripsCount > 12 ? ` (+${coverageRes.routesWithoutTripsCount - 12} more)` : ''}
                </div>
              )}
            </Panel>
          )}
        </div>
      </div>
    </div>
  );
}
