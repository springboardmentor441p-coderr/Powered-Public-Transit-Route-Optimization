import cors from 'cors';
import express from 'express';
import rateLimit from 'express-rate-limit';
import { env } from './config/env.ts';
import { errorHandler } from './middleware/errorHandler.ts';
import { analyticsRouter } from './routes/analytics.ts';
import { authRouter } from './routes/auth.ts';
import { dataRouter } from './routes/data.ts';
import { mlRouter } from './routes/ml.ts';
import { networkRouter, routesRouter, stopsRouter } from './routes/network.ts';
import { optimizationRouter } from './routes/optimization.ts';
import { realtimeRouter } from './routes/realtime.ts';
import { replayRouter } from './routes/replay.ts';
import { reportsRouter } from './routes/reports.ts';

export function createApp() {
  const app = express();
  app.set('trust proxy', 1);

  const allowedOrigins = new Set(
    [
      'http://localhost:3000',
      'http://127.0.0.1:3000',
      env.corsOrigin,
      process.env.APP_URL || '',
    ].filter(Boolean)
  );

  app.use(
    cors({
      origin(origin, callback) {
        if (!origin || allowedOrigins.has(origin) || origin.endsWith('.run.app')) {
          callback(null, true);
        } else {
          callback(new Error('Origin not allowed by CORS policy'));
        }
      },
      credentials: true,
    })
  );

  app.use(express.json({ limit: '5mb' }));
  app.use(express.urlencoded({ extended: true }));

  const apiLimiter = rateLimit({
    windowMs: 60 * 1000,
    max: 300,
    standardHeaders: true,
    legacyHeaders: false,
  });
  app.use('/api', apiLimiter);

  app.get('/api/health', (_req, res) => {
    res.json({ status: 'ok', service: 'RouteRanker API' });
  });

  app.use('/api/auth', authRouter);
  app.use('/api/data', dataRouter);
  app.use('/api/network', networkRouter);
  app.use('/api/routes', routesRouter);
  app.use('/api/stops', stopsRouter);
  app.use('/api/analytics', analyticsRouter);
  app.use('/api/ml', mlRouter);
  app.use('/api/optimization', optimizationRouter);
  app.use('/api/realtime', realtimeRouter);
  app.use('/api/replay', replayRouter);
  app.use('/api/reports', reportsRouter);

  app.use('/api', (_req, res) => {
    res.status(404).json({ error: 'API endpoint not found.' });
  });

  app.use(errorHandler);
  return app;
}
