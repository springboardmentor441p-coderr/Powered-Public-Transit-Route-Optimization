import fs from 'fs';
import path from 'path';
import { env } from '../config/env.ts';

export interface StoredUser {
  id: string;
  email: string;
  displayName: string;
  passwordHash: string;
  role: 'planner' | 'analyst' | 'admin';
  createdAt: string;
}

export interface StoredScenario {
  id: string;
  ownerId: string;
  ownerEmail?: string;
  name: string;
  agencyId: string;
  routeId: string;
  routeShortName: string;
  baselineDate: string;
  baselineDemand: number;
  scheduledTrips: number;
  avgTripDurationMinutes: number;
  proposedTrips: number;
  hypotheticalDemandChangePct: number;
  scenarioDemand: number;
  baselineServiceHours: number;
  scenarioServiceHours: number;
  baselineRidesPerTrip: number;
  scenarioRidesPerTrip: number;
  baselineRidesPerHour: number;
  scenarioRidesPerHour: number;
  baselineHeadwayMin?: number | null;
  scenarioHeadwayMin?: number | null;
  headwayDeltaMin?: number | null;
  constraintWarnings?: string[];
  deltas: {
    tripsDiff: number;
    tripsPct: number;
    serviceHoursDiff: number;
    serviceHoursPct: number;
    ridesPerTripDiff: number;
    ridesPerTripPct: number;
    ridesPerHourDiff: number;
    ridesPerHourPct: number;
  };
  category: 'SCENARIO';
  dataSource: string;
  datasetVersion: string;
  assumptions: string;
  createdAt: string;
}

export interface ReplayStepRecord {
  index: number;
  timestamp: string;
  observedRidership: number | null;
  transfers: number | null;
  predictedRidership: number | null;
  scenarioRidership?: number | null;
  forecastIssuedAt: string | null;
  revealed: boolean;
  category: 'OBSERVED' | 'PREDICTED';
}

export interface StoredReplaySession {
  id: string;
  ownerId: string;
  routeId: string;
  routeShortName: string;
  datasetVersion: string;
  modelVersion: string;
  status: 'paused' | 'playing' | 'completed';
  speed: number;
  currentIndex: number;
  totalSteps: number;
  currentTime: string;
  startTime: string;
  endTime: string;
  scenarioReference?: {
    scenarioId: string;
    scenarioName: string;
    tripScaleFactor: number;
    demandScaleFactor: number;
    category: 'SCENARIO';
  } | null;
  revealedMetrics?: {
    nEvaluated: number;
    mae: number | null;
    wape: number | null;
  };
  steps: ReplayStepRecord[];
  createdAt: string;
  updatedAt: string;
}

export interface DatasetVersionRecord {
  version: string;
  createdAt: string;
  capabilityLevel: string;
  routesCount: number;
  stopsCount: number;
  observationsCount: number;
  gtfsFile?: string;
  ridershipFile?: string;
  sourceUrl?: string;
}

export interface AuditLogRecord {
  id: string;
  actorId: string;
  action: string;
  target: string;
  timestamp: string;
  metadata?: Record<string, unknown>;
}

interface JsonCacheEntry<T> {
  mtimeMs: number;
  data: T;
}

const jsonCache = new Map<string, JsonCacheEntry<unknown>>();

function readJsonCached<T>(filePath: string): T | null {
  if (!fs.existsSync(filePath)) return null;
  const stat = fs.statSync(filePath);
  const cached = jsonCache.get(filePath);
  if (cached && cached.mtimeMs === stat.mtimeMs) {
    return cached.data as T;
  }
  const raw = fs.readFileSync(filePath, 'utf-8');
  const parsed = JSON.parse(raw) as T;
  jsonCache.set(filePath, { mtimeMs: stat.mtimeMs, data: parsed });
  return parsed;
}

function readDbArray<T>(filename: string): T[] {
  const full = path.join(env.dbDir, filename);
  if (!fs.existsSync(full)) return [];
  try {
    return JSON.parse(fs.readFileSync(full, 'utf-8')) as T[];
  } catch {
    return [];
  }
}

function writeDbArray<T>(filename: string, items: T[]): void {
  const full = path.join(env.dbDir, filename);
  const tmp = `${full}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(items, null, 2), 'utf-8');
  fs.renameSync(tmp, full);
}

export interface ObservationRow {
  agency_id: string;
  route_id: string;
  route_short_name: string;
  bus_route_raw: string;
  timestamp: string;
  ridership: number;
  transfers: number;
  fare_records_aggregated: number;
  is_zero_observed: boolean;
}

export const store = {
  getNetwork(): any | null {
    return readJsonCached(path.join(env.processedDir, 'network.json'));
  },
  getEdaReport(): any | null {
    return readJsonCached(path.join(env.processedDir, 'eda_report.json'));
  },
  getIntelligenceReport(): any | null {
    return readJsonCached(path.join(env.processedDir, 'intelligence_report.json'));
  },
  getQualityReport(): any | null {
    return readJsonCached(path.join(env.processedDir, 'quality_report.json'));
  },
  getFeatureDefinitions(): any[] {
    return readJsonCached<any[]>(path.join(env.processedDir, 'feature_definitions.json')) || [];
  },
  getClusterReport(): any | null {
    return readJsonCached(path.join(env.artifactsDir, 'cluster_report.json'));
  },
  getEvaluationReport(): any | null {
    return readJsonCached(path.join(env.artifactsDir, 'evaluation_report.json'));
  },
  getSourceManifest(): any | null {
    return readJsonCached(path.join(env.rawDir, 'source_manifest.json'));
  },
  getTripSchedules(): { timezone: string; trips: Record<string, { r: string; rr: string; d: string | null; s: string | null; h: string | null; sh: string | null; st: Array<[string, number | null, number | null, number | null]> }> } | null {
    return readJsonCached(path.join(env.processedDir, 'trip_schedules.json'));
  },
  getRealtimeSnapshot<T>(): T | null {
    const full = path.join(env.dbDir, 'realtime_snapshot.json');
    if (!fs.existsSync(full)) return null;
    try {
      return JSON.parse(fs.readFileSync(full, 'utf-8')) as T;
    } catch {
      return null;
    }
  },
  saveRealtimeSnapshot<T>(snapshot: T): void {
    const full = path.join(env.dbDir, 'realtime_snapshot.json');
    const tmp = `${full}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify(snapshot), 'utf-8');
    fs.renameSync(tmp, full);
  },

  getObservationsForRoute(routeId: string): ObservationRow[] {
    const csvPath = path.join(env.processedDir, 'observations.csv');
    if (!fs.existsSync(csvPath)) return [];
    const stat = fs.statSync(csvPath);
    let allRows = (jsonCache.get(csvPath)?.mtimeMs === stat.mtimeMs
      ? jsonCache.get(csvPath)?.data
      : null) as ObservationRow[] | null;

    if (!allRows) {
      const content = fs.readFileSync(csvPath, 'utf-8').trim();
      const lines = content.split('\n');
      if (lines.length < 2) return [];
      const headers = lines[0].split(',').map((h) => h.trim());
      const parsed: ObservationRow[] = [];
      for (let i = 1; i < lines.length; i++) {
        const cols = lines[i].split(',');
        if (cols.length < headers.length) continue;
        const rec: Record<string, string> = {};
        headers.forEach((h, idx) => {
          rec[h] = cols[idx];
        });
        parsed.push({
          agency_id: rec.agency_id,
          route_id: rec.route_id,
          route_short_name: rec.route_short_name,
          bus_route_raw: rec.bus_route_raw,
          timestamp: rec.timestamp,
          ridership: Number(rec.ridership),
          transfers: Number(rec.transfers),
          fare_records_aggregated: Number(rec.fare_records_aggregated),
          is_zero_observed: rec.is_zero_observed === 'True' || rec.is_zero_observed === 'true',
        });
      }
      allRows = parsed;
      jsonCache.set(csvPath, { mtimeMs: stat.mtimeMs, data: allRows });
    }
    return allRows
      .filter((r) => r.route_id === routeId)
      .sort((a, b) => a.timestamp.localeCompare(b.timestamp));
  },

  // Users
  getUsers(): StoredUser[] {
    return readDbArray<StoredUser>('users.json');
  },
  saveUsers(users: StoredUser[]): void {
    writeDbArray('users.json', users);
  },

  // Scenarios
  getScenarios(): StoredScenario[] {
    return readDbArray<StoredScenario>('scenarios.json');
  },
  saveScenarios(scenarios: StoredScenario[]): void {
    writeDbArray('scenarios.json', scenarios);
  },

  // Replay Sessions
  getReplaySessions(): StoredReplaySession[] {
    return readDbArray<StoredReplaySession>('replay_sessions.json');
  },
  saveReplaySessions(sessions: StoredReplaySession[]): void {
    writeDbArray('replay_sessions.json', sessions);
  },

  // Dataset Versions
  getDatasetVersions(): DatasetVersionRecord[] {
    return readDbArray<DatasetVersionRecord>('dataset_versions.json');
  },
  recordDatasetVersion(ver: DatasetVersionRecord): void {
    const all = readDbArray<DatasetVersionRecord>('dataset_versions.json').filter(
      (v) => v.version !== ver.version
    );
    all.unshift(ver);
    writeDbArray('dataset_versions.json', all.slice(0, 50));
  },

  // Audit Logs
  appendAuditLog(entry: Omit<AuditLogRecord, 'id' | 'timestamp'>): void {
    const logs = readDbArray<AuditLogRecord>('audit_logs.json');
    logs.unshift({
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      timestamp: new Date().toISOString(),
      ...entry,
    });
    writeDbArray('audit_logs.json', logs.slice(0, 500));
  },
  getAuditLogs(): AuditLogRecord[] {
    return readDbArray<AuditLogRecord>('audit_logs.json');
  },
  getProcessedFilesStatus(): Array<{ name: string; directory: string; exists: boolean; bytes: number; updatedAt: string | null }> {
    const targets = [
      { name: 'network.json', dir: env.processedDir, label: 'data/processed' },
      { name: 'observations.csv', dir: env.processedDir, label: 'data/processed' },
      { name: 'hourly_features.csv', dir: env.processedDir, label: 'data/processed' },
      { name: 'eda_report.json', dir: env.processedDir, label: 'data/processed' },
      { name: 'intelligence_report.json', dir: env.processedDir, label: 'data/processed' },
      { name: 'quality_report.json', dir: env.processedDir, label: 'data/processed' },
      { name: 'demand_model.joblib', dir: env.artifactsDir, label: 'ml/artifacts' },
      { name: 'evaluation_report.json', dir: env.artifactsDir, label: 'ml/artifacts' },
      { name: 'cluster_report.json', dir: env.artifactsDir, label: 'ml/artifacts' },
    ];
    return targets.map((t) => {
      const full = path.join(t.dir, t.name);
      if (!fs.existsSync(full)) {
        return { name: t.name, directory: t.label, exists: false, bytes: 0, updatedAt: null };
      }
      const st = fs.statSync(full);
      return {
        name: t.name,
        directory: t.label,
        exists: true,
        bytes: st.size,
        updatedAt: st.mtime.toISOString(),
      };
    });
  },
};
