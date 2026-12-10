import { Router } from 'express';
import { AuthRequest, optionalAuth, requireAuth } from '../middleware/auth.ts';
import { HttpError } from '../middleware/errorHandler.ts';
import { store } from '../repositories/store.ts';
import { calculateScenarioMetrics, compareRoutes, sanitizeScenario } from '../services/transitService.ts';
import { routeComparisonSchema, scenarioCreateSchema } from '../validators/schemas.ts';
import { realtimeTransitService } from '../services/realtimeTransitService.ts';

export const optimizationRouter = Router();

optimizationRouter.get('/live-baseline', (req, res) => {
  const routeId = String(req.query.routeId || '');
  const status = realtimeTransitService.getStatusOverview();
  const summary = (status.routeSummaries || []).find((r: any) => r.routeId === routeId || r.rawRouteId === routeId) || null;
  res.json({ dataMode: status.enabled && status.updatedAt ? 'GTFS-REALTIME' : 'ARCHIVE_FALLBACK', updatedAt: status.updatedAt, route: summary, baseline: summary ? { activeVehicles: summary.activeVehiclesCount, averageDelaySeconds: summary.avgDelaySeconds, onTimePct: summary.onTimePct, activeAlerts: summary.activeAlertsCount } : null });
});

optimizationRouter.get('/scenarios', optionalAuth, (_req: AuthRequest, res) => {
  const scenarios = store.getScenarios().map((s) => sanitizeScenario(s));
  res.json({ scenarios });
});

optimizationRouter.get('/scenarios/:id', (req, res, next) => {
  try {
    const scenario = store.getScenarios().find((s) => s.id === req.params.id);
    if (!scenario) {
      throw new HttpError(404, 'Scenario not found.');
    }
    res.json({ scenario: sanitizeScenario(scenario) });
  } catch (err) {
    next(err);
  }
});

optimizationRouter.post('/scenarios', requireAuth, (req: AuthRequest, res, next) => {
  try {
    const body = scenarioCreateSchema.parse(req.body);
    const scenario = calculateScenarioMetrics(body, req.user!.id);
    const all = store.getScenarios();
    all.unshift(scenario);
    store.saveScenarios(all.slice(0, 100));

    store.appendAuditLog({
      actorId: req.user!.id,
      action: 'SCENARIO_CREATED',
      target: scenario.id,
      metadata: { routeId: scenario.routeId, name: scenario.name },
    });

    res.status(201).json({ scenario: sanitizeScenario(scenario) });
  } catch (err) {
    next(err);
  }
});

optimizationRouter.delete('/scenarios/:id', requireAuth, (req: AuthRequest, res, next) => {
  try {
    const all = store.getScenarios();
    const target = all.find((s) => s.id === req.params.id);
    if (!target) {
      throw new HttpError(404, 'Scenario not found.');
    }
    if (target.ownerId !== req.user!.id && req.user!.role !== 'admin') {
      throw new HttpError(403, 'Not authorized to delete another planner’s scenario.');
    }
    store.saveScenarios(all.filter((s) => s.id !== req.params.id));
    store.appendAuditLog({
      actorId: req.user!.id,
      action: 'SCENARIO_DELETED',
      target: target.id,
      metadata: { routeId: target.routeId, name: target.name },
    });
    res.json({ deleted: true, id: target.id });
  } catch (err) {
    next(err);
  }
});

optimizationRouter.post('/compare', (req, res, next) => {
  try {
    const body = routeComparisonSchema.parse(req.body);
    res.json(compareRoutes(body.routeIds));
  } catch (err) {
    next(err);
  }
});
