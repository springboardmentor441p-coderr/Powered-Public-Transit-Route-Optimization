import React, { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../lib/api';
import { useRealtimeStream } from '../hooks/useRealtimeStream';
import { ProvenanceBanner } from '../components/ProvenanceBanner';
import { PlotlyChart } from '../components/charts/PlotlyChart';
import { TransitMap } from '../components/map/TransitMap';
import {
  Button,
  ErrorState,
  KpiMetric,
  LoadingState,
  Panel,
  PanelHeader,
  Select,
} from '../components/ui/Primitives';

export function OverviewPage() {
  useRealtimeStream(true);
  const [unifiedRouteId, setUnifiedRouteId] = useState<string>('');

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['analytics-overview'],
    queryFn: async () => (await api.get('/analytics/overview')).data,
  });

  const { data: routesData } = useQuery({
    queryKey: ['overview-routes-selector'],
    queryFn: async () => (await api.get('/routes?onlyObserved=true&limit=100')).data,
    staleTime: 120_000,
  });

  const { data: realtimeStatus } = useQuery({
    queryKey: ['realtime-status'],
    queryFn: async () => (await api.get('/realtime/status')).data,
    retry: false,
  });

  const defaultUnifiedRoute = useMemo(() => {
    const list = routesData?.routes || [];
    return (
      unifiedRouteId ||
      list.find((r: any) => r.route_short_name === 'M15+' || r.route_short_name === 'M42')?.id ||
      list[0]?.id ||
      ''
    );
  }, [routesData, unifiedRouteId]);

  const { data: unifiedData } = useQuery({
    queryKey: ['realtime-unified', defaultUnifiedRoute],
    queryFn: async () =>
      (await api.get(`/realtime/routes/${encodeURIComponent(defaultUnifiedRoute)}/unified`)).data,
    enabled: Boolean(defaultUnifiedRoute),
    retry: false,
  });

  if (isLoading) return <LoadingState message="Loading network overview from processed GTFS & ridership..." />;
  if (error || !data) {
    return (
      <ErrorState
        message={(error as any)?.response?.data?.error || 'Could not load overview metrics.'}
        onRetry={() => void refetch()}
      />
    );
  }

  const {
    kpis,
    modelStatus,
    dailyTrend,
    hourlyPattern,
    topReviewRoutes,
    routeGeometries,
    dataQualityIndicators,
    latestProcessingRun,
  } = data;

  const layers = unifiedData?.layers;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-100">Network Overview</h1>
          <p className="text-sm text-slate-400 mt-1">
            Manhattan bus network structure, observed passenger demand, ML review status, and live GTFS-Realtime comparison.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link to="/live">
            <Button variant="secondary" size="sm">Live Transit Monitor</Button>
          </Link>
          <Link to="/priorities">
            <Button variant="secondary" size="sm">View All Priorities</Button>
          </Link>
          <Link to="/optimization">
            <Button size="sm">Launch Scenario Studio</Button>
          </Link>
        </div>
      </div>

      <ProvenanceBanner
        categories={['OBSERVED', 'SCHEDULED', 'PREDICTED', 'LIVE_TRANSIT_FEED']}
        datasetVersion={data.datasetVersion}
        modelVersion={modelStatus?.trained ? modelStatus.modelVersion : null}
        observationPeriod={
          kpis.earliestObservationPeriod && kpis.latestObservationPeriod
            ? `${kpis.earliestObservationPeriod.slice(0, 10)} to ${kpis.latestObservationPeriod.slice(0, 10)}`
            : 'GTFS schedule only'
        }
        note={
          realtimeStatus?.enabled
            ? `Live MTA feed: ${realtimeStatus.counts?.manhattanVehicles ?? 0} Manhattan vehicles (${
                realtimeStatus.feeds?.vehiclePositions?.status || 'Connecting'
              })`
            : 'Live feed disabled'
        }
      />

      {/* Primary KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-4">
        <KpiMetric
          label="GTFS Routes"
          value={kpis.totalRoutes.toLocaleString()}
          meta={`${kpis.routesWithTripsCount ?? 0} with trips · ${kpis.matchedRoutesCount ?? 0} w/ demand`}
          accent="teal"
        />
        <KpiMetric
          label="Valid Bus Stops"
          value={kpis.totalStops.toLocaleString()}
          meta="Used by scheduled trips"
          accent="sky"
        />
        <KpiMetric
          label="Weekday Trips"
          value={kpis.scheduledTripsWeekday.toLocaleString()}
          meta="GTFS representative timetable"
        />
        <KpiMetric
          label="Observed Records"
          value={(kpis.totalObservations ?? 0).toLocaleString()}
          meta={`${kpis.observedCoveragePct}% hourly coverage`}
          accent="teal"
        />
        <KpiMetric
          label="Avg Hourly Ridership"
          value={(kpis.avgHourlyRidership ?? 0).toLocaleString()}
          meta="Boardings / route-hour"
          accent="sky"
        />
        <KpiMetric
          label="Live Manhattan Fleet"
          value={
            realtimeStatus?.enabled
              ? (realtimeStatus.counts?.manhattanVehicles ?? 0).toLocaleString()
              : 'Off'
          }
          meta={
            realtimeStatus?.counts?.manhattanOnTimePct !== null &&
            realtimeStatus?.counts?.manhattanOnTimePct !== undefined
              ? `${realtimeStatus.counts.manhattanOnTimePct}% on-time · ${
                  realtimeStatus.counts.manhattanActiveAlerts ?? 0
                } alerts`
              : realtimeStatus?.feeds?.vehiclePositions?.status || 'Connecting GTFS-RT'
          }
          accent="amber"
        />
      </div>

      {/* Main Split: Network Map + Demand Trends */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-stretch">
        <Panel className="lg:col-span-7 flex flex-col">
          <PanelHeader
            title="Manhattan Transit Network Geometry"
            subtitle="Interactive GTFS route alignments. Click any corridor to inspect details."
            action={
              <Link to="/network" className="text-xs text-teal-400 hover:underline whitespace-nowrap">
                Open Network Explorer
              </Link>
            }
          />
          <div className="flex-1 min-h-[360px]">
            <TransitMap routes={routeGeometries || []} height={360} />
          </div>
        </Panel>

        <Panel className="lg:col-span-5 flex flex-col">
          <PanelHeader
            title="Hourly Network Demand Profile"
            subtitle="Mean observed hourly boardings per route (excludes transfers)."
          />
          {hourlyPattern.length > 0 ? (
            <PlotlyChart
              height={360}
              data={[
                {
                  x: hourlyPattern.map((h: any) => `${String(h.hour).padStart(2, '0')}:00`),
                  y: hourlyPattern.map((h: any) => h.mean_ridership),
                  type: 'bar',
                  name: 'Mean Boardings/Hr',
                  marker: { color: '#14B8A6' },
                },
              ]}
              layout={{
                xaxis: { title: { text: 'Hour of Day (Local)' } },
                yaxis: { title: { text: 'Mean Boardings' } },
              }}
            />
          ) : (
            <div className="text-sm text-slate-400 py-12 text-center">
              Import ridership observations to display hourly demand curves.
            </div>
          )}
        </Panel>
      </div>

      {/* Daily Trend + Model & Data Quality Cards */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Panel className="lg:col-span-7">
          <PanelHeader
            title="Daily Observed Ridership vs Transfers"
            subtitle="Aggregated daily passenger boardings separated from transfer events."
          />
          {dailyTrend.length > 0 ? (
            <PlotlyChart
              height={320}
              data={[
                {
                  x: dailyTrend.map((d: any) => d.date),
                  y: dailyTrend.map((d: any) => d.total_ridership),
                  type: 'scatter',
                  mode: 'lines+markers',
                  name: 'Observed Ridership',
                  line: { color: '#14B8A6', width: 2.5 },
                },
                {
                  x: dailyTrend.map((d: any) => d.date),
                  y: dailyTrend.map((d: any) => d.total_transfers),
                  type: 'scatter',
                  mode: 'lines+markers',
                  name: 'Transfers (Separate)',
                  line: { color: '#38BDF8', width: 2, dash: 'dot' },
                },
              ]}
              layout={{
                yaxis: { title: { text: 'Passenger Counts' } },
              }}
            />
          ) : (
            <div className="text-sm text-slate-400 py-10 text-center">
              No daily demand observations available.
            </div>
          )}
        </Panel>

        <div className="lg:col-span-5 space-y-6">
          <Panel>
            <PanelHeader
              title="Forecasting Model Summary"
              subtitle="Selected chronologically on out-of-sample Validation MAE."
              action={
                <Link to="/models" className="text-xs text-teal-400 hover:underline whitespace-nowrap">
                  Evaluation Report
                </Link>
              }
            />
            {modelStatus?.trained ? (
              <div className="grid grid-cols-2 gap-4 text-sm">
                <div>
                  <div className="text-xs text-slate-400">Selected Model</div>
                  <div className="font-semibold text-teal-400 mt-0.5">{modelStatus.selectedModel}</div>
                </div>
                <div>
                  <div className="text-xs text-slate-400">Model Version</div>
                  <div className="font-mono text-xs text-slate-200 mt-1">{modelStatus.modelVersion}</div>
                </div>
                <div>
                  <div className="text-xs text-slate-400">Holdout Test MAE</div>
                  <div className="font-mono text-lg font-bold text-slate-100 tabular-nums">
                    {modelStatus.testMae ?? 'N/A'}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-slate-400">Test RMSE / WAPE</div>
                  <div className="font-mono text-lg font-bold text-sky-400 tabular-nums">
                    {modelStatus.testRmse ?? 'N/A'} / {modelStatus.testWape ?? 'N/A'}%
                  </div>
                </div>
              </div>
            ) : (
              <p className="text-sm text-slate-400">
                No forecasting model trained yet. Train models in Model Performance.
              </p>
            )}
          </Panel>

          <Panel>
            <PanelHeader
              title="Data Quality & Latest Processing Run"
              action={
                <Link to="/data" className="text-xs text-teal-400 hover:underline whitespace-nowrap">
                  Audit Quality
                </Link>
              }
            />
            <div className="grid grid-cols-2 gap-3 text-xs mb-3">
              <div>
                <div className="text-slate-400">Quarantined / Duplicates</div>
                <div className="font-mono text-slate-100 mt-0.5 tabular-nums">
                  {dataQualityIndicators?.quarantinedRows ?? 0} / {dataQualityIndicators?.duplicateRowsRemoved ?? 0}
                </div>
              </div>
              <div>
                <div className="text-slate-400">Unmatched CSV Routes</div>
                <div className="font-mono text-amber-300 mt-0.5 tabular-nums">
                  {dataQualityIndicators?.unmatchedRoutesCount ?? 0} diagnosed
                </div>
              </div>
              <div>
                <div className="text-slate-400">Missing Route-Hour Gaps</div>
                <div className="font-mono text-slate-100 mt-0.5 tabular-nums">
                  {dataQualityIndicators?.missingRouteHourGaps ?? 0} (kept null)
                </div>
              </div>
              <div>
                <div className="text-slate-400">GTFS Routes w/ 0 Trips</div>
                <div className="font-mono text-slate-300 mt-0.5 tabular-nums">
                  {dataQualityIndicators?.routesWithoutTripsCount ?? 0} of {kpis.totalRoutes}
                </div>
              </div>
            </div>
            {latestProcessingRun && (
              <div className="pt-2.5 border-t border-slate-400/15 text-[11px] text-slate-400 space-y-0.5">
                <div>
                  Sources: <span className="text-slate-200">{latestProcessingRun.gtfsSourceName}</span>
                  {latestProcessingRun.ridershipSourceName ? ` + ${latestProcessingRun.ridershipSourceName}` : ''}
                </div>
                <div className="font-mono text-slate-500">
                  Processed: {latestProcessingRun.processedAt?.slice(0, 19).replace('T', ' ')} UTC
                </div>
              </div>
            )}
          </Panel>
        </div>
      </div>

      {/* Unified 4-Layer Route Intelligence Comparison */}
      <Panel>
        <PanelHeader
          kicker="UNIFIED FOUR-LAYER ARCHITECTURE"
          title="Historical · Scheduled · ML Forecast · Live Telemetry"
          subtitle="Side-by-side comparison per route. Historical ridership, static GTFS schedules, ML forecasts, and live GTFS-RT telemetry remain strictly separated and never blended."
          action={
            <div className="flex items-center gap-2">
              <Select
                aria-label="Select route for 4-layer comparison"
                value={defaultUnifiedRoute}
                onChange={(e) => setUnifiedRouteId(e.target.value)}
                className="text-xs py-1.5 max-w-[240px]"
              >
                {(routesData?.routes || []).map((r: any) => (
                  <option key={r.id} value={r.id}>
                    {r.route_short_name} — {r.route_long_name}
                  </option>
                ))}
              </Select>
              <Link to="/live" className="text-xs text-teal-400 hover:underline whitespace-nowrap">
                Open Live Console
              </Link>
            </div>
          }
        />

        {layers ? (
          <div className="space-y-6">
            {/* 4 Distinct Source Columns (flat grid with subtle vertical/horizontal dividers) */}
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-5 pb-5 border-b border-slate-400/15 text-xs">
              <div className="space-y-1.5">
                <div className="font-mono font-semibold text-teal-400">
                  1. HISTORICAL OBSERVATION
                </div>
                <div className="text-slate-400 truncate">
                  {layers.historicalObservation.sourceName}
                </div>
                <div className="font-mono text-lg font-bold text-slate-100 tabular-nums">
                  {layers.historicalObservation.meanHourlyRidership !== null
                    ? `${layers.historicalObservation.meanHourlyRidership} / hr`
                    : 'N/A'}
                </div>
                <div className="text-slate-400 font-mono tabular-nums">
                  Peak: {layers.historicalObservation.peakHourRidership ?? 'N/A'} ·{' '}
                  {layers.historicalObservation.observedHoursCount} hrs
                </div>
                <div className="text-[11px] font-mono text-slate-500">
                  Latest:{' '}
                  {layers.historicalObservation.latestTimestamp
                    ? layers.historicalObservation.latestTimestamp.slice(0, 16).replace('T', ' ')
                    : 'None'}
                </div>
              </div>

              <div className="space-y-1.5">
                <div className="font-mono font-semibold text-sky-400">
                  2. SCHEDULED INFORMATION
                </div>
                <div className="text-slate-400 truncate">
                  {layers.scheduledInformation.sourceName}
                </div>
                <div className="font-mono text-lg font-bold text-slate-100 tabular-nums">
                  {layers.scheduledInformation.scheduledTripsWeekday} weekday trips
                </div>
                <div className="text-slate-400 font-mono tabular-nums">
                  {layers.scheduledInformation.serviceFrequencyPerHour} trips/hr ·{' '}
                  {layers.scheduledInformation.stopCount} stops
                </div>
                <div className="text-[11px] font-mono text-slate-500">
                  Span: {layers.scheduledInformation.serviceSpanHours} hrs · Avg{' '}
                  {layers.scheduledInformation.avgTripDurationMin} min
                </div>
              </div>

              <div className="space-y-1.5">
                <div className="font-mono font-semibold text-violet-400">
                  3. ML PREDICTION
                </div>
                <div className="text-slate-400 truncate">
                  {layers.mlPrediction.selectedModel || 'Forecast Model'}
                </div>
                <div className="font-mono text-lg font-bold text-slate-100 tabular-nums">
                  {layers.mlPrediction.supported && layers.mlPrediction.forecasts?.length > 0
                    ? `${Math.round(layers.mlPrediction.forecasts[0].predicted_ridership)} next hr`
                    : 'Unavailable'}
                </div>
                <div className="text-slate-400 font-mono tabular-nums">
                  {layers.mlPrediction.supported
                    ? `24h horizon (${layers.mlPrediction.modelVersion})`
                    : layers.mlPrediction.reason}
                </div>
                <div className="text-[11px] font-mono text-slate-500">
                  Issued:{' '}
                  {layers.mlPrediction.issuedAt
                    ? layers.mlPrediction.issuedAt.slice(0, 16).replace('T', ' ')
                    : 'N/A'}
                </div>
              </div>

              <div className="space-y-1.5">
                <div className="font-mono font-semibold text-emerald-400">
                  4. LIVE TRANSIT FEED
                </div>
                <div className="text-slate-400 truncate">
                  {layers.liveTransitFeed.providerName}
                </div>
                <div className="font-mono text-lg font-bold text-slate-100 tabular-nums">
                  {layers.liveTransitFeed.enabled
                    ? `${layers.liveTransitFeed.summary?.activeVehiclesCount ?? 0} live vehicles`
                    : 'Disabled'}
                </div>
                <div className="text-slate-400 font-mono tabular-nums">
                  {layers.liveTransitFeed.summary?.avgDelaySeconds !== null &&
                  layers.liveTransitFeed.summary?.avgDelaySeconds !== undefined
                    ? `Avg delay ${Math.round(layers.liveTransitFeed.summary.avgDelaySeconds / 60)}m · ${
                        layers.liveTransitFeed.summary.onTimePct ?? 'N/A'
                      }% on-time`
                    : `Status: ${layers.liveTransitFeed.feedStatus?.vehiclePositions || 'Unavailable'}`}
                </div>
                <div className="text-[11px] font-mono text-slate-500">
                  Freshness: {layers.liveTransitFeed.freshness} · Alerts:{' '}
                  {layers.liveTransitFeed.alerts?.length ?? 0}
                </div>
              </div>
            </div>

            {/* Side-by-Side Comparison Charts & Scheduled vs Live Table */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
              <div className="lg:col-span-7">
                <div className="text-xs font-medium text-slate-300 mb-2">
                  Historical Observed Demand vs Forward ML Prediction ({unifiedData.route.routeShortName})
                </div>
                {layers.historicalObservation.recentSeries?.length > 0 ||
                layers.mlPrediction.forecasts?.length > 0 ? (
                  <PlotlyChart
                    height={260}
                    data={[
                      {
                        x: (layers.historicalObservation.recentSeries || []).map((o: any) => o.timestamp),
                        y: (layers.historicalObservation.recentSeries || []).map((o: any) => o.ridership),
                        type: 'scatter' as const,
                        mode: 'lines' as const,
                        name: 'Historical Observation',
                        line: { color: '#14B8A6', width: 2 },
                      },
                      ...(layers.mlPrediction.forecasts?.length > 0
                        ? [
                            {
                              x: layers.mlPrediction.forecasts.map((f: any) => f.timestamp),
                              y: layers.mlPrediction.forecasts.map((f: any) => f.predicted_ridership),
                              type: 'scatter' as const,
                              mode: 'lines' as const,
                              name: 'ML Prediction (24h)',
                              line: { color: '#A78BFA', width: 2, dash: 'dot' as const },
                            },
                          ]
                        : []),
                    ]}
                    layout={{
                      yaxis: { title: { text: 'Boardings / Hour' } },
                    }}
                  />
                ) : (
                  <p className="text-xs text-slate-400 py-10 text-center">
                    No historical or forecast demand curve available for this corridor.
                  </p>
                )}
              </div>

              <div className="lg:col-span-5">
                <div className="text-xs font-medium text-slate-300 mb-2">
                  Scheduled vs Live Next-Stop Arrivals ({unifiedData.route.routeShortName})
                </div>
                {layers.liveTransitFeed.tripUpdates?.length > 0 ? (
                  <div className="overflow-x-auto max-h-[260px] overflow-y-auto">
                    <table className="w-full text-xs">
                      <thead>
                        <tr className="border-b border-slate-400/15 text-slate-400 text-left">
                          <th className="py-2 pr-2 font-medium">Next Stop</th>
                          <th className="py-2 pr-2 font-medium text-right">Scheduled</th>
                          <th className="py-2 pr-2 font-medium text-right">Live Pred</th>
                          <th className="py-2 font-medium text-right">Delay</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-400/10">
                        {layers.liveTransitFeed.tripUpdates.slice(0, 8).map((tu: any, idx: number) => (
                          <tr key={`${tu.tripId || idx}-${idx}`}>
                            <td className="py-2 pr-2 text-slate-200 max-w-[140px] truncate">
                              {tu.nextStop?.stopName || tu.nextStop?.stopId || tu.tripHeadsign || '—'}
                            </td>
                            <td className="py-2 pr-2 text-right font-mono text-sky-300 tabular-nums">
                              {tu.nextStop?.scheduledTime
                                ? tu.nextStop.scheduledTime.includes('T')
                                  ? tu.nextStop.scheduledTime.slice(11, 16)
                                  : tu.nextStop.scheduledTime.slice(0, 5)
                                : 'N/A'}
                            </td>
                            <td className="py-2 pr-2 text-right font-mono text-emerald-300 tabular-nums">
                              {tu.nextStop?.predictedTime
                                ? tu.nextStop.predictedTime.slice(11, 16)
                                : 'N/A'}
                            </td>
                            <td className="py-2 text-right font-mono text-amber-300 tabular-nums">
                              {tu.delaySec !== null && tu.delaySec !== undefined
                                ? `${tu.delaySec > 0 ? '+' : ''}${Math.round(tu.delaySec / 60)}m`
                                : 'N/A'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="text-xs text-slate-400 py-10 text-center">
                    No active live trip updates on this corridor right now.
                  </p>
                )}
              </div>
            </div>
          </div>
        ) : (
          <p className="text-xs text-slate-400 py-6">
            Select an observed corridor to compare Historical, Scheduled, ML Prediction, and Live Transit layers.
          </p>
        )}
      </Panel>

      {/* Top Routes Requiring Review */}
      <Panel>
        <PanelHeader
          title="Top Routes Flagged for Operational Review"
          subtitle="Composite priority ranking across demand intensity, variability CV, and stop overlap (indicators guide review, not overcrowding claims)."
          action={
            <Link to="/priorities" className="text-xs text-teal-400 hover:underline whitespace-nowrap">
              Full Priority Table
            </Link>
          }
        />
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-400/15 text-xs text-slate-400 text-left">
                <th className="py-2.5 pr-4 font-medium">Rank</th>
                <th className="py-2.5 pr-4 font-medium">Route</th>
                <th className="py-2.5 pr-4 font-medium">Peer Group</th>
                <th className="py-2.5 pr-4 font-medium text-right">Indicator Value</th>
                <th className="py-2.5 pr-4 font-medium text-right">Observed Hrs</th>
                <th className="py-2.5 font-medium">Review Rationale</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-400/10">
              {topReviewRoutes.map((r: any) => (
                <tr key={r.route_id} className="hover:bg-slate-800/40 transition-colors">
                  <td className="py-3 pr-4 font-mono text-teal-400 tabular-nums">#{r.rank}</td>
                  <td className="py-3 pr-4">
                    <Link
                      to={`/intelligence?route=${encodeURIComponent(r.route_id)}`}
                      className="font-semibold text-slate-100 hover:text-teal-400"
                    >
                      {r.route_short_name}
                    </Link>
                    <div className="text-xs text-slate-400 truncate max-w-[220px]">
                      {r.route_long_name}
                    </div>
                  </td>
                  <td className="py-3 pr-4 text-xs text-sky-400 whitespace-nowrap">{r.peer_group}</td>
                  <td className="py-3 pr-4 text-right font-mono font-semibold text-slate-100 tabular-nums">
                    {r.value.toFixed(1)}
                  </td>
                  <td className="py-3 pr-4 text-right font-mono text-slate-300 tabular-nums">
                    {r.eligible_observations}
                  </td>
                  <td className="py-3 text-xs text-slate-400 max-w-md">{r.ranking_reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
}
