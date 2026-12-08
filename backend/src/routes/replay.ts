import fs from 'fs';
import path from 'path';
import { env } from '../config/env.ts';
import { Router } from 'express';
import { AuthRequest, optionalAuth, requireAuth } from '../middleware/auth.ts';
import { HttpError } from '../middleware/errorHandler.ts';
import { store } from '../repositories/store.ts';
import {
  advanceReplaySession,
  createReplaySession,
  resetReplaySession,
} from '../services/transitService.ts';
import { replayCreateSchema, replaySpeedSchema } from '../validators/schemas.ts';

export const replayRouter = Router();

replayRouter.get('/live-snapshots', (_req, res) => {
  const file = path.join(env.dbDir, 'replay_snapshots.json');
  const snapshots = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : [];
  res.json({ source: 'GTFS-REALTIME', count: snapshots.length, snapshots: snapshots.slice(-500) });
});

replayRouter.get('/sessions', optionalAuth, (_req, res) => {
  const sessions = store.getReplaySessions().map((s) => ({
    id: s.id,
    routeId: s.routeId,
    routeShortName: s.routeShortName,
    status: s.status,
    speed: s.speed,
    currentIndex: s.currentIndex,
    totalSteps: s.totalSteps,
    currentTime: s.currentTime,
    startTime: s.startTime,
    endTime: s.endTime,
    scenarioReference: s.scenarioReference || null,
    revealedMetrics: s.revealedMetrics || null,
    updatedAt: s.updatedAt,
  }));
  res.json({ sessions });
});

replayRouter.post('/sessions', requireAuth, async (req: AuthRequest, res, next) => {
  try {
    const body = replayCreateSchema.parse(req.body);
    const session = await createReplaySession(
      body.routeId,
      req.user!.id,
      body.speed,
      body.startIndex,
      {
        startTime: body.startTime,
        windowHours: body.windowHours,
        scenarioId: body.scenarioId,
      }
    );
    store.appendAuditLog({
      actorId: req.user!.id,
      action: 'REPLAY_SESSION_CREATED',
      target: session.id,
    });
    res.status(201).json({ session });
  } catch (err) {
    next(err);
  }
});

replayRouter.get('/sessions/:id', (req, res, next) => {
  try {
    const session = store.getReplaySessions().find((s) => s.id === req.params.id);
    if (!session) throw new HttpError(404, 'Replay session not found.');
    res.json({ session });
  } catch (err) {
    next(err);
  }
});

replayRouter.post('/sessions/:id/play', requireAuth, (req: AuthRequest, res, next) => {
  try {
    const body = req.body?.speed ? replaySpeedSchema.parse(req.body) : null;
    const all = store.getReplaySessions();
    const idx = all.findIndex((s) => s.id === req.params.id);
    if (idx === -1) throw new HttpError(404, 'Replay session not found.');
    if (all[idx].ownerId !== req.user!.id && all[idx].ownerId !== 'public') {
      throw new HttpError(403, 'Not authorized to control this replay session.');
    }
    if (all[idx].currentIndex < all[idx].totalSteps - 1) {
      all[idx].status = 'playing';
    }
    if (body) all[idx].speed = body.speed;
    all[idx].updatedAt = new Date().toISOString();
    store.saveReplaySessions(all);
    res.json({ session: all[idx] });
  } catch (err) {
    next(err);
  }
});

replayRouter.post('/sessions/:id/pause', requireAuth, (req: AuthRequest, res, next) => {
  try {
    const all = store.getReplaySessions();
    const idx = all.findIndex((s) => s.id === req.params.id);
    if (idx === -1) throw new HttpError(404, 'Replay session not found.');
    if (all[idx].ownerId !== req.user!.id && all[idx].ownerId !== 'public') {
      throw new HttpError(403, 'Not authorized to control this replay session.');
    }
    all[idx].status = 'paused';
    all[idx].updatedAt = new Date().toISOString();
    store.saveReplaySessions(all);
    res.json({ session: all[idx] });
  } catch (err) {
    next(err);
  }
});

replayRouter.post('/sessions/:id/advance', requireAuth, (req: AuthRequest, res, next) => {
  try {
    const session = advanceReplaySession(req.params.id, req.user!.id);
    res.json({ session });
  } catch (err) {
    next(err);
  }
});

replayRouter.post('/sessions/:id/reset', requireAuth, (req: AuthRequest, res, next) => {
  try {
    const session = resetReplaySession(req.params.id, req.user!.id);
    res.json({ session });
  } catch (err) {
    next(err);
  }
});
