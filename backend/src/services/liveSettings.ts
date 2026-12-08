import fs from 'fs';
import path from 'path';
import { env } from '../config/env.ts';
import { realtimeScheduler } from './realtimeScheduler.ts';

export type LiveDataMode = 'auto' | 'live' | 'archive';
export interface LiveSettings { pollingIntervalSeconds: number; mlRefreshIntervalMinutes: number; dataMode: LiveDataMode; }
const settingsPath = path.join(env.dbDir, 'live_settings.json');
const defaults: LiveSettings = { pollingIntervalSeconds: env.gtfsRt.refreshIntervalSeconds, mlRefreshIntervalMinutes: env.gtfsRt.mlRefreshIntervalMinutes, dataMode: 'auto' };
export function getLiveSettings(): LiveSettings {
  try { return { ...defaults, ...JSON.parse(fs.readFileSync(settingsPath, 'utf8')) }; } catch { return { ...defaults }; }
}
export function updateLiveSettings(patch: Partial<LiveSettings>): LiveSettings {
  const current = getLiveSettings();
  const next: LiveSettings = { ...current, ...patch };
  fs.mkdirSync(env.dbDir, { recursive: true });
  fs.writeFileSync(settingsPath, JSON.stringify(next, null, 2));
  env.gtfsRt.refreshIntervalSeconds = next.pollingIntervalSeconds;
  env.gtfsRt.mlRefreshIntervalMinutes = next.mlRefreshIntervalMinutes;
  env.gtfsRt.enabled = next.dataMode !== 'archive';
  if (env.gtfsRt.enabled) { realtimeScheduler.start(); realtimeScheduler.reconfigure(); } else realtimeScheduler.stop();
  return next;
}

export function applyPersistedLiveSettings(): LiveSettings {
  const settings = getLiveSettings();
  env.gtfsRt.refreshIntervalSeconds = settings.pollingIntervalSeconds;
  env.gtfsRt.mlRefreshIntervalMinutes = settings.mlRefreshIntervalMinutes;
  env.gtfsRt.enabled = settings.dataMode !== 'archive';
  return settings;
}
