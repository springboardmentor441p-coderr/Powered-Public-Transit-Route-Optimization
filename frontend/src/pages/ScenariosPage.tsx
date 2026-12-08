import React, { useCallback, useEffect, useState } from 'react';
import { api, RouteSummary, ScenarioResponse } from '../api/client';
import { Sliders, AlertOctagon, ArrowRight, BarChart3 } from 'lucide-react';
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
} from 'recharts';
import {
  PageHeader,
  SurfaceCard,
  LoadingPanel,
  ErrorPanel,
} from '../components/ui';

export const ScenariosPage: React.FC = () => {
  const [routes, setRoutes] = useState<RouteSummary[]>([]);
  const [selectedRoute, setSelectedRoute] = useState<string>('20');
  const [daytype, setDaytype] = useState<string>('W');
  const [inputMode, setInputMode] = useState<'pct' | 'trips'>('pct');
  const [freqChangePct, setFreqChangePct] = useState<number>(20);
  const [proposedTrips, setProposedTrips] = useState<number>(60);
  const [durationAssumption, setDurationAssumption] = useState<number>(1.0);
  const [scenarioResult, setScenarioResult] = useState<ScenarioResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .getRoutes()
      .then((res) => setRoutes(res.routes))
      .catch(() => {
        // Route list optional if default route works
      });
  }, []);

  const executeScenario = useCallback(() => {
    if (!selectedRoute) return;
    setLoading(true);
    setError(null);
    api
      .runScenario({
        route: selectedRoute,
        daytype,
        frequency_change_pct: inputMode === 'pct' ? freqChangePct : undefined,
        proposed_trips: inputMode === 'trips' && proposedTrips > 0 ? proposedTrips : undefined,
        duration_assumption: durationAssumption > 0 ? durationAssumption : undefined,
      })
      .then(setScenarioResult)
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to calculate scenario'))
      .finally(() => setLoading(false));
  }, [selectedRoute, daytype, inputMode, freqChangePct, proposedTrips, durationAssumption]);

  useEffect(() => {
    executeScenario();
  }, [executeScenario]);

  const comparisonChartData = scenarioResult
    ? [
        {
          metric: 'Scheduled Trips',
          baseline: scenarioResult.baseline.scheduled_trips,
          scenario: scenarioResult.scenario.scheduled_trips,
        },
        {
          metric: 'Service Hours',
          baseline: scenarioResult.baseline.scheduled_service_hours,
          scenario: scenarioResult.scenario.scheduled_service_hours,
        },
        {
          metric: 'Boardings / Hour',
          baseline: scenarioResult.baseline.boardings_per_scheduled_service_hour,
          scenario: scenarioResult.scenario.boardings_per_scheduled_service_hour,
        },
      ]
    : [];

  return (
    <div className="space-y-6 animate-fadeIn">
      <PageHeader
        title="Interactive Scenario Calculator"
        subtitle="Deterministic service sensitivity arithmetic holding observed/forecast boardings constant across trip adjustments."
        badge={scenarioResult ? `Route ${selectedRoute} (${daytype})` : undefined}
        provenance={['Scenario assumption', 'Scheduled']}
      />

      {error && (
        <ErrorPanel title="Scenario calculation error" message={error} onRetry={executeScenario} />
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Input Parameters Panel */}
        <SurfaceCard
          title="Service Adjustment Controls"
          icon={<Sliders className="w-4 h-4 text-cyan-400" />}
        >
          <div className="space-y-5">
            <div>
              <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">
                Route Identifier
              </label>
              <select
                value={selectedRoute}
                onChange={(e) => setSelectedRoute(e.target.value)}
                className="w-full bg-slate-800 border border-slate-700 text-white rounded-xl px-3.5 py-2.5 text-sm font-semibold focus:outline-none focus:border-cyan-400"
              >
                {routes.length === 0 ? (
                  <option value={selectedRoute}>Route {selectedRoute}</option>
                ) : (
                  routes.map((r) => (
                    <option key={r.route} value={r.route}>
                      Route {r.route}
                    </option>
                  ))
                )}
              </select>
            </div>

            <div>
              <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">
                Service Daytype
              </label>
              <div className="grid grid-cols-3 gap-2">
                {['W', 'A', 'U'].map((dt) => (
                  <button
                    key={dt}
                    onClick={() => setDaytype(dt)}
                    className={`py-2 text-xs font-semibold rounded-xl transition ${
                      daytype === dt
                        ? 'bg-cyan-500 text-white shadow'
                        : 'bg-slate-800 text-slate-400 hover:text-white'
                    }`}
                  >
                    {dt === 'W' ? 'Weekday' : dt === 'A' ? 'Saturday' : 'Sunday'}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">
                Adjustment Mode
              </label>
              <div className="grid grid-cols-2 gap-2">
                <button
                  onClick={() => setInputMode('pct')}
                  className={`py-1.5 text-xs font-semibold rounded-xl transition ${
                    inputMode === 'pct'
                      ? 'bg-indigo-500 text-white shadow'
                      : 'bg-slate-800 text-slate-400 hover:text-white'
                  }`}
                >
                  Frequency %
                </button>
                <button
                  onClick={() => {
                    if (scenarioResult) setProposedTrips(scenarioResult.scenario.scheduled_trips);
                    setInputMode('trips');
                  }}
                  className={`py-1.5 text-xs font-semibold rounded-xl transition ${
                    inputMode === 'trips'
                      ? 'bg-indigo-500 text-white shadow'
                      : 'bg-slate-800 text-slate-400 hover:text-white'
                  }`}
                >
                  Exact Trips
                </button>
              </div>
            </div>

            {inputMode === 'pct' ? (
              <div>
                <div className="flex justify-between items-center mb-1.5">
                  <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    Frequency Change
                  </label>
                  <span
                    className={`text-sm font-bold font-mono tabular-nums ${
                      freqChangePct > 0
                        ? 'text-emerald-400'
                        : freqChangePct < 0
                        ? 'text-rose-400'
                        : 'text-slate-400'
                    }`}
                  >
                    {freqChangePct > 0 ? `+${freqChangePct}%` : `${freqChangePct}%`}
                  </span>
                </div>
                <input
                  type="range"
                  min="-50"
                  max="100"
                  step="5"
                  value={freqChangePct}
                  onChange={(e) => setFreqChangePct(Number(e.target.value))}
                  className="w-full accent-cyan-500 bg-slate-800 h-2 rounded-lg cursor-pointer"
                />
                <div className="flex justify-between text-[11px] text-slate-400 mt-1 font-mono">
                  <span>-50%</span>
                  <span>0%</span>
                  <span>+100%</span>
                </div>
              </div>
            ) : (
              <div>
                <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">
                  Proposed Daily Trips
                </label>
                <input
                  type="number"
                  min="1"
                  max="500"
                  value={proposedTrips}
                  onChange={(e) => setProposedTrips(Math.max(1, Number(e.target.value)))}
                  className="w-full bg-slate-800 border border-slate-700 text-white rounded-xl px-3.5 py-2 text-sm font-mono tabular-nums focus:outline-none focus:border-cyan-400"
                />
              </div>
            )}

            <div>
              <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 block mb-1.5">
                Assumed Duration / Trip (Hours)
              </label>
              <input
                type="number"
                step="0.1"
                min="0.2"
                max="3.0"
                value={durationAssumption}
                onChange={(e) => setDurationAssumption(Number(e.target.value))}
                className="w-full bg-slate-800 border border-slate-700 text-white rounded-xl px-3.5 py-2 text-sm font-mono tabular-nums focus:outline-none focus:border-cyan-400"
              />
              <span className="text-[11px] text-slate-400 mt-1 block">
                Set 0 to default to baseline service hours / trips.
              </span>
            </div>
          </div>
        </SurfaceCard>

        {/* Results Panel */}
        <div className="lg:col-span-2 space-y-6">
          {loading && !scenarioResult ? (
            <LoadingPanel message="Computing deterministic scenario ratios..." />
          ) : scenarioResult ? (
            <SurfaceCard
              title="Deterministic Arithmetic Outcomes"
              subtitle={`Boardings held strictly constant at ${scenarioResult.boardings_held_constant.toLocaleString()} rides · Assumed ${scenarioResult.trip_duration_hours_assumed}h/trip`}
              provenance="Scenario assumption"
              rightSlot={
                <span className="text-xs px-2.5 py-1 rounded-full font-mono bg-cyan-500/10 text-cyan-300 border border-cyan-500/25 tabular-nums">
                  {scenarioResult.difference.frequency_change_pct >= 0
                    ? `+${scenarioResult.difference.frequency_change_pct}%`
                    : `${scenarioResult.difference.frequency_change_pct}%`}{' '}
                  Trips
                </span>
              }
            >
              <div className="space-y-6">
                {/* Comparison Grid */}
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 tabular-nums">
                  <div className="bg-slate-800/50 p-4 rounded-xl border border-slate-700/50 space-y-3">
                    <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 block">
                      Scheduled Trips &amp; Hours
                    </span>
                    <div className="flex items-center justify-between">
                      <div>
                        <span className="text-xs text-slate-400">Baseline Trips</span>
                        <p className="text-xl font-bold text-white font-mono">
                          {scenarioResult.baseline.scheduled_trips}
                        </p>
                      </div>
                      <ArrowRight className="w-5 h-5 text-slate-400" />
                      <div className="text-right">
                        <span className="text-xs text-slate-400">Scenario Trips</span>
                        <p className="text-xl font-bold text-cyan-400 font-mono">
                          {scenarioResult.scenario.scheduled_trips}
                        </p>
                      </div>
                    </div>
                    <div className="text-xs text-slate-300 border-t border-slate-700/50 pt-2 flex justify-between">
                      <span>Service Hours:</span>
                      <span className="font-mono text-white">
                        {scenarioResult.baseline.scheduled_service_hours}h →{' '}
                        {scenarioResult.scenario.scheduled_service_hours}h
                        <span
                          className={`ml-1.5 font-bold ${
                            scenarioResult.difference.service_hours_delta >= 0
                              ? 'text-amber-400'
                              : 'text-emerald-400'
                          }`}
                        >
                          (
                          {scenarioResult.difference.service_hours_delta >= 0
                            ? `+${scenarioResult.difference.service_hours_delta}`
                            : scenarioResult.difference.service_hours_delta}
                          h)
                        </span>
                      </span>
                    </div>
                  </div>

                  <div className="bg-slate-800/50 p-4 rounded-xl border border-slate-700/50 space-y-3">
                    <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400 block">
                      Conditional Vehicle-Hour Productivity
                    </span>
                    <div className="flex items-center justify-between">
                      <div>
                        <span className="text-xs text-slate-400">Baseline Ratio</span>
                        <p className="text-xl font-bold text-white font-mono">
                          {scenarioResult.baseline.boardings_per_scheduled_service_hour}
                        </p>
                      </div>
                      <ArrowRight className="w-5 h-5 text-slate-400" />
                      <div className="text-right">
                        <span className="text-xs text-slate-400">Conditional Ratio</span>
                        <p className="text-xl font-bold text-indigo-400 font-mono">
                          {scenarioResult.scenario.boardings_per_scheduled_service_hour}
                        </p>
                      </div>
                    </div>
                    <div className="text-xs text-slate-300 border-t border-slate-700/50 pt-2 flex justify-between">
                      <span>Boardings / Trip:</span>
                      <span className="font-mono text-white">
                        {scenarioResult.baseline.boardings_per_scheduled_trip} →{' '}
                        {scenarioResult.scenario.boardings_per_scheduled_trip}
                      </span>
                    </div>
                  </div>
                </div>

                {/* Comparison Bar Chart */}
                <div className="bg-slate-950/40 border border-slate-800/80 rounded-xl p-4">
                  <div className="flex items-center gap-2 text-xs font-semibold text-slate-300 mb-3">
                    <BarChart3 className="w-4 h-4 text-cyan-400" />
                    Baseline vs. Scenario Sensitivity Profile
                  </div>
                  <div className="w-full h-[210px]">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart
                        data={comparisonChartData}
                        margin={{ top: 5, right: 20, left: 0, bottom: 5 }}
                      >
                        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                        <XAxis
                          dataKey="metric"
                          stroke="#64748b"
                          tick={{ fill: '#94a3b8', fontSize: 11 }}
                        />
                        <YAxis stroke="#64748b" tick={{ fill: '#94a3b8', fontSize: 11 }} />
                        <Tooltip
                          contentStyle={{
                            backgroundColor: '#0f172a',
                            borderColor: '#334155',
                            borderRadius: '0.75rem',
                            color: '#f8fafc',
                            fontSize: '12px',
                          }}
                        />
                        <Legend verticalAlign="top" height={28} />
                        <Bar dataKey="baseline" name="Baseline" fill="#64748b" radius={[5, 5, 0, 0]} />
                        <Bar dataKey="scenario" name="Scenario" fill="#06b6d4" radius={[5, 5, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>

                {/* Missing Constraints Notice Card */}
                <div className="bg-amber-950/20 border border-amber-800/40 p-4 rounded-xl space-y-2">
                  <div className="flex items-center gap-2 text-amber-400 font-bold text-xs uppercase tracking-wide">
                    <AlertOctagon className="w-4 h-4" />
                    Explicit Declaration of Unmodeled Operational Constraints
                  </div>
                  <p className="text-xs text-slate-300">
                    This sensitivity model holds passenger demand static. Real-world transit service changes require verifying:
                  </p>
                  <ul className="text-xs text-slate-400 space-y-1 list-disc list-inside">
                    {scenarioResult.missing_operational_constraints.map((c, i) => (
                      <li key={i}>{c}</li>
                    ))}
                  </ul>
                </div>
              </div>
            </SurfaceCard>
          ) : null}
        </div>
      </div>
    </div>
  );
};
