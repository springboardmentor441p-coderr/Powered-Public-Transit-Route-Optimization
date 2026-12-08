import React, { useCallback, useEffect, useState } from 'react';
import {
  Award,
  ShieldAlert,
  CheckCircle2,
  BarChart3,
  Layers,
  Cpu,
} from 'lucide-react';
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  ReferenceLine,
} from 'recharts';
import { api, ExperimentSummary, ModelEvaluationResponse } from '../api/client';
import {
  PageHeader,
  KpiCard,
  SurfaceCard,
  LoadingPanel,
  ErrorPanel,
} from '../components/ui';

const MODEL_LABELS: Record<string, string> = {
  lag_7d: '7-Day Lag Baseline',
  seasonal_mean: 'Seasonal Mean Baseline',
  ridge_pooled: 'Ridge Pooled',
  random_forest: 'Random Forest',
  xgboost: 'XGBoost Regressor',
  gradient_boosting: 'Gradient Boosting',
};

const fmtWape = (val: number | null | undefined): string =>
  val !== null && val !== undefined ? `${(val * 100).toFixed(2)}%` : 'N/A';

const fmtNum = (val: number | null | undefined, digits = 1): string =>
  val !== null && val !== undefined ? val.toFixed(digits) : '—';

export const ModelEvaluationPage: React.FC = () => {
  const [data, setData] = useState<ModelEvaluationResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchMetrics = useCallback(() => {
    setLoading(true);
    setError(null);
    api
      .getModelEvaluation()
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load model metrics'))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    fetchMetrics();
  }, [fetchMetrics]);

  if (loading) {
    return <LoadingPanel message="Loading training_metrics.json benchmarks..." />;
  }

  if (error || !data) {
    return (
      <div className="space-y-6 animate-fadeIn">
        <PageHeader
          title="Machine Learning Evaluation & Benchmarks"
          subtitle="Chronological regression pipelines evaluated on CTA daily ridership using WAPE, MAE, and RMSE."
        />
        <ErrorPanel
          title="Model benchmarks unavailable"
          message={error || 'No evaluation artifact returned by backend.'}
          onRetry={fetchMetrics}
        />
      </div>
    );
  }

  const expA = data.demand_only;
  const expB = data.matched_service;
  const ctrl = data.controlled_comparison;

  const ctrlDemandModels = ctrl?.demand_only_aligned?.models || {};
  const ctrlServiceModels = ctrl?.demand_plus_service?.models || {};
  const wapeDelta = ctrl?.comparison?.wape_delta;

  const bestExpBName = expB?.route_level_summary?.best_model || 'xgboost';
  const bestExpBMetrics = expB?.models?.[bestExpBName]?.test;
  const bestExpAName = expA?.route_level_summary?.best_model || 'xgboost';
  const bestExpAMetrics = expA?.models?.[bestExpAName]?.test;

  const baselineLag7WapePct = expA?.baselines?.lag_7d?.test?.wape
    ? Number((expA.baselines.lag_7d.test.wape * 100).toFixed(2))
    : null;

  const chartData = ['lag_7d', 'seasonal_mean', 'ridge_pooled', 'random_forest', 'xgboost']
    .map((key) => {
      const aScore = expA?.baselines?.[key]?.test?.wape ?? expA?.models?.[key]?.test?.wape;
      const bScore = expB?.baselines?.[key]?.test?.wape ?? expB?.models?.[key]?.test?.wape;
      if (aScore == null && bScore == null) return null;
      return {
        model: MODEL_LABELS[key] || key,
        demandOnly: aScore != null ? Number((aScore * 100).toFixed(2)) : null,
        matchedService: bScore != null ? Number((bScore * 100).toFixed(2)) : null,
      };
    })
    .filter(Boolean);

  const renderExperimentTable = (
    exp: ExperimentSummary | null,
    title: string,
    accent: string,
    provenance: 'Predicted' | 'Scheduled'
  ) => {
    if (!exp) return null;
    const rows: Array<{
      key: string;
      isBest: boolean;
      valMae: number;
      testMae: number;
      testRmse: number;
      testWape: number | null;
    }> = [];
    const bestName = exp.route_level_summary?.best_model;

    for (const [k, v] of Object.entries(exp.baselines || {})) {
      rows.push({
        key: k,
        isBest: false,
        valMae: v.val.mae,
        testMae: v.test.mae,
        testRmse: v.test.rmse,
        testWape: v.test.wape,
      });
    }
    for (const [k, v] of Object.entries(exp.models || {})) {
      rows.push({
        key: k,
        isBest: k === bestName,
        valMae: v.val.mae,
        testMae: v.test.mae,
        testRmse: v.test.rmse,
        testWape: v.test.wape,
      });
    }

    const totalRows =
      (exp.split_sizes?.train || 0) + (exp.split_sizes?.val || 0) + (exp.split_sizes?.test || 0);

    return (
      <SurfaceCard
        title={title}
        subtitle={`Train: ${exp.split_sizes?.train?.toLocaleString() ?? '—'} · Val: ${exp.split_sizes?.val?.toLocaleString() ?? '—'} · Test: ${exp.split_sizes?.test?.toLocaleString() ?? '—'}`}
        provenance={provenance}
        rightSlot={
          <span className={`text-xs font-mono font-semibold px-2.5 py-1 rounded-lg border ${accent} tabular-nums`}>
            {totalRows.toLocaleString()} Rows
          </span>
        }
        noPadding
      >
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs text-slate-300">
            <thead className="bg-slate-800/70 uppercase text-slate-400">
              <tr>
                <th className="px-4 py-3">Model</th>
                <th className="px-4 py-3 text-right">Val MAE</th>
                <th className="px-4 py-3 text-right">Test MAE</th>
                <th className="px-4 py-3 text-right">Test RMSE</th>
                <th className="px-4 py-3 text-right">Test WAPE</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80 font-mono tabular-nums">
              {rows.map((r) => (
                <tr
                  key={r.key}
                  className={
                    r.isBest
                      ? 'bg-emerald-950/25 text-emerald-200 font-semibold'
                      : 'hover:bg-slate-800/35 transition'
                  }
                >
                  <td className="px-4 py-3 font-sans">
                    <span className={r.isBest ? 'text-emerald-300 font-bold' : 'text-slate-200'}>
                      {MODEL_LABELS[r.key] || r.key}
                    </span>
                    {r.isBest && (
                      <span className="ml-2 text-[10px] font-mono uppercase px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/30">
                        Best
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-right">{fmtNum(r.valMae)}</td>
                  <td className="px-4 py-3 text-right">{fmtNum(r.testMae)}</td>
                  <td className="px-4 py-3 text-right">{fmtNum(r.testRmse)}</td>
                  <td className={`px-4 py-3 text-right font-bold ${r.isBest ? 'text-emerald-400' : 'text-slate-300'}`}>
                    {fmtWape(r.testWape)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </SurfaceCard>
    );
  };

  return (
    <div className="space-y-6 animate-fadeIn">
      <PageHeader
        title="Machine Learning Evaluation & Benchmarks"
        subtitle="Chronological regression pipelines evaluated dynamically from persisted training_metrics.json artifacts using WAPE, MAE, and RMSE."
        badge={`Artifact v${data.artifact_version}`}
        provenance={['Predicted', 'Observed', 'Scheduled']}
      />

      {/* Top KPI Summary */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <KpiCard
          label="Best Demand-Only WAPE"
          value={fmtWape(bestExpAMetrics?.wape)}
          caption={`${MODEL_LABELS[bestExpAName] || bestExpAName} (MAE ${fmtNum(bestExpAMetrics?.mae)})`}
          provenance="Predicted"
          icon={<Cpu className="w-5 h-5 text-cyan-400" />}
          accent="cyan"
        />
        <KpiCard
          label="Best Matched-Service WAPE"
          value={fmtWape(bestExpBMetrics?.wape)}
          caption={`${MODEL_LABELS[bestExpBName] || bestExpBName} (MAE ${fmtNum(bestExpBMetrics?.mae)})`}
          provenance="Predicted"
          icon={<Award className="w-5 h-5 text-emerald-400" />}
          accent="emerald"
        />
        <KpiCard
          label="Schedule Feature Impact"
          value={wapeDelta != null ? `${(wapeDelta * 100).toFixed(2)}%` : '—'}
          caption="Absolute WAPE change in Experiment C"
          provenance="Scheduled"
          icon={<CheckCircle2 className="w-5 h-5 text-indigo-400" />}
          accent="indigo"
        />
        <KpiCard
          label="Structural Clusters"
          value={data.clustering_summary?.n_clusters ?? '—'}
          caption={`${data.productivity_summary?.n_routes_total ?? 125} routes profiled (KMeans)`}
          provenance="Observed"
          icon={<Layers className="w-5 h-5 text-amber-400" />}
          accent="amber"
        />
      </div>

      {/* Operational Release Delay Notice Banner */}
      <div className="bg-gradient-to-r from-cyan-950/40 via-slate-900 to-slate-900 border border-cyan-800/40 p-5 rounded-2xl flex items-start gap-3.5 shadow-md">
        <ShieldAlert className="w-5 h-5 text-cyan-400 flex-shrink-0 mt-0.5" />
        <div>
          <span className="text-xs uppercase font-bold tracking-wider text-cyan-400">
            {data.metadata?.release_delay_assumption || 'Retrospective Experiment Protocol'}
          </span>
          <p className="text-xs text-slate-300 mt-1 leading-relaxed">
            Lag exclusion flag:{' '}
            <code className="text-cyan-300">
              exclude_lag1={String(Boolean(data.metadata?.exclude_lag1))}
            </code>{' '}
            · Release delay days:{' '}
            <code className="text-cyan-300 tabular-nums">
              {data.metadata?.release_delay_days ?? 0}
            </code>{' '}
            · Generated:{' '}
            <span className="font-mono text-slate-400">
              {data.generated_at ? new Date(data.generated_at).toLocaleString() : '—'}
            </span>
          </p>
        </div>
      </div>

      {/* Experiment C: Controlled Aligned Comparison */}
      {ctrl && (
        <SurfaceCard
          title="Experiment C — Controlled Aligned Comparison"
          subtitle="Evaluates Demand-Only vs. Demand+Service over identical MATCHED_SERVICE_SPLIT dates to isolate the true marginal value of GTFS schedule features."
          icon={<Award className="w-5 h-5 text-indigo-400" />}
          provenance={['Predicted', 'Scheduled']}
          rightSlot={
            <span className="text-xs font-mono px-2.5 py-1 rounded-lg bg-indigo-500/10 text-indigo-300 border border-indigo-500/25 tabular-nums">
              {ctrl.demand_plus_service?.split_sizes?.test?.toLocaleString() ?? '—'} Test Rows
            </span>
          }
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-slate-300">
              <thead className="bg-slate-800/70 uppercase text-slate-400">
                <tr>
                  <th className="px-4 py-3">Feature Set</th>
                  <th className="px-4 py-3 text-right">Test Rows</th>
                  <th className="px-4 py-3 text-right">Random Forest WAPE</th>
                  <th className="px-4 py-3 text-right">XGBoost WAPE</th>
                  <th className="px-4 py-3 text-right">Ridge WAPE</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800 font-mono tabular-nums">
                <tr className="hover:bg-slate-800/30">
                  <td className="px-4 py-3.5 font-sans font-semibold text-slate-200">
                    Aligned Demand-Only (No GTFS)
                  </td>
                  <td className="px-4 py-3.5 text-right text-white">
                    {ctrl.demand_only_aligned?.split_sizes?.test?.toLocaleString() ?? '—'}
                  </td>
                  <td className="px-4 py-3.5 text-right text-rose-400 font-bold">
                    {fmtWape(ctrlDemandModels.random_forest?.test?.wape)}
                  </td>
                  <td className="px-4 py-3.5 text-right text-rose-400 font-bold">
                    {fmtWape(ctrlDemandModels.xgboost?.test?.wape)}
                  </td>
                  <td className="px-4 py-3.5 text-right text-slate-400">
                    {fmtWape(ctrlDemandModels.ridge_pooled?.test?.wape)}
                  </td>
                </tr>
                <tr className="bg-indigo-950/20 hover:bg-indigo-950/30">
                  <td className="px-4 py-3.5 font-sans font-bold text-cyan-300">
                    Demand + Matched GTFS Service
                  </td>
                  <td className="px-4 py-3.5 text-right text-white">
                    {ctrl.demand_plus_service?.split_sizes?.test?.toLocaleString() ?? '—'}
                  </td>
                  <td className="px-4 py-3.5 text-right text-emerald-400 font-bold">
                    {fmtWape(ctrlServiceModels.random_forest?.test?.wape)}
                  </td>
                  <td className="px-4 py-3.5 text-right text-emerald-400 font-bold">
                    {fmtWape(ctrlServiceModels.xgboost?.test?.wape)}
                  </td>
                  <td className="px-4 py-3.5 text-right text-slate-300">
                    {fmtWape(ctrlServiceModels.ridge_pooled?.test?.wape)}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          {wapeDelta != null && (
            <div className="mt-4 p-3.5 rounded-xl bg-emerald-950/25 border border-emerald-800/40 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs text-emerald-300 font-medium">
              <span className="flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-400 flex-shrink-0" />
                Empirical Schedule Feature Impact (Random Forest Test WAPE Delta):
              </span>
              <span className="font-mono font-bold text-sm bg-emerald-900/50 px-3 py-1 rounded-lg border border-emerald-700/70 tabular-nums self-start sm:self-auto">
                {(wapeDelta * 100).toFixed(2)}% WAPE
              </span>
            </div>
          )}
        </SurfaceCard>
      )}

      {/* Test WAPE Chart across Models */}
      {chartData.length > 0 && (
        <SurfaceCard
          title="Test WAPE Comparison Across Models"
          subtitle="Lower WAPE (%) indicates stronger boarding prediction accuracy relative to the 7-day lag baseline threshold."
          icon={<BarChart3 className="w-5 h-5 text-cyan-400" />}
          provenance="Predicted"
        >
          <div className="w-full h-[310px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData} margin={{ top: 18, right: 20, left: 0, bottom: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis
                  dataKey="model"
                  stroke="#64748b"
                  tick={{ fill: '#94a3b8', fontSize: 11 }}
                />
                <YAxis
                  stroke="#64748b"
                  tick={{ fill: '#94a3b8', fontSize: 11 }}
                  tickFormatter={(v) => `${v}%`}
                  label={{
                    value: 'Test WAPE (%)',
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
                  formatter={(val: number) => [`${val.toFixed(2)}%`, 'Test WAPE']}
                />
                <Legend verticalAlign="top" height={34} />
                {baselineLag7WapePct != null && (
                  <ReferenceLine
                    y={baselineLag7WapePct}
                    stroke="#f59e0b"
                    strokeDasharray="4 4"
                    label={{
                      value: `7-Day Lag Baseline (${baselineLag7WapePct}%)`,
                      position: 'insideTopRight',
                      fill: '#fbbf24',
                      fontSize: 10,
                    }}
                  />
                )}
                <Bar dataKey="demandOnly" name="Experiment A: Demand Only" fill="#38bdf8" radius={[6, 6, 0, 0]} />
                <Bar dataKey="matchedService" name="Experiment B: Demand + GTFS Service" fill="#10b981" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </SurfaceCard>
      )}

      {/* Experiment A vs Experiment B Tables */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-6">
        {renderExperimentTable(
          expA,
          'Experiment A — Demand Only (Full Timeline)',
          'bg-cyan-500/10 text-cyan-300 border-cyan-500/25',
          'Predicted'
        )}
        {renderExperimentTable(
          expB,
          'Experiment B — Demand + Matched Service',
          'bg-emerald-500/10 text-emerald-300 border-emerald-500/25',
          'Scheduled'
        )}
      </div>
    </div>
  );
};
