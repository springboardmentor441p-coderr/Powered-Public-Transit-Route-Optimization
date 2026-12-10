import React, { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useSearchParams } from 'react-router-dom';
import { api } from '../lib/api';
import { ProvenanceBanner } from '../components/ProvenanceBanner';
import { PlotlyChart } from '../components/charts/PlotlyChart';
import {
  Button,
  ErrorState,
  KpiMetric,
  LoadingState,
  Panel,
  PanelHeader,
  Select,
} from '../components/ui/Primitives';

export function RouteIntelligencePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialRoute = searchParams.get('route') || '';
  const [selectedId, setSelectedId] = useState(initialRoute);

  const { data: routesRes, isLoading } = useQuery({
    queryKey: ['intelligence-routes'],
    queryFn: async () => (await api.get('/routes?limit=500')).data,
  });

  useEffect(() => {
    if (!selectedId && routesRes?.routes?.length > 0) {
      const firstObserved = routesRes.routes.find((r: any) => r.eligible) || routesRes.routes[0];
      setSelectedId(firstObserved.id);
    }
  }, [routesRes, selectedId]);

  useEffect(() => {
    const param = searchParams.get('route');
    if (param && param !== selectedId) {
      setSelectedId(param);
    }
  }, [searchParams]);

  const { data: detailRes, isLoading: detailLoading, error } = useQuery({
    queryKey: ['route-intel-detail', selectedId],
    queryFn: async () => (await api.get(`/routes/${encodeURIComponent(selectedId)}`)).data,
    enabled: Boolean(selectedId),
  });

  const { data: liveRouteRes } = useQuery({
    queryKey: ['route-live-intelligence', selectedId],
    queryFn: async () => (await api.get(`/realtime/routes/${encodeURIComponent(selectedId)}/unified`)).data,
    enabled: Boolean(selectedId),
    refetchInterval: 15000,
    retry: false,
  });

  const { data: historyRes } = useQuery({
    queryKey: ['route-intel-history', selectedId],
    queryFn: async () => (await api.get(`/routes/${encodeURIComponent(selectedId)}/history`)).data,
    enabled: Boolean(selectedId),
  });

  if (isLoading || detailLoading) {
    return <LoadingState message="Loading route intelligence profile..." />;
  }
  if (error || !detailRes) {
    return <ErrorState message="Select a valid route to inspect route intelligence." />;
  }

  const { route, profile, gtfsQualityWarnings = [] } = detailRes;
  const observations = historyRes?.observations || [];
  const hourlySched = route.hourly_departures || {};
  const peakHours = profile?.peak_hours || [];
  const qualityWarnings = [...gtfsQualityWarnings, ...(profile?.data_quality_warnings || [])];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-100">Route Intelligence</h1>
          <p className="text-sm text-slate-400 mt-1">
            Traceable route-level demand intensity, peak-demand windows, schedule supply, peer assignment, and quality warnings.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <Select
            value={selectedId}
            onChange={(e) => {
              setSelectedId(e.target.value);
              setSearchParams({ route: e.target.value });
            }}
            className="min-w-[240px]"
          >
            {(routesRes?.routes || []).map((r: any) => (
              <option key={r.id} value={r.id}>
                {r.route_short_name} — {r.route_long_name.slice(0, 34)}
                {r.eligible ? '' : ' (No ridership)'}
              </option>
            ))}
          </Select>
          <Link to={`/forecasting?route=${encodeURIComponent(selectedId)}`}>
            <Button size="sm" variant="secondary">Forecast Route</Button>
          </Link>
        </div>
      </div>

      <ProvenanceBanner
        categories={['OBSERVED', 'SCHEDULED']}
        observationPeriod={profile?.observation_period}
        note={`Live delay: ${liveRouteRes?.realtime?.avgDelaySeconds ?? liveRouteRes?.summary?.avgDelaySeconds ?? 'N/A'} sec · Cluster: ${profile?.peer_group || 'Unassigned'} · Composite Priority: ${
          profile?.composite_priority !== null && profile?.composite_priority !== undefined
            ? `${profile.composite_priority}/100`
            : 'Unranked'
        }`}
      />

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiMetric
          label="Mean Hourly Boardings"
          value={profile?.mean_hourly_ridership !== null ? profile.mean_hourly_ridership : 'Unavailable'}
          meta={
            profile?.observed_hours
              ? `${profile.observed_hours} valid hrs (${profile.coverage_pct}% coverage)`
              : 'No matched ridership rows'
          }
          accent="teal"
        />
        <KpiMetric
          label="Demand / Scheduled Trip"
          value={profile?.demand_per_trip !== null ? profile.demand_per_trip : 'Unranked'}
          meta="Matched-period ratio of sums"
          accent="sky"
        />
        <KpiMetric
          label="Peak Window Share"
          value={
            profile?.peak_window_share_pct !== null && profile?.peak_window_share_pct !== undefined
              ? `${profile.peak_window_share_pct}%`
              : 'N/A'
          }
          meta={
            peakHours.length > 0
              ? `Top hours: ${peakHours.map((p: any) => p.label).join(', ')}`
              : 'No observed peak hours'
          }
        />
        <KpiMetric
          label="Composite Priority Score"
          value={
            profile?.composite_priority !== null && profile?.composite_priority !== undefined
              ? `${profile.composite_priority}/100`
              : 'Unranked'
          }
          meta={`CV ${profile?.demand_variability_cv ?? 'N/A'} · ${route.shared_stop_pct}% shared stops`}
          accent="amber"
        />
      </div>

      {qualityWarnings.length > 0 && (
        <Panel className="border-amber-400/25">
          <PanelHeader title="Route Data Quality & Completeness Notices" />
          <ul className="space-y-1 text-xs text-amber-200 list-disc pl-4">
            {qualityWarnings.map((w: string, i: number) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </Panel>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Panel className="lg:col-span-8">
          <PanelHeader
            title={`Observed Hourly Ridership — ${route.route_short_name}`}
            subtitle="Actual hourly passenger boardings (missing hours remain absent, genuine zeros preserved)."
          />
          {observations.length > 0 ? (
            <PlotlyChart
              height={340}
              data={[
                {
                  x: observations.map((o: any) => o.timestamp),
                  y: observations.map((o: any) => o.ridership),
                  type: 'scatter',
                  mode: 'lines',
                  name: 'Observed Ridership',
                  line: { color: '#14B8A6', width: 2 },
                },
                {
                  x: observations.map((o: any) => o.timestamp),
                  y: observations.map((o: any) => o.transfers),
                  type: 'scatter',
                  mode: 'lines',
                  name: 'Transfers (Separate)',
                  line: { color: '#38BDF8', width: 1.5, dash: 'dot' },
                },
              ]}
              layout={{
                yaxis: { title: { text: 'Passengers / Hour' } },
              }}
            />
          ) : (
            <div className="py-12 text-center text-sm text-slate-400">
              This GTFS route has no matched ridership observations in the active dataset.
            </div>
          )}
        </Panel>

        <Panel className="lg:col-span-4">
          <PanelHeader
            title="Scheduled Departures by Hour"
            subtitle="Weekday GTFS trip departures across the 24-hour service day."
          />
          <PlotlyChart
            height={340}
            data={[
              {
                x: Object.keys(hourlySched).map((h) => `${h.padStart(2, '0')}:00`),
                y: Object.values(hourlySched) as number[],
                type: 'bar',
                name: 'Scheduled Departures',
                marker: { color: '#38BDF8' },
              },
            ]}
            layout={{
              yaxis: { title: { text: 'Trips Departing' } },
            }}
          />
        </Panel>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Panel className="lg:col-span-7">
          <PanelHeader
            title="Traceable Metric Sources & Formulas"
            subtitle="Every route metric derives directly from GTFS static tables or matched MTA hourly observations."
          />
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-slate-400/15 text-slate-400 text-left">
                  <th className="py-2 pr-3 font-medium">Metric</th>
                  <th className="py-2 pr-3 font-medium text-right">Value</th>
                  <th className="py-2 pr-3 font-medium">Calculation Formula</th>
                  <th className="py-2 font-medium">Source Feed</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-400/10">
                <tr>
                  <td className="py-2 pr-3 text-slate-200">Total Observed Ridership</td>
                  <td className="py-2 pr-3 text-right font-mono tabular-nums text-teal-400">
                    {profile?.total_observed_ridership?.toLocaleString() ?? 'N/A'}
                  </td>
                  <td className="py-2 pr-3 font-mono text-slate-400">SUM(ridership across observed hours)</td>
                  <td className="py-2 text-slate-400">NY Open Data gxb3-akrn</td>
                </tr>
                <tr>
                  <td className="py-2 pr-3 text-slate-200">Demand per Trip</td>
                  <td className="py-2 pr-3 text-right font-mono tabular-nums text-sky-400">
                    {profile?.demand_per_trip ?? 'Unranked'}
                  </td>
                  <td className="py-2 pr-3 font-mono text-slate-400">SUM(ridership) / SUM(matched_trips)</td>
                  <td className="py-2 text-slate-400">CSV + GTFS trips.txt</td>
                </tr>
                <tr>
                  <td className="py-2 pr-3 text-slate-200">Demand per Service Hour</td>
                  <td className="py-2 pr-3 text-right font-mono tabular-nums">
                    {profile?.demand_per_service_hour ?? 'Unranked'}
                  </td>
                  <td className="py-2 pr-3 font-mono text-slate-400">SUM(ridership) / SUM(service_hrs)</td>
                  <td className="py-2 text-slate-400">CSV + GTFS stop_times.txt</td>
                </tr>
                <tr>
                  <td className="py-2 pr-3 text-slate-200">Corridor Length & Stops</td>
                  <td className="py-2 pr-3 text-right font-mono tabular-nums">
                    {route.route_length_km} km / {route.stop_count} stops
                  </td>
                  <td className="py-2 pr-3 font-mono text-slate-400">Haversine polyline sum</td>
                  <td className="py-2 text-slate-400">GTFS shapes.txt / stops.txt</td>
                </tr>
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel className="lg:col-span-5">
          <PanelHeader
            title="Peak-Demand Periods & Peer Assignment"
            subtitle="Observed local-hour ridership peaks and clustering assignment."
          />
          {peakHours.length > 0 ? (
            <div className="space-y-2 mb-4 text-xs">
              {peakHours.map((p: any, idx: number) => (
                <div key={p.hour} className="flex items-center justify-between py-1.5 border-b border-slate-400/10">
                  <span className="font-mono text-teal-400">#{idx + 1} Peak Hour ({p.label})</span>
                  <span className="font-mono text-slate-200 tabular-nums">{p.mean_ridership} avg boardings/hr</span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-xs text-slate-400 mb-4">No observed hourly demand peaks available.</p>
          )}
          <div className="space-y-1.5 text-xs text-slate-400 pt-2 border-t border-slate-400/15">
            <div>
              KMeans Cluster: <span className="text-sky-400 font-medium">{profile?.peer_group || 'Unassigned'}</span>
            </div>
            <div>
              DBSCAN Density Check:{' '}
              <span className="font-mono text-slate-200">
                {profile?.dbscan_label === -1
                  ? 'Density Outlier (-1)'
                  : profile?.dbscan_label !== null && profile?.dbscan_label !== undefined
                  ? `Cluster ${profile.dbscan_label}`
                  : 'N/A'}
              </span>
            </div>
            <div>
              Forecast Eligibility:{' '}
              <span className={profile?.forecast_supported ? 'text-teal-400' : 'text-amber-400'}>
                {profile?.forecast_supported ? 'Supported (>= 24h history)' : 'Unsupported'}
              </span>
            </div>
          </div>
        </Panel>
      </div>
    </div>
  );
}
