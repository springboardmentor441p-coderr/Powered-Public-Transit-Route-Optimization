import { Router } from 'express';
import { z } from 'zod';
import { recordLiveForecast, recordLiveRidership, getLiveModelMetrics } from '../services/liveModelMetrics.ts';
import { AuthRequest, requireAuth } from '../middleware/auth.ts';
import { store } from '../repositories/store.ts';
import { runPythonPipeline } from '../services/pythonBridge.ts';
import { forecastSchema } from '../validators/schemas.ts';

export const mlRouter = Router();

const liveRidershipSchema = z.object({ routeId: z.string().min(1).max(128), timestamp: z.string().datetime({ offset: true }), actualRidership: z.number().finite().min(0), source: z.string().max(160).optional() });

mlRouter.get('/live-evaluation', (_req, res) => res.json(getLiveModelMetrics()));

// Accept actual route-hour boarding counts from an authorized passenger-count provider.
mlRouter.post('/live-observations', requireAuth, (req: AuthRequest, res, next) => {
  try { const row = liveRidershipSchema.parse(req.body); recordLiveRidership(row.routeId, row.timestamp, row.actualRidership, row.source); res.status(201).json({ recorded: true, metrics: getLiveModelMetrics() }); } catch (err) { next(err); }
});

mlRouter.post('/train', requireAuth, async (req: AuthRequest, res, next) => {
  try {
    const quality = store.getQualityReport();
    const version = quality?.dataset_version || 'active';
    const result = await runPythonPipeline<any>([
      'train',
      '--base-dir',
      '.',
      '--version',
      version,
    ]);
    store.appendAuditLog({
      actorId: req.user!.id,
      action: 'ML_TRAIN',
      target: result.data.model_version,
      metadata: result.data,
    });
    res.json({
      message: 'Chronological model training and evaluation completed.',
      result: result.data,
      evaluation: store.getEvaluationReport(),
    });
  } catch (err) {
    next(err);
  }
});

mlRouter.post('/refresh-live', requireAuth, async (req: AuthRequest, res, next) => {
  try {
    const result = await runPythonPipeline<any>(['live_refresh', '--base-dir', '.']);
    store.appendAuditLog({ actorId: req.user!.id, action: 'ML_LIVE_REFRESH', target: 'GTFS-REALTIME', metadata: result.data });
    res.json({ message: 'Live operational feature refresh completed.', result: result.data });
  } catch (err) { next(err); }
});

mlRouter.get('/models', (_req, res) => {
  const evalRep = store.getEvaluationReport();
  const clusterRep = store.getClusterReport();
  const features = store.getFeatureDefinitions();
  res.json({
    forecasting: evalRep
      ? {
          trained: true,
          modelVersion: evalRep.model_version,
          datasetVersion: evalRep.dataset_version,
          trainedAt: evalRep.trained_at,
          selectedModel: evalRep.selected_model,
          selectionCriterion: evalRep.selection_criterion,
          splitWindows: evalRep.split_windows,
          selectedTestMetrics: evalRep.selected_test_metrics,
        }
      : { trained: false },
    clustering: clusterRep
      ? {
          supported: clusterRep.supported,
          algorithm: clusterRep.algorithm,
          selectedK: clusterRep.selected_k,
          silhouetteScore: clusterRep.silhouette_score,
        }
      : { supported: false },
    features,
  });
});

mlRouter.get('/evaluation', (_req, res) => {
  const evalRep = store.getEvaluationReport();
  if (!evalRep) {
    return res.status(404).json({
      error: 'No model evaluation report exists yet. Train forecasting models first.',
    });
  }
  res.json(evalRep);
});

mlRouter.post('/forecast', async (req, res, next) => {
  try {
    const body = forecastSchema.parse(req.body);
    const args = [
      'forecast',
      '--base-dir',
      '.',
      '--route-id',
      body.routeId,
      '--horizon',
      String(body.horizonHours),
    ];
    args.push('--issue-time', body.issueTime || new Date().toISOString());
    const result = await runPythonPipeline<any>(args);
    if (body.issueTime && body.issueTime !== 'latest' && result.data?.forecasts) recordLiveForecast(body.routeId, result.data.forecasts);
    res.json(result.data);
  } catch (err) {
    next(err);
  }
});

mlRouter.get('/clusters', (_req, res) => {
  const clusterRep = store.getClusterReport();
  if (!clusterRep) {
    return res.status(404).json({ error: 'Cluster report not generated yet.' });
  }
  res.json(clusterRep);
});

mlRouter.get('/review-priorities', (req, res) => {
  const intel = store.getIntelligenceReport();
  if (!intel) {
    return res.status(404).json({ error: 'Route intelligence report not available.' });
  }
  if (Array.isArray(intel.live_route_metrics)) {
    const network = store.getNetwork();
    const routeMap = new Map((network?.routes || []).map((r: any) => [r.id, r]));
    const ranked = intel.live_route_metrics.map((m: any, index: number) => {
      const route: any = routeMap.get(m.route_id) || {};
      return { rank: index + 1, route_id: m.route_id, route_short_name: route.route_short_name || m.route_id, route_long_name: route.route_long_name || '', peer_group: 'Live operational telemetry', value: Math.round(((m.avg_delay_seconds || 0) + (m.active_alerts_avg || 0) * 60) * 10) / 10, coverage_pct: 100, eligible_observations: null, ranking_reason: `Live average delay: ${m.avg_delay_seconds ?? 'N/A'} seconds; active alerts average: ${m.active_alerts_avg ?? 0}`, contributing_factors: [`Vehicles avg: ${m.active_vehicles_avg ?? 0}`, `Alerts avg: ${m.active_alerts_avg ?? 0}`], peak_hours: [] };
    });
    return res.json({ observationPeriod: intel.observation_period, methodologyNote: intel.methodology_note, availableIndicators: [{ key: 'live_operational_priority', name: 'Live Operational Priority' }], selectedIndicator: 'live_operational_priority', ranking: { indicator: { name: 'Live Operational Priority', formula: 'Average delay seconds + 60 × active alert average' }, ranked, unranked: [], eligible_count: ranked.length, unranked_count: 0 }, source: intel.source, generatedAt: intel.generated_at });
  }
  const requested = String(req.query.indicator || '');
  const defaultKey = intel.rankings_by_indicator?.composite_priority
    ? 'composite_priority'
    : 'demand_per_trip';
  const indicator = requested || defaultKey;
  const selected = intel.rankings_by_indicator?.[indicator];
  res.json({
    observationPeriod: intel.observation_period,
    methodologyNote: intel.methodology_note,
    availableIndicators: Object.entries(intel.rankings_by_indicator || {}).map(
      ([key, val]: [string, any]) => ({
        key,
        name: val.indicator?.name,
        formula: val.indicator?.formula,
      })
    ),
    selectedIndicator: selected ? indicator : defaultKey,
    ranking: selected || intel.rankings_by_indicator?.[defaultKey] || null,
  });
});
