import React, { useEffect, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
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

export function DemandForecastingPage() {
  const [searchParams] = useSearchParams();
  const [routeId, setRouteId] = useState(searchParams.get('route') || '');
  const [horizonHours, setHorizonHours] = useState(24);
  const [issueMode, setIssueMode] = useState<'holdout' | 'latest' | 'live'>('live');

  const { data: routesRes, isLoading: routesLoading } = useQuery({
    queryKey: ['forecast-routes'],
    queryFn: async () => (await api.get('/routes?limit=500')).data,
  });

  useEffect(() => {
    if (!routeId && routesRes?.routes?.length > 0) {
      const supported = routesRes.routes.find((r: any) => r.forecast_supported) || routesRes.routes[0];
      setRouteId(supported.id);
    }
  }, [routesRes, routeId]);

  const forecastMutation = useMutation({
    mutationFn: async (vars: { routeId: string; horizonHours: number; issueTime?: string }) => {
      const { data } = await api.post('/ml/forecast', vars);
      return data;
    },
  });

  useEffect(() => {
    if (routeId) {
      forecastMutation.mutate({
        routeId,
        horizonHours,
        ...(issueMode === 'latest' ? { issueTime: 'latest' } : issueMode === 'live' ? { issueTime: new Date().toISOString() } : {}),
      });
    }
  }, [routeId, horizonHours, issueMode]);

  if (routesLoading) return <LoadingState message="Loading forecasting candidates..." />;

  const fc = forecastMutation.data;
  const fcRows = fc?.forecasts || [];
  const hasIntervals = fcRows.some((f: any) => f.upper_90 !== null && f.lower_90 !== null);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-100">Demand Forecasting</h1>
          <p className="text-sm text-slate-400 mt-1">
            Strictly causal hourly boarding forecasts conditioned on pre-cutoff lags, GTFS hourly schedules, and validation-calibrated intervals.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <Select
            value={routeId}
            onChange={(e) => setRouteId(e.target.value)}
            className="min-w-[220px]"
          >
            {(routesRes?.routes || []).map((r: any) => (
              <option key={r.id} value={r.id}>
                {r.route_short_name} — {r.forecast_supported ? `${r.observed_hours}h history` : 'Unsupported'}
              </option>
            ))}
          </Select>

          <Select
            value={issueMode}
            onChange={(e) => setIssueMode(e.target.value as 'holdout' | 'latest' | 'live')}
          >
            <option value="holdout">Holdout Backtest Window</option>
            <option value="latest">Forward from Latest Historical Obs</option>
            <option value="live">Forecast from Current Time (latest boarding labels)</option>
          </Select>

          <Select
            value={horizonHours}
            onChange={(e) => setHorizonHours(Number(e.target.value))}
          >
            <option value={12}>12-Hour Horizon</option>
            <option value={24}>24-Hour Horizon</option>
            <option value={48}>48-Hour Horizon</option>
            <option value={72}>72-Hour Horizon</option>
          </Select>

          <Button
            size="sm"
            onClick={() =>
              forecastMutation.mutate({
                routeId,
                horizonHours,
                ...(issueMode === 'latest' ? { issueTime: 'latest' } : issueMode === 'live' ? { issueTime: new Date().toISOString() } : {}),
              })
            }
            disabled={forecastMutation.isPending || !routeId}
          >
            {forecastMutation.isPending ? 'Generating...' : 'Run Forecast'}
          </Button>
        </div>
      </div>

      {fc && fc.supported && (
        <>
          <ProvenanceBanner
            categories={['OBSERVED', 'PREDICTED']}
            modelVersion={fc.model_version}
            note={`Mode: ${fc.issue_mode === 'live_current_time' ? 'Current time (latest available boarding labels; archive fallback if none)' : fc.issue_mode === 'latest' ? 'Forward beyond latest obs' : 'Holdout comparison'} · Cutoff: ${fc.forecast_issue_time?.slice(0, 16)} · Horizon: ${fc.prediction_horizon_hours}h`}
          />

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <KpiMetric label="Serving Model" value={fc.selected_model} meta={fc.model_version} accent="teal" />
            <KpiMetric
              label={fc.window_metrics ? 'Window Holdout MAE' : 'Route Test MAE'}
              value={fc.window_metrics?.model_mae ?? fc.route_test_metrics?.mae ?? fc.model_test_metrics?.mae ?? 'N/A'}
              meta={
                fc.window_metrics
                  ? `Baseline MAE: ${fc.window_metrics.baseline_mae} (${fc.window_metrics.n_actuals}h)`
                  : 'Chronological evaluation'
              }
              accent="sky"
            />
            <KpiMetric
              label={fc.window_metrics ? 'Window Holdout WAPE' : 'Model Test WAPE'}
              value={
                (fc.window_metrics?.model_wape ?? fc.model_test_metrics?.wape) !== null
                  ? `${fc.window_metrics?.model_wape ?? fc.model_test_metrics?.wape}%`
                  : 'N/A'
              }
              meta={
                fc.window_metrics
                  ? `Seasonal baseline WAPE: ${fc.window_metrics.baseline_wape}%`
                  : `RMSE: ${fc.model_test_metrics?.rmse ?? 'N/A'}`
              }
            />
            <KpiMetric
              label="Conformal Interval (P90)"
              value={
                fc.residual_calibration
                  ? `±${fc.residual_calibration.peak_q90} / ±${fc.residual_calibration.off_peak_q90}`
                  : 'N/A'
              }
              meta="Peak / off-peak validation quantile"
              accent="amber"
            />
          </div>

          <Panel>
            <PanelHeader
              title={`Historical vs Predicted Hourly Demand — ${fc.route_short_name}`}
              subtitle="Shaded violet band shows split-conformal 90% empirical validation error interval; dashed slate trace shows hourly seasonal-average baseline."
            />
            <PlotlyChart
              height={410}
              data={[
                ...(hasIntervals
                  ? [
                      {
                        x: fcRows.map((f: any) => f.timestamp),
                        y: fcRows.map((f: any) => f.upper_90),
                        type: 'scatter' as const,
                        mode: 'lines' as const,
                        line: { width: 0 },
                        name: 'P90 Upper',
                        showlegend: false,
                      },
                      {
                        x: fcRows.map((f: any) => f.timestamp),
                        y: fcRows.map((f: any) => f.lower_90),
                        type: 'scatter' as const,
                        mode: 'lines' as const,
                        fill: 'tonexty' as const,
                        fillcolor: 'rgba(167, 139, 250, 0.16)',
                        line: { width: 0 },
                        name: 'Validation P90 Band',
                      },
                    ]
                  : []),
                {
                  x: (fc.history || []).map((h: any) => h.timestamp),
                  y: (fc.history || []).map((h: any) => h.actual_ridership),
                  type: 'scatter' as const,
                  mode: 'lines' as const,
                  name: 'OBSERVED (History)',
                  line: { color: '#14B8A6', width: 2.2 },
                },
                {
                  x: fcRows.map((f: any) => f.timestamp),
                  y: fcRows.map((f: any) => f.baseline_seasonal_ridership),
                  type: 'scatter' as const,
                  mode: 'lines' as const,
                  name: 'Baseline (Seasonal Avg)',
                  line: { color: '#64748B', width: 1.5, dash: 'dash' as const },
                },
                {
                  x: fcRows.map((f: any) => f.timestamp),
                  y: fcRows.map((f: any) => f.predicted_ridership),
                  type: 'scatter' as const,
                  mode: 'lines+markers' as const,
                  name: 'PREDICTED (Model)',
                  line: { color: '#A78BFA', width: 2.5 },
                },
                ...(fcRows.some((f: any) => f.actual_ridership !== null)
                  ? [
                      {
                        x: fcRows
                          .filter((f: any) => f.actual_ridership !== null)
                          .map((f: any) => f.timestamp),
                        y: fcRows
                          .filter((f: any) => f.actual_ridership !== null)
                          .map((f: any) => f.actual_ridership),
                        type: 'scatter' as const,
                        mode: 'lines+markers' as const,
                        name: 'OBSERVED (Holdout Actual)',
                        line: { color: '#38BDF8', width: 2, dash: 'dot' as const },
                      },
                    ]
                  : []),
              ]}
              layout={{
                yaxis: { title: { text: 'Boardings / Hour' } },
              }}
            />
          </Panel>

          <Panel>
            <PanelHeader
              title="Model Provenance & Conditioning Inputs"
              subtitle="Trained metadata, strictly causal inference rule, and used feature groups."
            />
            <div className="grid grid-cols-1 md:grid-cols-3 gap-6 text-xs">
              <div>
                <div className="text-slate-400">Model & Training Timestamp</div>
                <div className="font-mono text-slate-200 mt-1">{fc.model_version}</div>
                <div className="text-slate-500 mt-0.5">{fc.trained_at?.slice(0, 19).replace('T', ' ')} UTC</div>
              </div>
              <div>
                <div className="text-slate-400">Causal Conditioning Rule</div>
                <div className="text-slate-300 mt-1">
                  Recursive multi-step roll-forward: future lags use only pre-cutoff observations or prior predicted steps; scheduled departures come from target-hour GTFS timetable.
                </div>
              </div>
              <div>
                <div className="text-slate-400">Input Feature Space</div>
                <div className="font-mono text-slate-300 mt-1">
                  {fc.feature_config?.total_input_features ?? 18} inputs ({fc.feature_config?.numeric_features?.slice(0, 6).join(', ')}…)
                </div>
              </div>
            </div>
          </Panel>
        </>
      )}

      {fc && !fc.supported && (
        <Panel>
          <PanelHeader
            title="Forecast Unavailable for Selected Route"
            kicker="Capability Disclosure"
          />
          <p className="text-sm text-amber-300">{fc.reason}</p>
          <p className="text-xs text-slate-400 mt-2">
            RouteRanker refuses to fabricate predictions for routes lacking sufficient matched historical observations.
          </p>
        </Panel>
      )}

      {forecastMutation.isError && (
        <ErrorState
          message={(forecastMutation.error as any)?.response?.data?.error || 'Forecast request failed.'}
        />
      )}
    </div>
  );
}
