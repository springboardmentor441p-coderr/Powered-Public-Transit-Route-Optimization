import React, { useCallback, useEffect, useState } from 'react';
import {
  api,
  RouteSummary,
  RouteHistoryItem,
  ForecastsResponse,
  ReplayStateResponse,
} from '../api/client';
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  Legend,
  ReferenceLine,
} from 'recharts';
import {
  Bus,
  Clock,
  Activity,
  Award,
  Cpu,
  Play,
  Pause,
  SkipForward,
  RotateCcw,
  ShieldCheck,
} from 'lucide-react';
import {
  PageHeader,
  KpiCard,
  SurfaceCard,
  LoadingPanel,
  ErrorPanel,
  EmptyPanel,
} from '../components/ui';

const statusBadgeClass = (status?: string) => {
  if (status === 'ok') {
    return 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30';
  }
  if (status === 'fallback') {
    return 'bg-amber-500/10 text-amber-300 border-amber-500/30';
  }
  return 'bg-rose-500/10 text-rose-300 border-rose-500/30';
};

const replayStatusClass = (status?: string) => {
  if (status === 'running') {
    return 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35';
  }
  if (status === 'completed') {
    return 'bg-cyan-500/15 text-cyan-300 border-cyan-500/35';
  }
  return 'bg-slate-800 text-slate-300 border-slate-700';
};

const calcReplayProgress = (startStr: string, curStr: string, endStr: string) => {
  const s = Date.parse(startStr);
  const c = Date.parse(curStr);
  const e = Date.parse(endStr);
  if (Number.isNaN(s) || Number.isNaN(c) || Number.isNaN(e) || e <= s) {
    return { day: 1, totalDays: 61, pct: 0 };
  }
  const day = Math.max(1, Math.round((c - s) / 86400000) + 1);
  const totalDays = Math.max(1, Math.round((e - s) / 86400000) + 1);
  const pct = Math.min(100, Math.max(0, Math.round((day / totalDays) * 100)));
  return { day, totalDays, pct };
};

export const RouteDetailPage: React.FC = () => {
  const [routes, setRoutes] = useState<RouteSummary[]>([]);
  const [selectedRoute, setSelectedRoute] = useState<string>('20');
  const [experiment, setExperiment] = useState<'matched_service' | 'demand_only'>('matched_service');
  const [history, setHistory] = useState<RouteHistoryItem[]>([]);
  const [forecasts, setForecasts] = useState<ForecastsResponse | null>(null);
  const [daytype, setDaytype] = useState<string>('All');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [replay, setReplay] = useState<ReplayStateResponse | null>(null);
  const [replaySpeed, setReplaySpeed] = useState<number>(1);
  const [replayBusy, setReplayBusy] = useState<boolean>(false);
  const [replayError, setReplayError] = useState<string | null>(null);

  useEffect(() => {
    api
      .getRoutes()
      .then((res) => {
        setRoutes(res.routes);
        if (res.routes.length > 0 && !res.routes.some((r) => r.route === selectedRoute)) {
          setSelectedRoute(res.routes[0].route);
        }
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load route list'));
  }, []);

  const loadRouteTelemetry = useCallback(() => {
    if (!selectedRoute) return;
    setLoading(true);
    setError(null);

    Promise.all([
      api.getRouteHistory(selectedRoute, daytype === 'All' ? undefined : daytype),
      api.getForecasts(selectedRoute, experiment).catch(() => null),
    ])
      .then(([histRes, foreRes]) => {
        setHistory(histRes.history);
        setForecasts(foreRes);
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load route history'))
      .finally(() => setLoading(false));
  }, [selectedRoute, daytype, experiment]);

  useEffect(() => {
    loadRouteTelemetry();
  }, [loadRouteTelemetry]);

  useEffect(() => {
    if (!selectedRoute) return;
    let active = true;
    setReplayError(null);
    api
      .createReplay({
        route: selectedRoute,
        experiment,
        start_date: '2026-06-01',
        end_date: '2026-07-31',
        playback_speed: replaySpeed,
        reporting_delay_days: 1,
      })
      .then((res) => {
        if (active) setReplay(res);
      })
      .catch((err) => {
        if (active) setReplayError(err instanceof Error ? err.message : 'Replay unavailable');
      });
    return () => {
      active = false;
    };
  }, [selectedRoute, experiment]);

  useEffect(() => {
    if (!replay || replay.status !== 'running') return;
    const timer = window.setInterval(() => {
      api
        .getReplay(replay.replay_id)
        .then(setReplay)
        .catch(() => {
          // Ignore transient polling error
        });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [replay?.replay_id, replay?.status]);

  const sendReplayControl = async (
    action: 'start' | 'pause' | 'advance' | 'reset',
    speedOverride?: number
  ) => {
    if (!replay) return;
    setReplayBusy(true);
    setReplayError(null);
    try {
      const updated = await api.controlReplay(replay.replay_id, {
        action,
        days: 1,
        playback_speed: speedOverride ?? replaySpeed,
      });
      setReplay(updated);
    } catch (err) {
      setReplayError(err instanceof Error ? err.message : 'Replay control failed');
    } finally {
      setReplayBusy(false);
    }
  };

  const handleSpeedChange = async (nextSpeed: number) => {
    setReplaySpeed(nextSpeed);
    if (!replay) return;
    try {
      const updated = await api.controlReplay(replay.replay_id, {
        action: replay.status === 'running' ? 'start' : 'pause',
        playback_speed: nextSpeed,
      });
      setReplay(updated);
    } catch {
      // Ignore if speed update fails
    }
  };

  const totalRides = history.reduce((sum, h) => sum + h.rides, 0);
  const totalTrips = history.reduce((sum, h) => sum + (h.scheduled_trips || 0), 0);
  const totalHours = history.reduce((sum, h) => sum + (h.scheduled_service_hours || 0), 0);
  const bPerTrip = totalTrips > 0 ? (totalRides / totalTrips).toFixed(2) : '—';
  const bPerHour = totalHours > 0 ? (totalRides / totalHours).toFixed(2) : '—';

  const chartData = history.slice(-60).map((h) => {
    const fPoint = forecasts?.data_points.find((p) => p.service_date === h.service_date);
    return {
      date: h.service_date,
      rides: h.rides,
      lag_7: h.lag_7d ?? null,
      forecast: fPoint?.predicted_rides ?? null,
    };
  });

  const meanObserved60d =
    chartData.length > 0
      ? Math.round(chartData.reduce((s, d) => s + d.rides, 0) / chartData.length)
      : null;

  const replayChartData =
    replay?.timeline.map((pt) => ({
      date: pt.service_date,
      predicted: pt.predicted_rides ?? null,
      revealedActual: pt.actual_revealed ? pt.actual_rides ?? null : null,
      r28: pt.rides_28_days_before ?? null,
    })) || [];

  const hasDelayGateInChart = Boolean(
    replay && replayChartData.some((pt) => pt.date === replay.latest_available_date)
  );

  const replayProgress = replay
    ? calcReplayProgress(replay.start_date, replay.virtual_date, replay.end_date)
    : null;

  const routeMetrics = forecasts?.route_metrics;

  return (
    <div className="space-y-6 animate-fadeIn">
      <PageHeader
        title={`Route ${selectedRoute} — Ridership & Service Profile`}
        subtitle="Observed daily boardings, Option 2 missing-history lag policy, real joblib regressor inference, and operational replay clock."
        provenance={['Observed', 'Scheduled', 'Predicted', 'Historical replay']}
        actions={
          <div className="flex flex-wrap items-center gap-2.5">
            <select
              value={selectedRoute}
              onChange={(e) => setSelectedRoute(e.target.value)}
              className="bg-slate-900 border border-slate-700 text-white rounded-xl px-3.5 py-2 text-xs font-semibold focus:outline-none focus:border-cyan-400"
            >
              {routes.map((r) => (
                <option key={r.route} value={r.route}>
                  Route {r.route} ({r.total_boardings.toLocaleString()} rides)
                </option>
              ))}
            </select>

            <div className="flex bg-slate-900 border border-slate-800 p-1 rounded-xl">
              {(['matched_service', 'demand_only'] as const).map((exp) => (
                <button
                  key={exp}
                  onClick={() => setExperiment(exp)}
                  className={`px-2.5 py-1 text-xs font-semibold rounded-lg transition ${
                    experiment === exp
                      ? 'bg-indigo-500 text-white shadow'
                      : 'text-slate-400 hover:text-white'
                  }`}
                >
                  {exp === 'matched_service' ? 'Demand + GTFS' : 'Demand Only'}
                </button>
              ))}
            </div>

            <div className="flex bg-slate-900 border border-slate-800 p-1 rounded-xl">
              {['All', 'W', 'A', 'U'].map((dt) => (
                <button
                  key={dt}
                  onClick={() => setDaytype(dt)}
                  className={`px-2.5 py-1 text-xs font-semibold rounded-lg transition ${
                    daytype === dt ? 'bg-cyan-500 text-white shadow' : 'text-slate-400 hover:text-white'
                  }`}
                >
                  {dt}
                </button>
              ))}
            </div>
          </div>
        }
      />

      {error && (
        <ErrorPanel title="Route telemetry unavailable" message={error} onRetry={loadRouteTelemetry} />
      )}

      {/* KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        <KpiCard
          label="Total Rides"
          value={loading ? '—' : totalRides.toLocaleString()}
          caption={`${history.length} observations`}
          provenance="Observed"
          icon={<Bus className="w-5 h-5 text-cyan-400" />}
          accent="cyan"
        />
        <KpiCard
          label="Scheduled Trips"
          value={loading ? '—' : totalTrips.toLocaleString()}
          caption={`${Math.round(totalHours).toLocaleString()} service hours`}
          provenance="Scheduled"
          icon={<Clock className="w-5 h-5 text-indigo-400" />}
          accent="indigo"
        />
        <KpiCard
          label="Boardings / Trip"
          value={loading ? '—' : bPerTrip}
          caption="Ratio-of-sums indicator"
          provenance="Observed"
          icon={<Activity className="w-5 h-5 text-emerald-400" />}
          accent="emerald"
        />
        <KpiCard
          label="Boardings / Hour"
          value={loading ? '—' : bPerHour}
          caption="Vehicle-hour productivity"
          provenance="Observed"
          icon={<Award className="w-5 h-5 text-indigo-400" />}
          accent="indigo"
        />
        <KpiCard
          label="Route Test WAPE"
          value={
            routeMetrics?.route_wape != null
              ? `${(Number(routeMetrics.route_wape) * 100).toFixed(2)}%`
              : '—'
          }
          caption={
            routeMetrics?.route_mae != null
              ? `MAE ${routeMetrics.route_mae} · Withheld ${routeMetrics.n_withheld ?? 0}`
              : `${history.length >= 20 ? 'Eligible' : 'Low sample'} (${history.length} obs)`
          }
          provenance="Predicted"
          icon={<Cpu className="w-5 h-5 text-rose-400" />}
          accent="rose"
        />
      </div>

      {/* Main Forecast Chart */}
      <SurfaceCard
        title="Daily Boardings vs. ML Regressor Forecasts"
        subtitle="Recent 60 observations showing actual boardings, exact 7-day lag baseline, 60-day mean line, and persisted model predictions."
        provenance={['Observed', 'Predicted']}
        rightSlot={
          forecasts && (
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`text-[11px] font-mono font-semibold px-2.5 py-1 rounded-lg border ${statusBadgeClass(
                  forecasts.status
                )}`}
              >
                {forecasts.status} · {forecasts.reason_code}
              </span>
              <span className="text-[11px] px-2.5 py-1 rounded-lg bg-slate-800 text-slate-300 font-mono border border-slate-700/70">
                Latest: {forecasts.latest_available_date || '—'} · v{forecasts.model_version}
              </span>
            </div>
          )
        }
      >
        {forecasts && (
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400 bg-slate-950/50 border border-slate-800/80 rounded-xl px-3.5 py-2">
            <span className="flex items-center gap-1.5">
              <ShieldCheck className="w-3.5 h-3.5 text-cyan-400" />
              {forecasts.release_delay_assumption}
            </span>
            <span className="font-mono tabular-nums">
              Issued: {new Date(forecasts.issued_at).toLocaleString()}
            </span>
          </div>
        )}

        {loading ? (
          <LoadingPanel message={`Loading Route ${selectedRoute} observations & forecasts...`} />
        ) : chartData.length === 0 ? (
          <EmptyPanel message="No observations matched the selected route and daytype filter." />
        ) : (
          <div className="w-full h-[380px]">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={{ top: 14, right: 25, left: 10, bottom: 25 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis
                  dataKey="date"
                  stroke="#64748b"
                  tick={{ fill: '#94a3b8', fontSize: 11 }}
                  minTickGap={24}
                />
                <YAxis
                  stroke="#64748b"
                  tick={{ fill: '#94a3b8', fontSize: 11 }}
                  tickFormatter={(v) => v.toLocaleString()}
                  label={{
                    value: 'Daily Rides',
                    angle: -90,
                    position: 'insideLeft',
                    fill: '#94a3b8',
                    fontSize: 11,
                  }}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0f172a',
                    borderColor: '#334155',
                    borderRadius: '0.75rem',
                    color: '#f8fafc',
                    fontSize: '12px',
                  }}
                  formatter={(val: number, name: string) => [
                    val != null ? val.toLocaleString() : 'Withheld / N/A',
                    name,
                  ]}
                />
                <Legend verticalAlign="top" height={36} />
                {meanObserved60d != null && (
                  <ReferenceLine
                    y={meanObserved60d}
                    stroke="#22d3ee"
                    strokeDasharray="3 3"
                    strokeOpacity={0.55}
                    label={{
                      value: `60d Mean (${meanObserved60d.toLocaleString()})`,
                      position: 'insideTopRight',
                      fill: '#67e8f9',
                      fontSize: 10,
                    }}
                  />
                )}
                <Line
                  type="monotone"
                  dataKey="rides"
                  stroke="#38bdf8"
                  strokeWidth={2.5}
                  name="Observed Rides"
                  dot={false}
                  connectNulls={false}
                />
                <Line
                  type="monotone"
                  dataKey="forecast"
                  stroke="#f43f5e"
                  strokeWidth={2.2}
                  strokeDasharray="4 4"
                  name={`ML Forecast (${routeMetrics?.model_used || experiment})`}
                  dot={false}
                  connectNulls={false}
                />
                <Line
                  type="monotone"
                  dataKey="lag_7"
                  stroke="#94a3b8"
                  strokeWidth={1.5}
                  strokeDasharray="2 2"
                  name="Exact 7-Day Lag Baseline"
                  dot={false}
                  connectNulls={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </SurfaceCard>

      {/* Historical Replay Clock Panel */}
      <SurfaceCard
        title="Historical Operational Replay Clock (2026-06-01 → 2026-07-31)"
        subtitle="Chronological day-by-day forecast issuance enforcing a 1-day reporting delay; target-day actuals remain hidden until permitted."
        icon={<Clock className="w-4 h-4 text-emerald-400" />}
        provenance="Historical replay"
        rightSlot={
          replay && (
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`text-[11px] font-mono font-bold uppercase px-2.5 py-1 rounded-lg border ${replayStatusClass(
                  replay.status
                )}`}
              >
                {replay.status}
              </span>
              <span className="text-[11px] font-mono px-2.5 py-1 rounded-lg bg-amber-500/10 text-amber-300 border border-amber-500/25">
                {replay.reporting_delay_days}-Day Delay (Actuals ≤ {replay.latest_available_date})
              </span>
            </div>
          )
        }
      >
        {replayError && (
          <div className="mb-4 text-xs text-rose-300 bg-rose-950/30 border border-rose-500/30 rounded-xl px-3.5 py-2">
            {replayError}
          </div>
        )}

        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 mb-4">
          {/* Controls */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={!replay || replayBusy || replay.status === 'running' || replay.status === 'completed'}
              onClick={() => sendReplayControl('start')}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300 border border-emerald-500/30 disabled:opacity-40 transition"
            >
              <Play className="w-3.5 h-3.5" />
              Start
            </button>
            <button
              type="button"
              disabled={!replay || replayBusy || replay.status !== 'running'}
              onClick={() => sendReplayControl('pause')}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-amber-500/15 hover:bg-amber-500/25 text-amber-300 border border-amber-500/30 disabled:opacity-40 transition"
            >
              <Pause className="w-3.5 h-3.5" />
              Pause
            </button>
            <button
              type="button"
              disabled={!replay || replayBusy || replay.status === 'completed'}
              onClick={() => sendReplayControl('advance')}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-300 border border-cyan-500/30 disabled:opacity-40 transition"
            >
              <SkipForward className="w-3.5 h-3.5" />
              Advance 1 Day
            </button>
            <button
              type="button"
              disabled={!replay || replayBusy}
              onClick={() => sendReplayControl('reset')}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 disabled:opacity-40 transition"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              Reset
            </button>

            <div className="flex items-center gap-1 bg-slate-900 border border-slate-800 rounded-xl p-1 ml-1">
              {[1, 2, 5].map((spd) => (
                <button
                  key={spd}
                  type="button"
                  onClick={() => handleSpeedChange(spd)}
                  className={`px-2 py-0.5 text-[11px] font-mono font-semibold rounded-lg transition ${
                    replaySpeed === spd
                      ? 'bg-indigo-500 text-white'
                      : 'text-slate-400 hover:text-white'
                  }`}
                >
                  {spd}x
                </button>
              ))}
            </div>
          </div>

          {/* Virtual Date & Target-Day Readout */}
          {replay && (
            <div className="flex flex-wrap items-center gap-2.5 text-xs tabular-nums">
              <div className="px-3 py-1.5 rounded-xl bg-slate-950/70 border border-slate-800 font-mono">
                <span className="text-slate-400 mr-1.5">Virtual Date:</span>
                <span className="text-white font-bold">{replay.virtual_date}</span>
              </div>
              <div className="px-3 py-1.5 rounded-xl bg-slate-950/70 border border-slate-800 font-mono">
                <span className="text-slate-400 mr-1.5">Forecast:</span>
                <span className="text-rose-300 font-bold">
                  {replay.target_day?.predicted_rides != null
                    ? replay.target_day.predicted_rides.toLocaleString()
                    : replay.target_day
                    ? 'Withheld'
                    : 'No Service'}
                </span>
              </div>
              <div className="px-3 py-1.5 rounded-xl bg-slate-950/70 border border-slate-800 font-mono">
                <span className="text-slate-400 mr-1.5">Target Actual:</span>
                <span className="text-amber-300 font-semibold">
                  {replay.target_day?.actual_revealed && replay.target_day?.actual_rides != null
                    ? replay.target_day.actual_rides.toLocaleString()
                    : 'Hidden (Delay Gate)'}
                </span>
              </div>
              {replay.target_day && (
                <span
                  className={`text-[11px] font-mono px-2.5 py-1 rounded-lg border ${statusBadgeClass(
                    replay.target_day.status
                  )}`}
                >
                  {replay.target_day.status} · {replay.target_day.reason_code}
                </span>
              )}
            </div>
          )}
        </div>

        {/* Replay Progress Bar */}
        {replay && replayProgress && (
          <div className="mb-5 space-y-1.5">
            <div className="flex items-center justify-between text-[11px] font-mono text-slate-400 tabular-nums">
              <span>
                Replay Window Progress: Day {replayProgress.day} / {replayProgress.totalDays}
              </span>
              <span>{replayProgress.pct}%</span>
            </div>
            <div className="h-1.5 w-full rounded-full bg-slate-800/90 overflow-hidden">
              <div
                className="h-full rounded-full bg-gradient-to-r from-emerald-400 via-cyan-400 to-indigo-400 transition-all duration-300"
                style={{ width: `${replayProgress.pct}%` }}
              />
            </div>
          </div>
        )}

        {replayChartData.length === 0 ? (
          <EmptyPanel message="Advance the replay clock to step through route observations from 2026-06-01 onward." />
        ) : (
          <div className="w-full h-[270px]">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={replayChartData} margin={{ top: 18, right: 24, left: 10, bottom: 15 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis
                  dataKey="date"
                  stroke="#64748b"
                  tick={{ fill: '#94a3b8', fontSize: 11 }}
                  minTickGap={16}
                />
                <YAxis
                  stroke="#64748b"
                  tick={{ fill: '#94a3b8', fontSize: 11 }}
                  tickFormatter={(v) => v.toLocaleString()}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0f172a',
                    borderColor: '#334155',
                    borderRadius: '0.75rem',
                    color: '#f8fafc',
                    fontSize: '12px',
                  }}
                />
                <Legend verticalAlign="top" height={32} />
                {hasDelayGateInChart && replay && (
                  <ReferenceLine
                    x={replay.latest_available_date}
                    stroke="#f59e0b"
                    strokeDasharray="4 4"
                    label={{
                      value: 'Delay Gate',
                      position: 'top',
                      fill: '#fbbf24',
                      fontSize: 10,
                    }}
                  />
                )}
                <Line
                  type="monotone"
                  dataKey="predicted"
                  stroke="#f43f5e"
                  strokeWidth={2.2}
                  strokeDasharray="4 4"
                  name="Issued Forecast (Predicted)"
                  dot={false}
                  connectNulls={false}
                />
                <Line
                  type="monotone"
                  dataKey="revealedActual"
                  stroke="#38bdf8"
                  strokeWidth={2.5}
                  name="Revealed Actuals (≤ Delay Gate)"
                  dot={false}
                  connectNulls={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </SurfaceCard>
    </div>
  );
};
