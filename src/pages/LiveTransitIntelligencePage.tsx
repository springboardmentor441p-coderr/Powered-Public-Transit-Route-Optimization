import React, { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ExternalLink,
  MapPin,
  Radio,
  RefreshCw,
  Search,
} from 'lucide-react';
import { api } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { useRealtimeStream } from '../hooks/useRealtimeStream';
import { ProvenanceBanner } from '../components/ProvenanceBanner';
import { PlotlyChart } from '../components/charts/PlotlyChart';
import { TransitMap } from '../components/map/TransitMap';
import {
  Button,
  EmptyState,
  ErrorState,
  Input,
  KpiMetric,
  LoadingState,
  Panel,
  PanelHeader,
  Select,
} from '../components/ui/Primitives';

type ActiveTab = 'map' | 'delays' | 'alerts' | 'health';

function formatDelaySeconds(sec: number | null | undefined): string {
  if (sec === null || sec === undefined || !Number.isFinite(sec)) return 'N/A';
  const sign = sec > 0 ? '+' : sec < 0 ? '-' : '';
  const abs = Math.abs(Math.round(sec));
  const min = Math.floor(abs / 60);
  const remSec = abs % 60;
  if (min === 0) return `${sign}${remSec}s`;
  return `${sign}${min}m ${String(remSec).padStart(2, '0')}s`;
}

function statusColorClass(status: string): string {
  switch (status) {
    case 'Connected':
    case 'Fresh':
      return 'text-emerald-400';
    case 'Updating':
      return 'text-sky-400';
    case 'Delayed':
      return 'text-amber-400';
    case 'Stale':
    case 'Unavailable':
      return 'text-rose-400';
    default:
      return 'text-slate-400';
  }
}

function severityLabel(sev: string): { label: string; cls: string } {
  switch (sev) {
    case 'early':
      return { label: 'Early', cls: 'text-sky-400' };
    case 'on_time':
      return { label: 'On Time', cls: 'text-emerald-400' };
    case 'minor_delay':
      return { label: 'Minor Delay (>5m)', cls: 'text-amber-300' };
    case 'moderate_delay':
      return { label: 'Moderate (>10m)', cls: 'text-amber-400' };
    case 'severe_delay':
      return { label: 'Severe (>15m)', cls: 'text-rose-400' };
    default:
      return { label: 'Unavailable', cls: 'text-slate-400' };
  }
}

export function LiveTransitIntelligencePage() {
  const { user, setAuthModalOpen } = useAuth();
  const queryClient = useQueryClient();
  const { connectionState, lastEventAt } = useRealtimeStream(true);

  const [activeTab, setActiveTab] = useState<ActiveTab>('map');
  const [scope, setScope] = useState<'manhattan' | 'all'>('manhattan');
  const [selectedRouteId, setSelectedRouteId] = useState<string>('');
  const [selectedVehicleId, setSelectedVehicleId] = useState<string | null>(null);
  const [searchText, setSearchText] = useState('');
  const [freshnessFilter, setFreshnessFilter] = useState<string>('all');
  const [showRoutesLayer, setShowRoutesLayer] = useState(true);
  const [showStopsLayer, setShowStopsLayer] = useState(false);
  const [refreshMessage, setRefreshMessage] = useState<string | null>(null);

  const { data: statusData, isLoading: statusLoading, error: statusError, refetch: refetchStatus } = useQuery({
    queryKey: ['realtime-status'],
    queryFn: async () => (await api.get('/realtime/status')).data,
  });

  const { data: routesCatalog } = useQuery({
    queryKey: ['routes-live-catalog'],
    queryFn: async () => (await api.get('/routes?onlyActive=true&limit=500')).data,
    staleTime: 120_000,
  });

  const { data: vehiclesData } = useQuery({
    queryKey: ['realtime-vehicles', scope, selectedRouteId, freshnessFilter, searchText],
    queryFn: async () => {
      const params = new URLSearchParams({ scope, limit: '300' });
      if (selectedRouteId) params.set('routeId', selectedRouteId);
      if (freshnessFilter !== 'all') params.set('freshness', freshnessFilter);
      if (searchText.trim()) params.set('search', searchText.trim());
      return (await api.get(`/realtime/vehicles?${params.toString()}`)).data;
    },
  });

  const { data: delaysData } = useQuery({
    queryKey: ['realtime-delays', scope, selectedRouteId],
    queryFn: async () => {
      const params = new URLSearchParams({ scope });
      if (selectedRouteId) params.set('routeId', selectedRouteId);
      return (await api.get(`/realtime/delays?${params.toString()}`)).data;
    },
  });

  const { data: alertsData } = useQuery({
    queryKey: ['realtime-alerts', scope, selectedRouteId],
    queryFn: async () => {
      const params = new URLSearchParams({ scope, activeOnly: 'true', limit: '100' });
      if (selectedRouteId) params.set('routeId', selectedRouteId);
      return (await api.get(`/realtime/alerts?${params.toString()}`)).data;
    },
  });

  const { data: healthData } = useQuery({
    queryKey: ['realtime-health'],
    queryFn: async () => (await api.get('/realtime/feeds/health')).data,
  });

  const { data: vehicleDetailData } = useQuery({
    queryKey: ['realtime-vehicle-detail', selectedVehicleId],
    queryFn: async () =>
      (await api.get(`/realtime/vehicles/${encodeURIComponent(selectedVehicleId!)}`)).data,
    enabled: Boolean(selectedVehicleId),
  });

  const { data: selectedRouteDetail } = useQuery({
    queryKey: ['route-detail-live', selectedRouteId],
    queryFn: async () =>
      (await api.get(`/routes/${encodeURIComponent(selectedRouteId)}`)).data,
    enabled: Boolean(selectedRouteId),
  });

  const refreshMutation = useMutation({
    mutationFn: async () => (await api.post('/realtime/refresh')).data,
    onSuccess: (res) => {
      setRefreshMessage(
        res?.anySuccess
          ? `Refreshed live feeds at ${new Date().toLocaleTimeString()}.`
          : 'Refresh attempted; check Feed Health for endpoint diagnostics.'
      );
      void queryClient.invalidateQueries({ queryKey: ['realtime-status'] });
      void queryClient.invalidateQueries({ queryKey: ['realtime-vehicles'] });
      void queryClient.invalidateQueries({ queryKey: ['realtime-delays'] });
      void queryClient.invalidateQueries({ queryKey: ['realtime-alerts'] });
      void queryClient.invalidateQueries({ queryKey: ['realtime-health'] });
    },
    onError: (err: any) => {
      setRefreshMessage(err?.response?.data?.error || 'Live refresh failed.');
    },
  });

  const mapsMutation = useMutation({
    mutationFn: async (payload: { routeId: string; latitude?: number; longitude?: number }) =>
      (await api.post('/realtime/corridor-context', payload)).data,
  });

  const mapRoutes = useMemo(() => {
    const all = routesCatalog?.routes || [];
    const withGeom = all.filter((r: any) => r.has_geometry && Array.isArray(r.geometry) && r.geometry.length >= 2);
    if (selectedRouteId) {
      return withGeom.filter((r: any) => r.id === selectedRouteId);
    }
    return withGeom.slice(0, 45);
  }, [routesCatalog, selectedRouteId]);

  const alertRouteIds = useMemo(() => {
    const ids = new Set<string>();
    for (const al of alertsData?.alerts || []) {
      for (const r of al.informedRoutes || []) {
        if (r.scopedRouteId) ids.add(r.scopedRouteId);
      }
    }
    return Array.from(ids);
  }, [alertsData]);

  if (statusLoading) {
    return <LoadingState message="Connecting to Live Transit Intelligence feeds..." />;
  }
  if (statusError || !statusData) {
    return (
      <ErrorState
        message={(statusError as any)?.response?.data?.error || 'Unable to load Live Transit status.'}
        onRetry={() => void refetchStatus()}
      />
    );
  }

  const vehicles = vehiclesData?.vehicles || [];
  const alerts = alertsData?.alerts || [];
  const routeSummaries = delaysData?.routeSummaries || [];
  const topDelayedTrips = delaysData?.topDelayedTrips || [];
  const sevDist = delaysData?.severityDistribution || {};
  const counts = statusData.counts || {};
  const feeds = statusData.feeds || {};
  const selectedVehicle = vehicleDetailData?.vehicle || null;

  const streamLabel =
    connectionState === 'connected'
      ? 'SSE Stream Connected'
      : connectionState === 'reconnecting'
      ? 'Reconnecting Stream'
      : connectionState === 'polling_fallback'
      ? 'Polling Fallback (15s)'
      : 'Connecting Stream';

  const streamDotClass =
    connectionState === 'connected'
      ? 'bg-emerald-400'
      : connectionState === 'polling_fallback'
      ? 'bg-amber-400'
      : 'bg-sky-400';

  const inspectMapsCorridorId =
    selectedRouteId ||
    selectedVehicle?.scopedRouteId ||
    vehicles[0]?.scopedRouteId ||
    routesCatalog?.routes?.[0]?.id ||
    '';

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-2xl font-bold text-slate-100">Live Transit Intelligence</h1>
            <span className="inline-flex items-center gap-1.5 text-xs font-mono text-slate-300">
              <span className={`w-2 h-2 rounded-full ${streamDotClass}`} />
              {streamLabel}
            </span>
          </div>
          <p className="text-sm text-slate-400 mt-1">
            Real-time MTA NYC Bus GTFS-Realtime monitoring: live vehicle GPS, trip updates, schedule adherence delays, and service alerts.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <Select
            aria-label="Network scope"
            value={scope}
            onChange={(e) => setScope(e.target.value as 'manhattan' | 'all')}
            className="text-xs py-1.5"
          >
            <option value="manhattan">Manhattan GTFS Network</option>
            <option value="all">All MTA Feed Routes</option>
          </Select>

          <Select
            aria-label="Filter by route"
            value={selectedRouteId}
            onChange={(e) => {
              setSelectedRouteId(e.target.value);
              setSelectedVehicleId(null);
            }}
            className="text-xs py-1.5 max-w-[200px]"
          >
            <option value="">All Active Routes</option>
            {(routesCatalog?.routes || []).map((r: any) => (
              <option key={r.id} value={r.id}>
                {r.route_short_name} — {r.route_long_name}
              </option>
            ))}
          </Select>

          <Button
            size="sm"
            variant="secondary"
            disabled={refreshMutation.isPending}
            onClick={() => {
              if (!user) {
                setAuthModalOpen(true);
                return;
              }
              refreshMutation.mutate();
            }}
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshMutation.isPending ? 'animate-spin' : ''}`} />
            {user ? 'Refresh Feeds' : 'Sign In to Refresh'}
          </Button>
        </div>
      </div>

      {refreshMessage && (
        <div className="px-4 py-2 rounded-lg bg-[#111B2D] border border-slate-400/20 text-xs text-slate-300 flex items-center justify-between">
          <span>{refreshMessage}</span>
          <button
            type="button"
            onClick={() => setRefreshMessage(null)}
            className="text-slate-400 hover:text-slate-100 cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      <ProvenanceBanner
        categories={['LIVE_TRANSIT_FEED', 'SCHEDULED']}
        observationPeriod={
          statusData.updatedAt
            ? `Updated ${statusData.updatedAt.slice(11, 19)} UTC (every ${statusData.refreshIntervalSeconds}s)`
            : 'Awaiting initial feed pull'
        }
        note={`${statusData.provider?.name || 'MTA GTFS-RT'} · Event stream: ${
          lastEventAt ? lastEventAt.slice(11, 19) + ' UTC' : 'Initial'
        }`}
      />

      {/* Disabled or All-Feeds Unavailable Notice */}
      {!statusData.enabled && (
        <Panel className="border-amber-500/30">
          <div className="flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
            <div>
              <h2 className="text-sm font-semibold text-amber-300">Live GTFS-Realtime Integration Disabled</h2>
              <p className="text-xs text-slate-300 mt-1">
                GTFS-Realtime polling is currently disabled in server configuration (GTFS_RT_ENABLED=false). Historical analytics, static GTFS schedules, and ML forecasting remain fully operational.
              </p>
            </div>
          </div>
        </Panel>
      )}

      {/* KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        <KpiMetric
          label={scope === 'manhattan' ? 'Live Manhattan Vehicles' : 'Live Feed Vehicles'}
          value={(scope === 'manhattan' ? counts.manhattanVehicles : counts.totalVehicles ?? 0).toLocaleString()}
          meta={`VehiclePositions: ${feeds.vehiclePositions?.status || 'Unknown'}`}
          accent="teal"
        />
        <KpiMetric
          label="Tracked Live Trips"
          value={(scope === 'manhattan' ? counts.manhattanTripUpdates : counts.totalTripUpdates ?? 0).toLocaleString()}
          meta={`TripUpdates: ${feeds.tripUpdates?.status || 'Unknown'}`}
          accent="sky"
        />
        <KpiMetric
          label="Manhattan Avg Delay"
          value={
            counts.manhattanAvgDelaySeconds !== null && counts.manhattanAvgDelaySeconds !== undefined
              ? formatDelaySeconds(counts.manhattanAvgDelaySeconds)
              : 'N/A'
          }
          meta="Positive = behind GTFS schedule"
          accent="amber"
        />
        <KpiMetric
          label="On-Time Adherence"
          value={
            counts.manhattanOnTimePct !== null && counts.manhattanOnTimePct !== undefined
              ? `${counts.manhattanOnTimePct}%`
              : 'N/A'
          }
          meta="Within -1m to +5m of schedule"
          accent="teal"
        />
        <KpiMetric
          label="Active Service Alerts"
          value={(scope === 'manhattan' ? counts.manhattanActiveAlerts : counts.activeAlerts ?? 0).toLocaleString()}
          meta={`${counts.activeAlerts ?? 0} network-wide MTA bus alerts`}
          accent="amber"
        />
      </div>

      {/* Sub-view Segmented Navigation */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-400/15 pb-3">
        <div className="flex flex-wrap items-center gap-1 bg-[#111B2D] p-1 rounded-lg border border-slate-400/15">
          {(
            [
              { id: 'map', label: 'Live Map & Vehicles' },
              { id: 'delays', label: 'Trip Updates & Delays' },
              { id: 'alerts', label: `Service Alerts (${alerts.length})` },
              { id: 'health', label: 'Feed Health & Matching' },
            ] as { id: ActiveTab; label: string }[]
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors whitespace-nowrap cursor-pointer ${
                activeTab === tab.id
                  ? 'bg-[#1E2D47] text-teal-300'
                  : 'text-slate-400 hover:text-slate-100'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-3 text-xs text-slate-400">
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-emerald-400" /> Fresh
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-amber-400" /> Delayed
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-rose-400" /> Stale
          </span>
        </div>
      </div>

      {/* TAB 1: LIVE MAP & FLEET */}
      {activeTab === 'map' && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
            <Panel className="lg:col-span-8">
              <PanelHeader
                title="Live Vehicle Positions & Affected Corridors"
                subtitle="Amber lines indicate routes with active MTA service alerts. Click any vehicle marker to inspect trip telemetry."
                action={
                  <div className="flex items-center gap-3 text-xs">
                    <label className="inline-flex items-center gap-1.5 text-slate-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={showRoutesLayer}
                        onChange={(e) => setShowRoutesLayer(e.target.checked)}
                        className="accent-teal-400"
                      />
                      Route Paths
                    </label>
                    <label className="inline-flex items-center gap-1.5 text-slate-300 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={showStopsLayer}
                        onChange={(e) => setShowStopsLayer(e.target.checked)}
                        className="accent-teal-400"
                      />
                      Stops
                    </label>
                  </div>
                }
              />
              <TransitMap
                routes={mapRoutes}
                stops={showStopsLayer && selectedRouteId ? selectedRouteDetail?.stops || [] : []}
                vehicles={vehicles}
                alertRouteIds={alertRouteIds}
                selectedRouteId={selectedRouteId || null}
                selectedVehicleId={selectedVehicleId}
                onSelectRoute={(rid) => setSelectedRouteId(rid)}
                onSelectVehicle={(vid) => setSelectedVehicleId(vid)}
                showRoutes={showRoutesLayer}
                height={470}
              />
            </Panel>

            {/* Right Inspector Drawer + Maps Grounding */}
            <div className="lg:col-span-4 space-y-6">
              <Panel>
                <PanelHeader
                  title={selectedVehicle ? `Vehicle #${selectedVehicle.vehicleId}` : 'Vehicle & Corridor Inspector'}
                  subtitle={
                    selectedVehicle
                      ? `${selectedVehicle.routeShortName || selectedVehicle.routeId || 'Route'} · ${
                          selectedVehicle.tripHeadsign || 'Live GTFS-RT position'
                        }`
                      : 'Select any vehicle on the map or in the fleet table below.'
                  }
                />

                {selectedVehicle ? (
                  <div className="space-y-3 text-xs">
                    <div className="grid grid-cols-2 gap-3 pb-3 border-b border-slate-400/15">
                      <div>
                        <div className="text-slate-400">Freshness</div>
                        <div className={`font-mono font-semibold mt-0.5 ${statusColorClass(selectedVehicle.freshness)}`}>
                          {selectedVehicle.freshness}
                          {selectedVehicle.ageSeconds !== null ? ` (${selectedVehicle.ageSeconds}s)` : ''}
                        </div>
                      </div>
                      <div>
                        <div className="text-slate-400">Static GTFS Match</div>
                        <div className="font-mono text-slate-200 mt-0.5">
                          {selectedVehicle.matchMethod}
                        </div>
                      </div>
                      <div>
                        <div className="text-slate-400">Coordinates</div>
                        <div className="font-mono text-slate-200 mt-0.5 tabular-nums">
                          {selectedVehicle.latitude.toFixed(4)}, {selectedVehicle.longitude.toFixed(4)}
                        </div>
                      </div>
                      <div>
                        <div className="text-slate-400">Speed / Bearing</div>
                        <div className="font-mono text-slate-200 mt-0.5 tabular-nums">
                          {selectedVehicle.speedKmh !== null ? `${selectedVehicle.speedKmh} km/h` : 'N/A'}
                          {selectedVehicle.bearing !== null ? ` · ${Math.round(selectedVehicle.bearing)}°` : ''}
                        </div>
                      </div>
                      <div className="col-span-2">
                        <div className="text-slate-400">Current / Next Stop</div>
                        <div className="text-slate-200 mt-0.5">
                          {selectedVehicle.currentStatus ? `${selectedVehicle.currentStatus.replace(/_/g, ' ')} — ` : ''}
                          {selectedVehicle.stopName || selectedVehicle.stopId || 'Not reported'}
                        </div>
                      </div>
                    </div>

                    {vehicleDetailData?.tripUpdate && (
                      <div className="space-y-2 pb-3 border-b border-slate-400/15">
                        <div className="flex items-center justify-between">
                          <span className="font-medium text-slate-200">Trip Adherence Delay</span>
                          <span className="font-mono font-semibold text-amber-300 tabular-nums">
                            {formatDelaySeconds(vehicleDetailData.tripUpdate.delaySec)}
                          </span>
                        </div>
                        {vehicleDetailData.tripUpdate.nextStop && (
                          <div className="text-slate-400">
                            Next predicted stop:{' '}
                            <span className="text-slate-200">
                              {vehicleDetailData.tripUpdate.nextStop.stopName ||
                                vehicleDetailData.tripUpdate.nextStop.stopId}
                            </span>
                            {vehicleDetailData.tripUpdate.nextStop.predictedTime && (
                              <span className="font-mono text-teal-300 ml-1">
                                ({vehicleDetailData.tripUpdate.nextStop.predictedTime.slice(11, 19)} UTC)
                              </span>
                            )}
                          </div>
                        )}
                      </div>
                    )}

                    {vehicleDetailData?.alerts?.length > 0 && (
                      <div className="space-y-1.5">
                        <div className="font-medium text-amber-300">
                          Active Route Alerts ({vehicleDetailData.alerts.length})
                        </div>
                        {vehicleDetailData.alerts.slice(0, 2).map((al: any) => (
                          <div key={al.alertId} className="text-slate-300 leading-relaxed">
                            {al.headerText}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                ) : (
                  <p className="text-xs text-slate-400">
                    Click a vehicle marker or table row to inspect real-time GPS coordinates, GTFS trip match, stop-time delay, and active route alerts.
                  </p>
                )}

                {inspectMapsCorridorId && (
                  <div className="mt-4 pt-4 border-t border-slate-400/15 space-y-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-medium text-slate-200 flex items-center gap-1.5">
                        <MapPin className="w-3.5 h-3.5 text-sky-400" />
                        Google Maps Corridor Context
                      </span>
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={mapsMutation.isPending}
                        onClick={() =>
                          mapsMutation.mutate({
                            routeId: inspectMapsCorridorId,
                            latitude: selectedVehicle?.latitude,
                            longitude: selectedVehicle?.longitude,
                          })
                        }
                      >
                        {mapsMutation.isPending ? 'Querying...' : 'Fetch Corridor Hubs'}
                      </Button>
                    </div>

                    {mapsMutation.data && (
                      <div className="text-xs space-y-2">
                        {mapsMutation.data.supported ? (
                          <>
                            <div className="text-slate-300 whitespace-pre-line leading-relaxed max-h-44 overflow-y-auto pr-1">
                              {mapsMutation.data.summaryMarkdown}
                            </div>
                            {Array.isArray(mapsMutation.data.places) && mapsMutation.data.places.length > 0 && (
                              <div className="pt-2 border-t border-slate-400/10 space-y-1">
                                <div className="text-[11px] font-medium text-slate-400">
                                  Google Maps Grounding Sources:
                                </div>
                                {mapsMutation.data.places.slice(0, 5).map((p: any, idx: number) => (
                                  <a
                                    key={idx}
                                    href={p.uri}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="flex items-center justify-between gap-2 text-sky-400 hover:underline py-0.5"
                                  >
                                    <span className="truncate">{p.title}</span>
                                    <ExternalLink className="w-3 h-3 shrink-0" />
                                  </a>
                                ))}
                              </div>
                            )}
                          </>
                        ) : (
                          <div className="text-amber-300">{mapsMutation.data.reason}</div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </Panel>
            </div>
          </div>

          {/* Live Vehicle Fleet Table */}
          <Panel>
            <PanelHeader
              title={`Active Vehicle Fleet (${vehiclesData?.total ?? vehicles.length})`}
              subtitle="Live GTFS-Realtime VehiclePositions entities matched against static GTFS trips and stops."
              action={
                <div className="flex flex-wrap items-center gap-2">
                  <div className="relative w-52">
                    <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                    <Input
                      value={searchText}
                      onChange={(e) => setSearchText(e.target.value)}
                      placeholder="Vehicle ID, route, stop..."
                      className="pl-8 py-1 text-xs w-full"
                    />
                  </div>
                  <Select
                    aria-label="Filter freshness"
                    value={freshnessFilter}
                    onChange={(e) => setFreshnessFilter(e.target.value)}
                    className="text-xs py-1"
                  >
                    <option value="all">All Freshness</option>
                    <option value="Fresh">Fresh</option>
                    <option value="Delayed">Delayed</option>
                    <option value="Stale">Stale</option>
                  </Select>
                </div>
              }
            />

            {vehicles.length === 0 ? (
              <EmptyState
                title="No Live Vehicles Matching Filters"
                description="Either no active vehicles match the selected route/freshness filter, or the GTFS-Realtime VehiclePositions feed is currently unavailable."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-slate-400/15 text-slate-400 text-left">
                      <th className="py-2.5 pr-4 font-medium">Vehicle</th>
                      <th className="py-2.5 pr-4 font-medium">Route</th>
                      <th className="py-2.5 pr-4 font-medium">Trip / Headsign</th>
                      <th className="py-2.5 pr-4 font-medium">Stop Status</th>
                      <th className="py-2.5 pr-4 font-medium text-right">Speed</th>
                      <th className="py-2.5 pr-4 font-medium">Freshness</th>
                      <th className="py-2.5 font-medium text-right">Timestamp</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-400/10">
                    {vehicles.slice(0, 60).map((v: any) => (
                      <tr
                        key={v.vehicleId}
                        onClick={() => setSelectedVehicleId(v.vehicleId)}
                        className={`cursor-pointer transition-colors ${
                          selectedVehicleId === v.vehicleId
                            ? 'bg-teal-500/15'
                            : 'hover:bg-slate-800/40'
                        }`}
                      >
                        <td className="py-2.5 pr-4 font-mono font-semibold text-slate-100">
                          #{v.vehicleId}
                        </td>
                        <td className="py-2.5 pr-4 font-mono font-semibold text-teal-400">
                          {v.routeShortName || v.routeId || '—'}
                        </td>
                        <td className="py-2.5 pr-4 text-slate-300 max-w-[240px] truncate">
                          {v.tripHeadsign || v.tripId || 'Unmatched trip'}
                        </td>
                        <td className="py-2.5 pr-4 text-slate-300 max-w-[220px] truncate">
                          {v.currentStatus ? `${v.currentStatus.replace(/_/g, ' ')} · ` : ''}
                          {v.stopName || v.stopId || '—'}
                        </td>
                        <td className="py-2.5 pr-4 text-right font-mono text-slate-300 tabular-nums">
                          {v.speedKmh !== null && v.speedKmh !== undefined ? `${v.speedKmh} km/h` : 'N/A'}
                        </td>
                        <td className={`py-2.5 pr-4 font-mono font-medium ${statusColorClass(v.freshness)}`}>
                          {v.freshness}
                        </td>
                        <td className="py-2.5 text-right font-mono text-slate-400 tabular-nums">
                          {v.timestamp ? v.timestamp.slice(11, 19) + ' UTC' : 'N/A'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </div>
      )}

      {/* TAB 2: TRIP UPDATES & DELAYS */}
      {activeTab === 'delays' && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <Panel className="lg:col-span-5">
              <PanelHeader
                title="Live Schedule Adherence Distribution"
                subtitle="GTFS-Realtime TripUpdates classified against static scheduled stop times."
              />
              <PlotlyChart
                height={300}
                data={[
                  {
                    x: ['Early', 'On Time', 'Minor (>5m)', 'Moderate (>10m)', 'Severe (>15m)', 'Unknown'],
                    y: [
                      sevDist.early || 0,
                      sevDist.on_time || 0,
                      sevDist.minor_delay || 0,
                      sevDist.moderate_delay || 0,
                      sevDist.severe_delay || 0,
                      sevDist.unknown || 0,
                    ],
                    type: 'bar' as const,
                    marker: {
                      color: ['#38BDF8', '#10B981', '#FBBF24', '#F59E0B', '#FB7185', '#64748B'],
                    },
                  },
                ]}
                layout={{
                  yaxis: { title: { text: 'Active Trips' } },
                }}
              />
            </Panel>

            <Panel className="lg:col-span-7">
              <PanelHeader
                title="Per-Route Live Delay & On-Time Summary"
                subtitle="Aggregated solely from live GTFS-RT TripUpdates and VehiclePositions (never blended with historical averages)."
              />
              {routeSummaries.length === 0 ? (
                <p className="text-xs text-slate-400 py-8 text-center">
                  No route-level live trip summaries available in the current snapshot.
                </p>
              ) : (
                <div className="overflow-x-auto max-h-[300px] overflow-y-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-slate-400/15 text-slate-400 text-left">
                        <th className="py-2 pr-3 font-medium">Route</th>
                        <th className="py-2 pr-3 font-medium text-right">Vehicles</th>
                        <th className="py-2 pr-3 font-medium text-right">Trips</th>
                        <th className="py-2 pr-3 font-medium text-right">Avg Delay</th>
                        <th className="py-2 pr-3 font-medium text-right">Max Delay</th>
                        <th className="py-2 pr-3 font-medium text-right">On-Time %</th>
                        <th className="py-2 font-medium text-right">Alerts</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-400/10">
                      {routeSummaries.slice(0, 40).map((rs: any) => (
                        <tr key={rs.routeId} className="hover:bg-slate-800/40">
                          <td className="py-2 pr-3 font-mono font-semibold text-teal-400">
                            {rs.routeShortName}
                          </td>
                          <td className="py-2 pr-3 text-right font-mono tabular-nums text-slate-200">
                            {rs.activeVehiclesCount}
                          </td>
                          <td className="py-2 pr-3 text-right font-mono tabular-nums text-slate-300">
                            {rs.trackedTripUpdatesCount}
                          </td>
                          <td className="py-2 pr-3 text-right font-mono tabular-nums text-amber-300">
                            {formatDelaySeconds(rs.avgDelaySeconds)}
                          </td>
                          <td className="py-2 pr-3 text-right font-mono tabular-nums text-rose-300">
                            {formatDelaySeconds(rs.maxDelaySeconds)}
                          </td>
                          <td className="py-2 pr-3 text-right font-mono tabular-nums text-emerald-400">
                            {rs.onTimePct !== null ? `${rs.onTimePct}%` : 'N/A'}
                          </td>
                          <td className="py-2 text-right font-mono tabular-nums text-amber-400">
                            {rs.activeAlertsCount}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Panel>
          </div>

          <Panel>
            <PanelHeader
              title="Scheduled vs Predicted Next-Stop Arrivals (Top Delayed Trips)"
              subtitle="Direct comparison between static GTFS stop_times and GTFS-Realtime predicted arrival timestamps."
            />
            {topDelayedTrips.length === 0 ? (
              <EmptyState
                title="No Stop-Time Delay Updates Available"
                description="Live TripUpdates did not contain stop-time predictions for the active filter."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-slate-400/15 text-slate-400 text-left">
                      <th className="py-2.5 pr-4 font-medium">Route</th>
                      <th className="py-2.5 pr-4 font-medium">Trip Headsign / ID</th>
                      <th className="py-2.5 pr-4 font-medium">Next Stop</th>
                      <th className="py-2.5 pr-4 font-medium text-right">Static Scheduled</th>
                      <th className="py-2.5 pr-4 font-medium text-right">Live Predicted</th>
                      <th className="py-2.5 pr-4 font-medium text-right">Delay</th>
                      <th className="py-2.5 font-medium">Classification</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-400/10">
                    {topDelayedTrips.map((t: any, i: number) => {
                      const sev = severityLabel(t.delaySeverity);
                      const schedStr = t.nextStop?.scheduledTime
                        ? t.nextStop.scheduledTime.includes('T')
                          ? t.nextStop.scheduledTime.slice(11, 19) + ' UTC'
                          : t.nextStop.scheduledTime
                        : 'Unavailable';
                      const predStr = t.nextStop?.predictedTime
                        ? t.nextStop.predictedTime.slice(11, 19) + ' UTC'
                        : 'Unavailable';
                      return (
                        <tr key={`${t.tripId || i}-${i}`} className="hover:bg-slate-800/40">
                          <td className="py-2.5 pr-4 font-mono font-semibold text-teal-400">
                            {t.routeShortName || t.routeId || '—'}
                          </td>
                          <td className="py-2.5 pr-4 text-slate-200 max-w-[220px] truncate">
                            {t.tripHeadsign || t.tripId || '—'}
                          </td>
                          <td className="py-2.5 pr-4 text-slate-300 max-w-[200px] truncate">
                            {t.nextStop?.stopName || t.nextStop?.stopId || '—'}
                          </td>
                          <td className="py-2.5 pr-4 text-right font-mono text-sky-300 tabular-nums">
                            {schedStr}
                          </td>
                          <td className="py-2.5 pr-4 text-right font-mono text-emerald-300 tabular-nums">
                            {predStr}
                          </td>
                          <td className="py-2.5 pr-4 text-right font-mono font-semibold text-amber-300 tabular-nums">
                            {formatDelaySeconds(t.delaySec)}
                          </td>
                          <td className={`py-2.5 font-mono font-medium ${sev.cls}`}>
                            {sev.label}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </div>
      )}

      {/* TAB 3: SERVICE ALERTS */}
      {activeTab === 'alerts' && (
        <Panel>
          <PanelHeader
            title={`Active MTA Service Alerts (${alerts.length})`}
            subtitle="Official GTFS-Realtime ServiceAlerts feed parsed with cause, effect, active period, and impacted corridors."
          />
          {alerts.length === 0 ? (
            <EmptyState
              title="No Active Service Alerts"
              description="No active service alerts match your current network scope or route filter."
            />
          ) : (
            <div className="divide-y divide-slate-400/15">
              {alerts.map((al: any) => (
                <div key={al.alertId} className="py-4 first:pt-0 last:pb-0 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-3 text-xs font-mono">
                      <span className="text-amber-300 font-semibold">{al.effect}</span>
                      <span className="text-slate-500">·</span>
                      <span className="text-slate-400">{al.cause}</span>
                      {al.severityLevel && (
                        <>
                          <span className="text-slate-500">·</span>
                          <span className="text-rose-300">{al.severityLevel}</span>
                        </>
                      )}
                    </div>
                    <span className="font-mono text-[11px] text-slate-400">
                      Routes:{' '}
                      <span className="text-teal-300">
                        {(al.informedRoutes || [])
                          .slice(0, 8)
                          .map((r: any) => r.routeShortName || r.routeId)
                          .join(', ') || 'Systemwide'}
                      </span>
                    </span>
                  </div>
                  <h3 className="text-sm font-semibold text-slate-100">{al.headerText}</h3>
                  {al.descriptionText && (
                    <p className="text-xs text-slate-300 leading-relaxed">{al.descriptionText}</p>
                  )}
                  {al.activePeriods?.length > 0 && (
                    <div className="text-[11px] font-mono text-slate-500">
                      Window:{' '}
                      {al.activePeriods[0].start ? al.activePeriods[0].start.slice(0, 16).replace('T', ' ') : 'Now'}
                      {' -> '}
                      {al.activePeriods[0].end ? al.activePeriods[0].end.slice(0, 16).replace('T', ' ') : 'Until further notice'}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </Panel>
      )}

      {/* TAB 4: FEED HEALTH & DIAGNOSTICS */}
      {activeTab === 'health' && (
        <div className="space-y-6">
          <Panel>
            <PanelHeader
              title="GTFS-Realtime Feed Health & Freshness Status"
              subtitle="Per-feed endpoint status, latency, entity validation counts, and sanitized endpoint diagnostics."
            />
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-slate-400/15 text-slate-400 text-left">
                    <th className="py-2.5 pr-4 font-medium">Feed</th>
                    <th className="py-2.5 pr-4 font-medium">Status</th>
                    <th className="py-2.5 pr-4 font-medium">Freshness</th>
                    <th className="py-2.5 pr-4 font-medium text-right">Valid / Rejected</th>
                    <th className="py-2.5 pr-4 font-medium text-right">Latency</th>
                    <th className="py-2.5 pr-4 font-medium text-right">Age</th>
                    <th className="py-2.5 font-medium">Endpoint (Sanitized)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-400/10">
                  {(healthData?.feeds || Object.values(feeds)).map((f: any) => (
                    <tr key={f.feedType} className="hover:bg-slate-800/40">
                      <td className="py-3 pr-4 font-mono font-semibold text-slate-100">
                        {f.feedType}
                      </td>
                      <td className={`py-3 pr-4 font-mono font-semibold ${statusColorClass(f.status)}`}>
                        {f.status}
                      </td>
                      <td className={`py-3 pr-4 font-mono ${statusColorClass(f.freshness)}`}>
                        {f.freshness}
                      </td>
                      <td className="py-3 pr-4 text-right font-mono tabular-nums text-slate-200">
                        {f.validEntityCount} / {f.rejectedEntityCount}
                      </td>
                      <td className="py-3 pr-4 text-right font-mono tabular-nums text-slate-300">
                        {f.latencyMs !== null ? `${f.latencyMs}ms` : 'N/A'}
                      </td>
                      <td className="py-3 pr-4 text-right font-mono tabular-nums text-slate-300">
                        {f.ageSeconds !== null ? `${f.ageSeconds}s` : 'N/A'}
                      </td>
                      <td className="py-3 font-mono text-slate-400 max-w-xs truncate">
                        {f.endpointUrlRedacted || 'Unconfigured'}
                        {f.lastErrorMessage && (
                          <div className="text-rose-400 mt-0.5 truncate">{f.lastErrorMessage}</div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>

          <Panel>
            <PanelHeader
              title="Static GTFS Matching Diagnostics"
              subtitle="Transparency log showing how live MTA feed trip_ids and route_ids resolve against Manhattan static GTFS schedules."
            />
            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 text-xs">
              <div>
                <div className="font-semibold text-slate-200 mb-2">Vehicle Positions</div>
                <div className="space-y-1 font-mono text-slate-300 tabular-nums">
                  <div>Total Parsed: {statusData.diagnostics?.vehiclePositions?.total ?? 0}</div>
                  <div className="text-emerald-400">
                    Matched by trip_id: {statusData.diagnostics?.vehiclePositions?.matchedByTripId ?? 0}
                  </div>
                  <div className="text-sky-400">
                    Matched by route_id only: {statusData.diagnostics?.vehiclePositions?.matchedByRouteOnly ?? 0}
                  </div>
                  <div className="text-amber-300">
                    Manhattan Active Routes: {statusData.diagnostics?.vehiclePositions?.manhattanActiveCount ?? 0}
                  </div>
                  <div className="text-slate-400">
                    Unmatched: {statusData.diagnostics?.vehiclePositions?.unmatched ?? 0}
                  </div>
                </div>
              </div>

              <div>
                <div className="font-semibold text-slate-200 mb-2">Trip Updates</div>
                <div className="space-y-1 font-mono text-slate-300 tabular-nums">
                  <div>Total Parsed: {statusData.diagnostics?.tripUpdates?.total ?? 0}</div>
                  <div className="text-emerald-400">
                    Matched by trip_id: {statusData.diagnostics?.tripUpdates?.matchedByTripId ?? 0}
                  </div>
                  <div className="text-sky-400">
                    Matched by route_id only: {statusData.diagnostics?.tripUpdates?.matchedByRouteOnly ?? 0}
                  </div>
                  <div className="text-teal-300">
                    With Computed Delay: {statusData.diagnostics?.tripUpdates?.withDelayMetricCount ?? 0}
                  </div>
                  <div className="text-slate-400">
                    Unmatched: {statusData.diagnostics?.tripUpdates?.unmatched ?? 0}
                  </div>
                </div>
              </div>

              <div>
                <div className="font-semibold text-slate-200 mb-2">Service Alerts</div>
                <div className="space-y-1 font-mono text-slate-300 tabular-nums">
                  <div>Total Parsed: {statusData.diagnostics?.alerts?.total ?? 0}</div>
                  <div className="text-amber-300">
                    Active Now: {statusData.diagnostics?.alerts?.activeNow ?? 0}
                  </div>
                  <div className="text-emerald-400">
                    Matched Static Routes: {statusData.diagnostics?.alerts?.matchedStaticRouteCount ?? 0}
                  </div>
                  <div className="text-sky-400">
                    Manhattan Active Routes: {statusData.diagnostics?.alerts?.manhattanActiveCount ?? 0}
                  </div>
                </div>
              </div>
            </div>
          </Panel>
        </div>
      )}
    </div>
  );
}
