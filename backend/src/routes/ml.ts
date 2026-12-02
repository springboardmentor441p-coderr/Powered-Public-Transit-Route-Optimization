import { Router } from 'express';
import { AuthRequest, requireAuth } from '../middleware/auth.ts';
import { store } from '../repositories/store.ts';
import { runPythonPipeline } from '../services/pythonBridge.ts';
import { forecastSchema } from '../validators/schemas.ts';

export const mlRouter = Router();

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
    if (body.issueTime) {
      args.push('--issue-time', body.issueTime);
    }
    const result = await runPythonPipeline<any>(args);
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
