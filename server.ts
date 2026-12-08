import 'dotenv/config';
import express from 'express';
import fs from 'fs';
import path from 'path';
import { createServer as createViteServer } from 'vite';
import { createApp } from './backend/src/app.ts';
import { env } from './backend/src/config/env.ts';
import { realtimeScheduler } from './backend/src/services/realtimeScheduler.ts';
import { applyPersistedLiveSettings } from './backend/src/services/liveSettings.ts';

async function bootstrap() {
  applyPersistedLiveSettings();
  const app = createApp();

  if (env.nodeEnv !== 'production') {
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  } else {
    const distDir = path.resolve(env.rootDir, 'dist');
    app.use(express.static(distDir));
    app.get('*', (_req, res) => {
      const indexHtml = path.join(distDir, 'index.html');
      if (fs.existsSync(indexHtml)) {
        res.sendFile(indexHtml);
      } else {
        res.status(404).send('Frontend build not found. Run npm run build.');
      }
    });
  }

  const server = app.listen(env.port, '0.0.0.0', () => {
    console.log(`RouteRanker server listening on http://0.0.0.0:${env.port}`);
    realtimeScheduler.start();
  });

  const shutdown = () => {
    realtimeScheduler.stop();
    server.close(() => {
      process.exit(0);
    });
  };

  process.on('SIGINT', shutdown);
  process.on('SIGTERM', shutdown);
}

bootstrap().catch((err) => {
  console.error('Failed to start RouteRanker server:', err);
  process.exit(1);
});
