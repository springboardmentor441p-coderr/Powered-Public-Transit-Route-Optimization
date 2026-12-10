import { Router } from 'express';
import fs from 'fs';
import path from 'path';
import { env } from '../config/env.ts';
import rateLimit from 'express-rate-limit';
import { z } from 'zod';
import { requireAuth, type AuthRequest } from '../middleware/auth.ts';
import { HttpError } from '../middleware/errorHandler.ts';
import { store } from '../repositories/store.ts';
import { realtimeTransitService } from '../services/realtimeTransitService.ts';
import { realtimeScheduler } from '../services/realtimeScheduler.ts';
import { getLiveSettings } from '../services/liveSettings.ts';

export const realtimeRouter = Router();

const manualRefreshLimiter = rateLimit({
  windowMs: 60 * 1000,
  max: 12,
  standardHeaders: true,
  legacyHeaders: false,
  message: { error: 'Manual refresh rate limit exceeded. Wait a few seconds before retrying.' },
});

const corridorContextSchema = z.object({
  routeId: z.string().min(1),
  latitude: z.number().min(-90).max(90).optional(),
  longitude: z.number().min(-180).max(180).optional(),
});

realtimeRouter.get('/status', (_req, res) => {
  res.json(realtimeTransitService.getStatusOverview());
});

realtimeRouter.get('/feeds/health', (_req, res) => {
  res.json(realtimeTransitService.getFeedsHealth());
});

realtimeRouter.get('/telemetry', (_req, res) => {
  const status = realtimeTransitService.getStatusOverview();
  const liveFeaturePath = path.join(env.processedDir, 'live_hourly_features.csv');
  const latestByRoute = new Map<string, any>();
  if (fs.existsSync(liveFeaturePath)) {
    const lines = fs.readFileSync(liveFeaturePath, 'utf8').split(/\r?\n/).filter(Boolean);
    const headers = lines[0]?.split(',').map(v => v.replace(/^\"|\"$/g, '')) || [];
    for (const line of lines.slice(1)) {
      const values = line.match(/(\"(?:[^\"]|\"\")*\"|[^,]*)(,|$)/g)?.map(v => v.replace(/,$/, '').replace(/^\"|\"$/g, '').replace(/\"\"/g, '\"')) || [];
      const row = Object.fromEntries(headers.map((h, i) => [h, values[i] ?? '']));
      if (!row.route_id) continue;
      const prior = latestByRoute.get(row.route_id);
      if (!prior || String(row.timestamp) > String(prior.timestamp)) latestByRoute.set(row.route_id, {
        routeId: row.route_id, timestamp: row.timestamp,
        avgSpeedKmh: row.avg_speed_kmh === '' ? null : Number(row.avg_speed_kmh),
        segmentSpeedKmh: row.segment_speed_kmh === '' ? null : Number(row.segment_speed_kmh),
        speedSamples: Number(row.speed_sample_count || 0), segmentSpeedSamples: Number(row.segment_speed_sample_count || 0),
        estimatedHeadwaySeconds: row.headway_proxy_seconds === '' ? null : Number(row.headway_proxy_seconds),
        headwaySamples: Number(row.headway_sample_count || 0),
      });
    }
  }
  const settings = getLiveSettings();
  res.json({ source: settings.dataMode === 'archive' ? 'ARCHIVE_FALLBACK' : (status.enabled && status.updatedAt ? 'GTFS-REALTIME' : 'ARCHIVE_FALLBACK'), dataMode: settings.dataMode, updatedAt: status.updatedAt, provider: status.provider?.name || null, feeds: status.feeds, routes: status.routeSummaries, routeOperationalMetrics: [...latestByRoute.values()], vehicleCount: status.counts?.manhattanVehicles || 0, tripUpdateCount: status.counts?.manhattanTripUpdates || 0, activeAlertCount: status.counts?.manhattanActiveAlerts || 0 });
});

realtimeRouter.get('/vehicles', (req, res) => {
  const scope = req.query.scope === 'all' ? 'all' : 'manhattan';
  const routeId = req.query.routeId ? String(req.query.routeId) : undefined;
  const freshness = req.query.freshness ? String(req.query.freshness) : undefined;
  const search = req.query.search ? String(req.query.search) : undefined;
  const limit = req.query.limit ? Number(req.query.limit) : 250;

  res.json(
    realtimeTransitService.getVehicles({
      routeId,
      scope,
      freshness,
      search,
      limit: Number.isFinite(limit) ? limit : 250,
    })
  );
});

realtimeRouter.get('/vehicles/:vehicleId', (req, res, next) => {
  try {
    const vehicleId = decodeURIComponent(req.params.vehicleId);
    const detail = realtimeTransitService.getVehicleDetail(vehicleId);
    if (!detail) {
      throw new HttpError(404, `Live vehicle '${vehicleId}' not found in current feed snapshot.`);
    }
    res.json(detail);
  } catch (err) {
    next(err);
  }
});

realtimeRouter.get('/trip-updates', (req, res) => {
  const scope = req.query.scope === 'all' ? 'all' : 'manhattan';
  const routeId = req.query.routeId ? String(req.query.routeId) : undefined;
  const delaySeverity = req.query.delaySeverity ? String(req.query.delaySeverity) : undefined;
  const limit = req.query.limit ? Number(req.query.limit) : 150;

  res.json(
    realtimeTransitService.getTripUpdates({
      routeId,
      scope,
      delaySeverity,
      limit: Number.isFinite(limit) ? limit : 150,
    })
  );
});

realtimeRouter.get('/delays', (req, res) => {
  const scope = req.query.scope === 'all' ? 'all' : 'manhattan';
  const routeId = req.query.routeId ? String(req.query.routeId) : undefined;
  res.json(realtimeTransitService.getDelaysSummary({ routeId, scope }));
});

realtimeRouter.get('/alerts', (req, res) => {
  const scope = req.query.scope === 'all' ? 'all' : 'manhattan';
  const routeId = req.query.routeId ? String(req.query.routeId) : undefined;
  const activeOnly = req.query.activeOnly !== 'false';
  const effect = req.query.effect ? String(req.query.effect) : undefined;
  const limit = req.query.limit ? Number(req.query.limit) : 100;

  res.json(
    realtimeTransitService.getAlerts({
      routeId,
      scope,
      activeOnly,
      effect,
      limit: Number.isFinite(limit) ? limit : 100,
    })
  );
});

realtimeRouter.get('/routes/:routeId/vehicles', (req, res) => {
  const routeId = decodeURIComponent(req.params.routeId);
  const limit = req.query.limit ? Number(req.query.limit) : 200;
  res.json(
    realtimeTransitService.getVehicles({
      routeId,
      scope: 'all',
      limit: Number.isFinite(limit) ? limit : 200,
    })
  );
});

realtimeRouter.get('/routes/:routeId/alerts', (req, res) => {
  const routeId = decodeURIComponent(req.params.routeId);
  const activeOnly = req.query.activeOnly !== 'false';
  res.json(
    realtimeTransitService.getAlerts({
      routeId,
      scope: 'all',
      activeOnly,
    })
  );
});

realtimeRouter.get('/routes/:routeId/unified', async (req, res, next) => {
  try {
    const routeId = decodeURIComponent(req.params.routeId);
    const unified = await realtimeTransitService.getUnifiedRouteView(routeId);
    if (!unified) {
      throw new HttpError(404, `Route '${routeId}' not found in processed GTFS network.`);
    }
    res.json(unified);
  } catch (err) {
    next(err);
  }
});

realtimeRouter.get('/stream', (req, res) => {
  res.setHeader('Content-Type', 'text/event-stream');
  res.setHeader('Cache-Control', 'no-cache, no-transform');
  res.setHeader('Connection', 'keep-alive');
  res.setHeader('X-Accel-Buffering', 'no');
  if (typeof res.flushHeaders === 'function') {
    res.flushHeaders();
  }

  const sendEvent = (event: string, payload: unknown) => {
    try {
      res.write(`event: ${event}\n`);
      res.write(`data: ${JSON.stringify(payload)}\n\n`);
    } catch {
      // Ignore write error on closing socket
    }
  };

  sendEvent('snapshot', realtimeTransitService.getStatusOverview());

  const onSnapshot = (overview: unknown) => {
    sendEvent('snapshot', overview);
  };
  realtimeTransitService.on('snapshot', onSnapshot);

  const heartbeat = setInterval(() => {
    try {
      res.write(`: heartbeat ${Date.now()}\n\n`);
    } catch {
      // Ignore
    }
  }, 20_000);

  req.on('close', () => {
    clearInterval(heartbeat);
    realtimeTransitService.off('snapshot', onSnapshot);
  });
});

realtimeRouter.post(
  '/refresh',
  requireAuth,
  manualRefreshLimiter,
  async (req: AuthRequest, res, next) => {
    try {
      // Explicitly disallow arbitrary external URL injection
      if (
        req.body &&
        ('url' in req.body ||
          'feedUrl' in req.body ||
          'vehiclePositionsUrl' in req.body ||
          'tripUpdatesUrl' in req.body ||
          'alertsUrl' in req.body)
      ) {
        throw new HttpError(
          400,
          'Custom feed URLs are not permitted on manual refresh. Only configured official provider endpoints are queried.'
        );
      }

      const outcome = await realtimeScheduler.triggerManualRefresh();
      store.appendAuditLog({
        actorId: req.user?.id || 'unknown',
        action: 'REALTIME_MANUAL_REFRESH',
        target: realtimeTransitService.getProvider().id,
        metadata: { anySuccess: outcome.anySuccess },
      });

      res.json({
        triggered: outcome.triggered,
        anySuccess: outcome.anySuccess,
        status: realtimeTransitService.getStatusOverview(),
      });
    } catch (err) {
      next(err);
    }
  }
);

realtimeRouter.post('/corridor-context', async (req, res, next) => {
  try {
    const parsed = corridorContextSchema.safeParse(req.body);
    if (!parsed.success) {
      throw new HttpError(400, 'Invalid corridor context request.', parsed.error.flatten());
    }
    const result = await realtimeTransitService.getCorridorMapsContext(parsed.data);
    res.json(result);
  } catch (err) {
    next(err);
  }
});
