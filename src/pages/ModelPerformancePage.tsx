import React from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../lib/api';
import { useAuth } from '../context/AuthContext';
import { ProvenanceBanner } from '../components/ProvenanceBanner';
import { PlotlyChart } from '../components/charts/PlotlyChart';
import {
  Button,
  ErrorState,
  KpiMetric,
  LoadingState,
  Panel,
  PanelHeader,
} from '../components/ui/Primitives';

export function ModelPerformancePage() {
  const queryClient = useQueryClient();
  const { user, setAuthModalOpen } = useAuth();

  const { data: liveMetrics } = useQuery({
    queryKey: ['ml-live-evaluation'],
    queryFn: async () => (await api.get('/ml/live-evaluation')).data,
    refetchInterval: 15000,
  });

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['ml-evaluation'],
    queryFn: async () => (await api.get('/ml/evaluation')).data,
  });

  const trainMutation = useMutation({
    mutationFn: async () => (await api.post('/ml/train')).data,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['ml-evaluation'] });
      void queryClient.invalidateQueries({ queryKey: ['analytics-overview'] });
    },
  });

  if (isLoading) return <LoadingState message="Loading chronological model evaluation..." />;
  if (error || !data) {
    return (
      <ErrorState
        message={(error as any)?.response?.data?.error || 'Evaluation report not found.'}
        onRetry={() => void refetch()}
      />
    );
  }

  const comparisons = data.model_comparisons || [];
  const sample = data.test_actual_vs_predicted || [];
  const routeErrors = data.route_level_errors || [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-100">Model Performance & Evaluation</h1>
          <p className="text-sm text-slate-400 mt-1">
            Chronological train/validation/test evaluation comparing baselines against regression candidates on identical eligible rows.
          </p>
        </div>

        {user ? (
          <Button
            size="sm"
            onClick={() => trainMutation.mutate()}
            disabled={trainMutation.isPending}
          >
            {trainMutation.isPending ? 'Retraining Models...' : 'Retrain Models'}
          </Button>
        ) : (
          <Button size="sm" variant="secondary" onClick={() => setAuthModalOpen(true)}>
            Sign In to Retrain
          </Button>
        )}
      </div>

      <ProvenanceBanner
        categories={['OBSERVED', 'PREDICTED']}
        datasetVersion={data.dataset_version}
        modelVersion={data.model_version}
        note={`Criterion: ${data.selection_criterion} · Metrics are historical holdout scores; live GTFS-RT has no passenger-count labels for rolling accuracy evaluation`}
      />

      <Panel>
        <PanelHeader title="Rolling Live Model Accuracy" subtitle="Computed only when timestamp-aligned actual passenger counts are received; vehicle positions and delays are not passenger labels." />
        {liveMetrics?.available ? (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <KpiMetric label="Live MAE" value={liveMetrics.mae} meta={`${liveMetrics.n} matched route-hours`} accent="teal" />
            <KpiMetric label="Live RMSE" value={liveMetrics.rmse} meta="Rolling matched observations" />
            <KpiMetric label="Live R²" value={liveMetrics.r2 ?? 'N/A'} meta="Coefficient of determination" />
            <KpiMetric label="Live WAPE" value={liveMetrics.wape == null ? 'N/A' : `${liveMetrics.wape}%`} meta={`Updated ${liveMetrics.evaluatedAt ? new Date(liveMetrics.evaluatedAt).toLocaleTimeString() : ''}`} />
          </div>
        ) : (
          <div className="rounded-lg border border-amber-500/20 bg-amber-500/5 p-3 text-sm text-amber-200">
            {liveMetrics?.reason || 'Waiting for live passenger-count observations.'}
            <p className="mt-2 text-xs text-slate-400">Connect a trusted passenger-count source and POST route-hour labels to /api/ml/live-observations. Forecasts are recorded automatically for alignment.</p>
          </div>
        )}
      </Panel>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiMetric label="Selected Model" value={data.selected_model} meta={data.model_version} accent="teal" />
        <KpiMetric
          label="Test MAE"
          value={data.selected_test_metrics?.mae ?? 'N/A'}
          meta={`${data.selected_test_metrics?.n_evaluated ?? 0} test rows`}
          accent="sky"
        />
        <KpiMetric
          label="Test RMSE"
          value={data.selected_test_metrics?.rmse ?? 'N/A'}
          meta={`WAPE: ${data.selected_test_metrics?.wape ?? 'N/A'}%`}
        />
        <KpiMetric
          label="Prediction Coverage"
          value={`${data.selected_test_metrics?.prediction_coverage_pct ?? 0}%`}
          meta={`Beats baseline on val: ${data.beats_best_baseline_on_val ? 'Yes' : 'No'}`}
          accent="amber"
        />
      </div>

      {/* Model Comparison Bar Chart & Table */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Panel className="lg:col-span-5">
          <PanelHeader
            title="Validation vs Test MAE"
            subtitle="Baselines and ML candidates evaluated on identical holdout slices."
          />
          <PlotlyChart
            height={320}
            data={[
              {
                x: comparisons.map((m: any) => m.model_name),
                y: comparisons.map((m: any) => m.val_metrics.mae),
                type: 'bar',
                name: 'Validation MAE',
                marker: { color: '#38BDF8' },
              },
              {
                x: comparisons.map((m: any) => m.model_name),
                y: comparisons.map((m: any) => m.test_metrics.mae),
                type: 'bar',
                name: 'Test MAE',
                marker: { color: '#14B8A6' },
              },
            ]}
            layout={{ barmode: 'group', yaxis: { title: { text: 'MAE (Boardings/Hr)' } } }}
          />
        </Panel>

        <Panel className="lg:col-span-7">
          <PanelHeader
            title="Chronological Benchmark Table"
            subtitle={`Train: ${data.split_windows?.train_rows} rows · Val: ${data.split_windows?.val_rows} rows · Test: ${data.split_windows?.test_rows} rows`}
          />
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-400/15 text-xs text-slate-400 text-left">
                  <th className="py-2 pr-4 font-medium">Method</th>
                  <th className="py-2 pr-4 font-medium text-right">Val MAE</th>
                  <th className="py-2 pr-4 font-medium text-right">Val RMSE</th>
                  <th className="py-2 pr-4 font-medium text-right">Test MAE</th>
                  <th className="py-2 pr-4 font-medium text-right">Test RMSE</th>
                  <th className="py-2 font-medium text-right">Test WAPE</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-400/10 font-mono tabular-nums">
                {comparisons.map((m: any) => (
                  <tr
                    key={m.model_name}
                    className={m.model_name === data.selected_model ? 'bg-teal-500/10' : ''}
                  >
                    <td className="py-2.5 pr-4 font-sans">
                      <span className="font-medium text-slate-100">{m.model_name}</span>
                      {m.model_name === data.selected_model && (
                        <span className="ml-2 text-[11px] text-teal-400 font-mono">SELECTED</span>
                      )}
                    </td>
                    <td className="py-2.5 pr-4 text-right">{m.val_metrics.mae ?? 'N/A'}</td>
                    <td className="py-2.5 pr-4 text-right">{m.val_metrics.rmse ?? 'N/A'}</td>
                    <td className="py-2.5 pr-4 text-right text-teal-300">{m.test_metrics.mae ?? 'N/A'}</td>
                    <td className="py-2.5 pr-4 text-right">{m.test_metrics.rmse ?? 'N/A'}</td>
                    <td className="py-2.5 text-right">{m.test_metrics.wape ?? 'N/A'}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="grid grid-cols-2 gap-4 mt-5 pt-4 border-t border-slate-400/15 text-xs">
            <div>
              <div className="text-slate-400">Peak Hours Test Error</div>
              <div className="font-mono text-slate-200 mt-1">
                MAE {data.peak_vs_offpeak_test?.peak?.mae ?? 'N/A'} · WAPE{' '}
                {data.peak_vs_offpeak_test?.peak?.wape ?? 'N/A'}%
              </div>
            </div>
            <div>
              <div className="text-slate-400">Off-Peak Hours Test Error</div>
              <div className="font-mono text-slate-200 mt-1">
                MAE {data.peak_vs_offpeak_test?.off_peak?.mae ?? 'N/A'} · WAPE{' '}
                {data.peak_vs_offpeak_test?.off_peak?.wape ?? 'N/A'}%
              </div>
            </div>
          </div>
        </Panel>
      </div>

      {/* Actual vs Predicted Holdout Scatter + Top Feature Importances */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Panel className="lg:col-span-7">
          <PanelHeader
            title="Holdout Test Actual vs Predicted Scatter"
            subtitle="Diagnostic alignment across evaluated route-hour observations."
          />
          <PlotlyChart
            height={330}
            data={[
              {
                x: sample.map((s: any) => s.actual_ridership),
                y: sample.map((s: any) => s.predicted_ridership),
                text: sample.map((s: any) => `${s.route_short_name} @ ${s.timestamp.slice(0, 16)}`),
                mode: 'markers',
                type: 'scatter',
                name: 'Test Observations',
                marker: { color: '#14B8A6', size: 6, opacity: 0.75 },
              },
            ]}
            layout={{
              xaxis: { title: { text: 'Observed Ridership' } },
              yaxis: { title: { text: 'Predicted Ridership' } },
            }}
          />
        </Panel>

        <Panel className="lg:col-span-5">
          <PanelHeader
            title="Top Feature Importances"
            subtitle={`Gain/importance drivers inside ${data.selected_model} across ${data.feature_config?.total_input_features ?? 18} inputs.`}
          />
          {(data.feature_importances || []).length === 0 ? (
            <p className="text-xs text-slate-400">Feature importance metrics unavailable.</p>
          ) : (
            <PlotlyChart
              height={330}
              data={[
                {
                  y: [...(data.feature_importances || [])]
                    .slice(0, 10)
                    .reverse()
                    .map((f: any) => f.feature),
                  x: [...(data.feature_importances || [])]
                    .slice(0, 10)
                    .reverse()
                    .map((f: any) => f.importance_pct ?? f.importance ?? 0),
                  type: 'bar',
                  orientation: 'h',
                  marker: { color: '#38BDF8' },
                  name: 'Importance (%)',
                },
              ]}
              layout={{
                margin: { l: 170, r: 20, t: 10, b: 40 },
                xaxis: { title: { text: 'Relative Importance (%)' } },
              }}
            />
          )}
        </Panel>
      </div>

      {/* Chronological Split Windows, Hyperparameters & Regime Analysis */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Panel className="lg:col-span-6 space-y-3 text-xs">
          <PanelHeader
            title="Training Dataset Windows & Hyperparameters"
            subtitle={`Trained at ${data.trained_at ? String(data.trained_at).slice(0, 19).replace('T', ' ') + ' UTC' : 'N/A'}`}
          />
          <div className="space-y-1.5 font-mono text-slate-300">
            <div>
              <span className="text-slate-400 font-sans">Train Window ({data.split_windows?.train_rows} rows): </span>
              {data.split_windows?.train_start?.slice(0, 16)} → {data.split_windows?.train_end?.slice(0, 16)}
            </div>
            <div>
              <span className="text-slate-400 font-sans">Validation Window ({data.split_windows?.val_rows} rows): </span>
              {data.split_windows?.val_start?.slice(0, 16)} → {data.split_windows?.val_end?.slice(0, 16)}
            </div>
            <div>
              <span className="text-slate-400 font-sans">Test Window ({data.split_windows?.test_rows} rows): </span>
              {data.split_windows?.test_start?.slice(0, 16)} → {data.split_windows?.test_end?.slice(0, 16)}
            </div>
          </div>
          {data.feature_config?.hyperparameters && (
            <div className="pt-3 border-t border-slate-400/15">
              <div className="text-slate-400 mb-1.5">Selected Estimator Hyperparameters</div>
              <div className="flex flex-wrap gap-3 font-mono text-[11px] text-teal-300">
                {Object.entries(data.feature_config.hyperparameters).map(([k, v]: [string, any]) => (
                  <span key={k}>
                    {k}={String(v)}
                  </span>
                ))}
              </div>
            </div>
          )}
        </Panel>

        <Panel className="lg:col-span-6 space-y-3 text-xs">
          <PanelHeader
            title="Validation vs Test Regime Shift & Uncertainty Calibration"
            subtitle="Split-conformal error quantiles and weekday/weekend distribution comparison."
          />
          {data.split_regime_analysis && (
            <div className="space-y-2 text-slate-300">
              <div className="font-mono text-[11px] text-sky-300">
                Val mean: {data.split_regime_analysis.val_mean_ridership} ({data.split_regime_analysis.val_weekend_share_pct}% weekend) · Test mean:{' '}
                {data.split_regime_analysis.test_mean_ridership} ({data.split_regime_analysis.test_weekend_share_pct}% weekend)
              </div>
              <p className="leading-relaxed">{data.split_regime_analysis.explanation}</p>
            </div>
          )}
          {data.residual_calibration && (
            <div className="pt-3 border-t border-slate-400/15 font-mono text-[11px] text-slate-300">
              Conformal Residual Quantiles ({data.residual_calibration.method}): Peak P50 ±
              {data.residual_calibration.peak_q50} / P90 ±{data.residual_calibration.peak_q90} · Off-Peak P50 ±
              {data.residual_calibration.off_peak_q50} / P90 ±{data.residual_calibration.off_peak_q90}
            </div>
          )}
        </Panel>
      </div>

      {/* Route-level Error Breakdown + Limitations & Monitoring Status */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <Panel className="lg:col-span-7">
          <PanelHeader title="Route-Level Test Error Breakdown" />
          <div className="overflow-x-auto max-h-80 overflow-y-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-slate-400/15 text-xs text-slate-400 text-left">
                  <th className="py-2 pr-4 font-medium">Route</th>
                  <th className="py-2 pr-4 font-medium text-right">Rows</th>
                  <th className="py-2 pr-4 font-medium text-right">Mean Actual</th>
                  <th className="py-2 pr-4 font-medium text-right">MAE</th>
                  <th className="py-2 font-medium text-right">WAPE</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-400/10 font-mono tabular-nums text-xs">
                {routeErrors.map((r: any) => (
                  <tr key={r.route_id}>
                    <td className="py-2 pr-4 text-teal-400 font-semibold">{r.route_short_name}</td>
                    <td className="py-2 pr-4 text-right">{r.n_test_rows}</td>
                    <td className="py-2 pr-4 text-right">{r.mean_actual}</td>
                    <td className="py-2 pr-4 text-right">{r.mae}</td>
                    <td className="py-2 text-right">{r.wape ?? 'N/A'}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel className="lg:col-span-5 space-y-4">
          <PanelHeader title="Monitoring Scope & Disclosed Limitations" />
          <div className="bg-[#0F192B] border border-amber-400/25 rounded-lg px-3 py-2.5 text-xs">
            <div className="font-semibold text-amber-300">
              {data.monitoring_status?.continuous_drift_monitoring
                ? 'Live Drift Monitoring Active'
                : 'Offline Batch Evaluation Only — Automated Live Drift Monitoring Not Configured'}
            </div>
            <div className="text-slate-400 mt-1">
              {data.monitoring_status?.status_note ||
                'Accuracy metrics reflect chronological holdout evaluation on archived datasets; retrain manually after uploading new feeds.'}
            </div>
          </div>
          <ul className="space-y-2.5 text-xs text-slate-300 list-disc pl-4">
            {(data.limitations || []).map((lim: string, idx: number) => (
              <li key={idx}>{lim}</li>
            ))}
          </ul>
        </Panel>
      </div>
    </div>
  );
}
