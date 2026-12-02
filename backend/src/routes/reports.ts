import { Router } from 'express';
import { store } from '../repositories/store.ts';
import { sanitizeScenario } from '../services/transitService.ts';

export const reportsRouter = Router();

reportsRouter.get('/summary', (_req, res) => {
  const quality = store.getQualityReport();
  const eda = store.getEdaReport();
  const intel = store.getIntelligenceReport();
  const cluster = store.getClusterReport();
  const manifest = store.getSourceManifest();

  res.json({
    generatedAt: new Date().toISOString(),
    datasetVersion: quality?.dataset_version || null,
    capabilityLevel: quality?.capability_level || 'uninitialized',
    sourceManifest: manifest,
    datasetSummary: eda?.dataset_summary || null,
    qualitySummary: quality,
    topReviewPriorities:
      intel?.rankings_by_indicator?.composite_priority?.ranked?.slice(0, 10) ||
      intel?.rankings_by_indicator?.demand_per_trip?.ranked?.slice(0, 10) ||
      [],
    clusterSummary: cluster
      ? {
          selectedK: cluster.selected_k,
          silhouetteScore: cluster.silhouette_score,
          clusters: cluster.clusters,
        }
      : null,
  });
});

reportsRouter.get('/model', (_req, res) => {
  const evalRep = store.getEvaluationReport();
  const features = store.getFeatureDefinitions();
  if (!evalRep) {
    return res.status(404).json({ error: 'Model evaluation report not available.' });
  }
  res.json({
    generatedAt: new Date().toISOString(),
    evaluation: evalRep,
    features,
  });
});

reportsRouter.get('/scenarios', (_req, res) => {
  const scenarios = store.getScenarios().map((s) => sanitizeScenario(s));
  res.json({
    generatedAt: new Date().toISOString(),
    totalScenarios: scenarios.length,
    scenarios,
  });
});
