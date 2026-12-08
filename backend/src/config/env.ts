import crypto from 'crypto';
import fs from 'fs';
import path from 'path';

const rootDir = process.cwd();
const venvPython = path.resolve(rootDir, '.venv', 'bin', 'python');

// Runtime-generated ephemeral JWT fallback if JWT_SECRET is not provided
const fallbackJwtSecret = crypto.randomBytes(32).toString('hex');

export const env = {
  port: Number(process.env.PORT || 3000),
  nodeEnv: process.env.NODE_ENV || 'development',
  jwtSecret: process.env.JWT_SECRET && process.env.JWT_SECRET !== 'CHANGE_ME_LOCAL_DEV_SECRET'
    ? process.env.JWT_SECRET
    : fallbackJwtSecret,
  pythonBin: fs.existsSync(venvPython) ? venvPython : (process.env.PYTHON_BIN || 'python3'),
  corsOrigin: process.env.CORS_ORIGIN || '',
  rootDir,
  rawDir: path.resolve(rootDir, 'data', 'raw'),
  uploadDir: path.resolve(rootDir, 'data', 'raw', 'uploads'),
  processedDir: path.resolve(rootDir, 'data', 'processed'),
  dbDir: process.env.ROUTERANKER_DB_DIR
    ? path.resolve(process.env.ROUTERANKER_DB_DIR)
    : path.resolve(rootDir, 'data', 'db'),
  artifactsDir: path.resolve(rootDir, 'ml', 'artifacts'),
  pipelineScript: path.resolve(rootDir, 'ml', 'pipeline.py'),
  gtfsRt: {
    enabled: process.env.GTFS_RT_ENABLED !== 'false',
    schedulerEnabled: process.env.GTFS_RT_SCHEDULER_ENABLED !== 'false',
    provider: (process.env.GTFS_RT_PROVIDER || 'mta').toLowerCase(),
    apiKey: process.env.GTFS_RT_API_KEY || '',
    vehiclePositionsUrl:
      process.env.GTFS_RT_VEHICLE_POSITIONS_URL ||
      'https://gtfsrt.prod.obanyc.com/vehiclePositions',
    tripUpdatesUrl:
      process.env.GTFS_RT_TRIP_UPDATES_URL ||
      'https://gtfsrt.prod.obanyc.com/tripUpdates',
    alertsUrl:
      process.env.GTFS_RT_ALERTS_URL ||
      'https://api-endpoint.mta.info/Dataservice/mtagtfsfeeds/camsys%2Fbus-alerts',
    refreshIntervalSeconds: Math.max(
      15,
      Math.min(3600, Number(process.env.GTFS_RT_REFRESH_INTERVAL_SECONDS || 30))
    ),
    requestTimeoutMs: Math.max(
      2000,
      Math.min(30000, Number(process.env.GTFS_RT_REQUEST_TIMEOUT_MS || 12000))
    ),
    delayedAfterSeconds: Math.max(
      15,
      Number(process.env.GTFS_RT_DELAYED_AFTER_SECONDS || 90)
    ),
    maxStaleSeconds: Math.max(
      60,
      Number(process.env.GTFS_RT_MAX_STALE_SECONDS || 300)
    ),
    mlRefreshIntervalMinutes: Math.max(1, Math.min(1440, Number(process.env.GTFS_RT_ML_REFRESH_INTERVAL_MINUTES || 5))),
    retentionMinutes: Math.max(
      5,
      Math.min(1440, Number(process.env.GTFS_RT_RETENTION_MINUTES || 60))
    ),
  },
};

for (const dir of [env.rawDir, env.uploadDir, env.processedDir, env.dbDir, env.artifactsDir]) {
  fs.mkdirSync(dir, { recursive: true });
}
