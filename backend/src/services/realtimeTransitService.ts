import { EventEmitter } from 'events';
import fs from 'fs';
import path from 'path';
import { GoogleGenAI } from '@google/genai';
import { env } from '../config/env.ts';
import { store } from '../repositories/store.ts';
import {
  getRealtimeProvider,
  listRealtimeProviders,
  type FeedHealthStatus,
  type FeedType,
  type FreshnessState,
  type GtfsRealtimeProvider,
  type ParsedFeedPayload,
  type ProviderFeedResult,
} from '../providers/gtfsRealtime/index.ts';
import {
  classifyFreshness,
  lookupRouteRef,
  matchAndEnrichFeedData,
  type MatchingDiagnostics,
  type NormalizedServiceAlertRecord,
  type NormalizedTripUpdateRecord,
  type NormalizedVehicleRecord,
} from './staticGtfsMatcher.ts';
import { runPythonPipeline } from './pythonBridge.ts';

export interface FeedHealthRecord {
  feedType: FeedType;
  providerId: string;
  providerName: string;
  endpointUrlRedacted: string | null;
  hasAuthKey: boolean;
  status: FeedHealthStatus;
  freshness: FreshnessState;
  feedTimestamp: string | null;
  feedTimestampEpochSec: number | null;
  ageSeconds: number | null;
  lastAttemptAt: string | null;
  lastSuccessAt: string | null;
  lastErrorAt: string | null;
  lastErrorType: string | null;
  lastErrorMessage: string | null;
  httpStatus: number | null;
  latencyMs: number | null;
  entityCount: number;
  validEntityCount: number;
  rejectedEntityCount: number;
  consecutiveFailures: number;
  nextRetryAt: string | null;
}

export interface RouteRealtimeSummary {
  routeId: string;
  rawRouteId: string;
  routeShortName: string;
  routeLongName: string;
  isManhattanActiveRoute: boolean;
  activeVehiclesCount: number;
  trackedTripUpdatesCount: number;
  avgDelaySeconds: number | null;
  medianDelaySeconds: number | null;
  maxDelaySeconds: number | null;
  onTimePct: number | null;
  delayedCount: number;
  severeDelayCount: number;
  activeAlertsCount: number;
  freshness: FreshnessState;
  dataTimestamp: string | null;
}

export interface RealtimeSnapshotState {
  version: number;
  providerId: string;
  providerName: string;
  enabled: boolean;
  updatedAt: string | null;
  refreshIntervalSeconds: number;
  feeds: Record<FeedType, FeedHealthRecord>;
  vehicles: NormalizedVehicleRecord[];
  tripUpdates: NormalizedTripUpdateRecord[];
  alerts: NormalizedServiceAlertRecord[];
  routeSummaries: RouteRealtimeSummary[];
  diagnostics: MatchingDiagnostics;
  healthHistory: Array<{
    capturedAt: string;
    vehicleCount: number;
    tripUpdateCount: number;
    alertCount: number;
    vehicleFeedStatus: FeedHealthStatus;
    tripFeedStatus: FeedHealthStatus;
    alertFeedStatus: FeedHealthStatus;
  }>;
}

function createInitialFeedHealth(
  feedType: FeedType,
  provider: GtfsRealtimeProvider
): FeedHealthRecord {
  const cfg = provider.getFeedConfig(feedType);
  return {
    feedType,
    providerId: provider.id,
    providerName: provider.name,
    endpointUrlRedacted: cfg.redactedUrl,
    hasAuthKey: cfg.hasAuthKey,
    status: provider.isEnabled() ? 'Updating' : 'Disabled',
    freshness: 'Unavailable',
    feedTimestamp: null,
    feedTimestampEpochSec: null,
    ageSeconds: null,
    lastAttemptAt: null,
    lastSuccessAt: null,
    lastErrorAt: null,
    lastErrorType: null,
    lastErrorMessage: provider.isEnabled()
      ? null
      : 'GTFS-Realtime integration disabled via configuration.',
    httpStatus: null,
    latencyMs: null,
    entityCount: 0,
    validEntityCount: 0,
    rejectedEntityCount: 0,
    consecutiveFailures: 0,
    nextRetryAt: null,
  };
}

function emptyDiagnostics(): MatchingDiagnostics {
  return {
    vehiclePositions: {
      total: 0,
      matchedByTripId: 0,
      matchedByRouteOnly: 0,
      unmatched: 0,
      manhattanActiveCount: 0,
      unmatchedRouteIdsSample: [],
    },
    tripUpdates: {
      total: 0,
      matchedByTripId: 0,
      matchedByRouteOnly: 0,
      unmatched: 0,
      manhattanActiveCount: 0,
      withDelayMetricCount: 0,
      unmatchedRouteIdsSample: [],
    },
    alerts: {
      total: 0,
      activeNow: 0,
      matchedStaticRouteCount: 0,
      manhattanActiveCount: 0,
    },
  };
}

function median(values: number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  if (sorted.length % 2 === 1) return Math.round(sorted[mid]);
  return Math.round((sorted[mid - 1] + sorted[mid]) / 2);
}

class RealtimeTransitService extends EventEmitter {
  private provider: GtfsRealtimeProvider;
  private state: RealtimeSnapshotState;
  private rawPayloads: Partial<Record<FeedType, ParsedFeedPayload>> = {};
  private mapsCache = new Map<string, { expiresAt: number; payload: any }>();
  private readonly liveObservationsPath = path.join(env.processedDir, 'live_observations.csv');

  constructor() {
    super();
    this.setMaxListeners(100);
    this.provider = getRealtimeProvider(env.gtfsRt.provider);
    this.state = this.createEmptyState();
    this.loadPersistedSnapshot();
  }

  private createEmptyState(): RealtimeSnapshotState {
    return {
      version: 0,
      providerId: this.provider.id,
      providerName: this.provider.name,
      enabled: this.provider.isEnabled(),
      updatedAt: null,
      refreshIntervalSeconds: env.gtfsRt.refreshIntervalSeconds,
      feeds: {
        vehiclePositions: createInitialFeedHealth('vehiclePositions', this.provider),
        tripUpdates: createInitialFeedHealth('tripUpdates', this.provider),
        alerts: createInitialFeedHealth('alerts', this.provider),
      },
      vehicles: [],
      tripUpdates: [],
      alerts: [],
      routeSummaries: [],
      diagnostics: emptyDiagnostics(),
      healthHistory: [],
    };
  }

  private loadPersistedSnapshot(): void {
    const persisted = store.getRealtimeSnapshot<RealtimeSnapshotState>();
    if (!persisted || !persisted.feeds) return;
    this.state = {
      ...this.createEmptyState(),
      ...persisted,
      enabled: this.provider.isEnabled(),
      refreshIntervalSeconds: env.gtfsRt.refreshIntervalSeconds,
    };
  }

  public setProvider(provider: GtfsRealtimeProvider): void {
    this.provider = provider;
    this.state.providerId = provider.id;
    this.state.providerName = provider.name;
    this.state.enabled = provider.isEnabled();
  }

  public getProvider(): GtfsRealtimeProvider {
    return this.provider;
  }

  public resetStateForTests(): void {
    this.rawPayloads = {};
    this.mapsCache.clear();
    this.state = this.createEmptyState();
  }

  private resolveFeedStatus(
    health: FeedHealthRecord,
    freshness: FreshnessState
  ): FeedHealthStatus {
    if (!this.provider.isEnabled()) return 'Disabled';
    if (health.consecutiveFailures > 0 && !health.lastSuccessAt) return 'Unavailable';
    if (health.consecutiveFailures >= 3) {
      return freshness === 'Stale' || freshness === 'Unavailable' ? 'Unavailable' : 'Stale';
    }
    if (freshness === 'Fresh') return 'Connected';
    if (freshness === 'Delayed') return 'Delayed';
    if (freshness === 'Stale') return 'Stale';
    return health.lastSuccessAt ? 'Stale' : 'Unavailable';
  }

  private recomputeDynamicFreshness(): void {
    const nowEpochSec = Math.floor(Date.now() / 1000);
    for (const ft of ['vehiclePositions', 'tripUpdates', 'alerts'] as FeedType[]) {
      const h = this.state.feeds[ft];
      const refEpoch =
        h.feedTimestampEpochSec ??
        (h.lastSuccessAt ? Math.floor(new Date(h.lastSuccessAt).getTime() / 1000) : null);
      const { freshness, ageSeconds } = classifyFreshness(
        refEpoch,
        nowEpochSec,
        env.gtfsRt.delayedAfterSeconds,
        env.gtfsRt.maxStaleSeconds
      );
      h.freshness = freshness;
      h.ageSeconds = ageSeconds;
      h.status = this.resolveFeedStatus(h, freshness);
    }
  }

  private rebuildRouteSummaries(
    vehicles: NormalizedVehicleRecord[],
    tripUpdates: NormalizedTripUpdateRecord[],
    alerts: NormalizedServiceAlertRecord[]
  ): RouteRealtimeSummary[] {
    const map = new Map<
      string,
      {
        routeId: string;
        rawRouteId: string;
        routeShortName: string;
        routeLongName: string;
        isManhattanActiveRoute: boolean;
        vehicleCount: number;
        tripUpdateCount: number;
        delays: number[];
        alertIds: Set<string>;
        latestEpoch: number | null;
        freshness: FreshnessState;
      }
    >();

    const ensureEntry = (
      scopedRouteId: string | null,
      rawRouteId: string | null,
      shortName: string | null,
      longName: string | null,
      isManhattan: boolean
    ) => {
      const key = scopedRouteId || `RAW::${rawRouteId || 'UNKNOWN'}`;
      let entry = map.get(key);
      if (!entry) {
        const ref = lookupRouteRef(scopedRouteId || rawRouteId);
        entry = {
          routeId: ref?.scopedId || key,
          rawRouteId: ref?.rawRouteId || rawRouteId || 'UNKNOWN',
          routeShortName: ref?.shortName || shortName || rawRouteId || 'UNKNOWN',
          routeLongName: ref?.longName || longName || '',
          isManhattanActiveRoute: ref?.hasScheduledTrips ?? isManhattan,
          vehicleCount: 0,
          tripUpdateCount: 0,
          delays: [],
          alertIds: new Set<string>(),
          latestEpoch: null,
          freshness: 'Unavailable',
        };
        map.set(key, entry);
      }
      return entry;
    };

    const rankFreshness = (a: FreshnessState, b: FreshnessState): FreshnessState => {
      const order: Record<FreshnessState, number> = {
        Fresh: 3,
        Delayed: 2,
        Stale: 1,
        Unavailable: 0,
      };
      return order[a] >= order[b] ? a : b;
    };

    for (const v of vehicles) {
      if (!v.scopedRouteId && !v.routeId) continue;
      const e = ensureEntry(
        v.scopedRouteId,
        v.routeId,
        v.routeShortName,
        v.routeLongName,
        v.isManhattanActiveRoute
      );
      e.vehicleCount++;
      if (v.timestampEpochSec !== null) {
        e.latestEpoch =
          e.latestEpoch === null ? v.timestampEpochSec : Math.max(e.latestEpoch, v.timestampEpochSec);
      }
      e.freshness = rankFreshness(e.freshness, v.freshness);
    }

    for (const tu of tripUpdates) {
      if (!tu.scopedRouteId && !tu.routeId) continue;
      const e = ensureEntry(
        tu.scopedRouteId,
        tu.routeId,
        tu.routeShortName,
        null,
        tu.isManhattanActiveRoute
      );
      e.tripUpdateCount++;
      if (tu.delaySec !== null) {
        e.delays.push(tu.delaySec);
      }
      if (tu.timestampEpochSec !== null) {
        e.latestEpoch =
          e.latestEpoch === null ? tu.timestampEpochSec : Math.max(e.latestEpoch, tu.timestampEpochSec);
      }
      e.freshness = rankFreshness(e.freshness, tu.freshness);
    }

    for (const al of alerts) {
      if (!al.isActiveNow) continue;
      for (const ir of al.informedRoutes) {
        if (!ir.scopedRouteId && !ir.routeId) continue;
        const e = ensureEntry(
          ir.scopedRouteId,
          ir.routeId,
          ir.routeShortName,
          null,
          ir.isManhattanActiveRoute
        );
        e.alertIds.add(al.alertId);
      }
    }

    return Array.from(map.values())
      .map((e) => {
        const avgDelay =
          e.delays.length > 0
            ? Math.round(e.delays.reduce((s, d) => s + d, 0) / e.delays.length)
            : null;
        const maxDelay = e.delays.length > 0 ? Math.max(...e.delays) : null;
        const delayedCount = e.delays.filter((d) => d > 300).length;
        const severeDelayCount = e.delays.filter((d) => d > 600).length;
        const onTimeCount = e.delays.filter((d) => d >= -60 && d <= 300).length;
        const onTimePct =
          e.delays.length > 0 ? Number(((onTimeCount / e.delays.length) * 100).toFixed(1)) : null;

        return {
          routeId: e.routeId,
          rawRouteId: e.rawRouteId,
          routeShortName: e.routeShortName,
          routeLongName: e.routeLongName,
          isManhattanActiveRoute: e.isManhattanActiveRoute,
          activeVehiclesCount: e.vehicleCount,
          trackedTripUpdatesCount: e.tripUpdateCount,
          avgDelaySeconds: avgDelay,
          medianDelaySeconds: median(e.delays),
          maxDelaySeconds: maxDelay,
          onTimePct,
          delayedCount,
          severeDelayCount,
          activeAlertsCount: e.alertIds.size,
          freshness: e.freshness,
          dataTimestamp: e.latestEpoch !== null ? new Date(e.latestEpoch * 1000).toISOString() : null,
        };
      })
      .sort((a, b) => {
        if (a.isManhattanActiveRoute !== b.isManhattanActiveRoute) {
          return a.isManhattanActiveRoute ? -1 : 1;
        }
        return b.activeVehiclesCount - a.activeVehiclesCount;
      });
  }

  public async refreshAllFeeds(nextRetryAtIso: string | null = null): Promise<{
    results: Record<FeedType, ProviderFeedResult>;
    anySuccess: boolean;
    allFailed: boolean;
    maxRetryAfterSeconds: number | null;
  }> {
    const feedTypes: FeedType[] = ['vehiclePositions', 'tripUpdates', 'alerts'];
    for (const ft of feedTypes) {
      if (this.provider.isEnabled()) {
        this.state.feeds[ft].status = 'Updating';
      }
    }

    const settled = await Promise.all(
      feedTypes.map((ft) => this.provider.fetchFeed(ft, env.gtfsRt.requestTimeoutMs))
    );

    const results = {
      vehiclePositions: settled[0],
      tripUpdates: settled[1],
      alerts: settled[2],
    };

    const nowEpochSec = Math.floor(Date.now() / 1000);
    const nowIso = new Date().toISOString();
    let anySuccess = false;
    let maxRetryAfterSeconds: number | null = null;

    for (const res of settled) {
      const h = this.state.feeds[res.feedType];
      h.providerId = res.providerId;
      h.providerName = res.providerName;
      h.endpointUrlRedacted = res.redactedUrl;
      h.hasAuthKey = this.provider.getFeedConfig(res.feedType).hasAuthKey;
      h.lastAttemptAt = res.fetchedAt;
      h.httpStatus = res.httpStatus;
      h.latencyMs = res.latencyMs;

      if (res.ok && res.parsed) {
        anySuccess = true;
        this.rawPayloads[res.feedType] = res.parsed;
        h.lastSuccessAt = res.fetchedAt;
        h.lastErrorType = null;
        h.lastErrorMessage = null;
        h.consecutiveFailures = 0;
        h.nextRetryAt = null;
        h.entityCount = res.parsed.totalEntities;
        h.validEntityCount = res.parsed.validEntities;
        h.rejectedEntityCount = res.parsed.rejectedEntities;

        const feedTsEpoch = res.parsed.headerTimestampEpochSec ?? nowEpochSec;
        h.feedTimestampEpochSec = feedTsEpoch;
        h.feedTimestamp =
          res.parsed.headerTimestamp || new Date(feedTsEpoch * 1000).toISOString();

        const { freshness, ageSeconds } = classifyFreshness(
          feedTsEpoch,
          nowEpochSec,
          env.gtfsRt.delayedAfterSeconds,
          env.gtfsRt.maxStaleSeconds
        );
        h.freshness = freshness;
        h.ageSeconds = ageSeconds;
        h.status = this.resolveFeedStatus(h, freshness);
      } else {
        h.consecutiveFailures += 1;
        h.lastErrorAt = res.fetchedAt;
        h.lastErrorType = res.errorType;
        h.lastErrorMessage = res.errorMessage;
        h.nextRetryAt = nextRetryAtIso;
        if (res.retryAfterSeconds !== null) {
          maxRetryAfterSeconds =
            maxRetryAfterSeconds === null
              ? res.retryAfterSeconds
              : Math.max(maxRetryAfterSeconds, res.retryAfterSeconds);
        }
        const refEpoch =
          h.feedTimestampEpochSec ??
          (h.lastSuccessAt ? Math.floor(new Date(h.lastSuccessAt).getTime() / 1000) : null);
        const { freshness, ageSeconds } = classifyFreshness(
          refEpoch,
          nowEpochSec,
          env.gtfsRt.delayedAfterSeconds,
          env.gtfsRt.maxStaleSeconds
        );
        h.freshness = freshness;
        h.ageSeconds = ageSeconds;
        h.status = this.resolveFeedStatus(h, freshness);
      }
    }

    if (anySuccess) {
      this.applyParsedPayloads(nowEpochSec, nowIso);
    } else {
      this.state.enabled = this.provider.isEnabled();
      this.state.updatedAt = nowIso;
      this.state.version += 1;
      this.emit('snapshot', this.getStatusOverview());
    }

    return {
      results,
      anySuccess,
      allFailed: !anySuccess,
      maxRetryAfterSeconds,
    };
  }

  public ingestTestPayloads(
    payloads: Partial<Record<FeedType, ParsedFeedPayload>>,
    nowEpochSec = Math.floor(Date.now() / 1000)
  ): void {
    const nowIso = new Date(nowEpochSec * 1000).toISOString();
    for (const ft of ['vehiclePositions', 'tripUpdates', 'alerts'] as FeedType[]) {
      const p = payloads[ft];
      if (!p) continue;
      this.rawPayloads[ft] = p;
      const h = this.state.feeds[ft];
      h.lastAttemptAt = nowIso;
      h.lastSuccessAt = nowIso;
      h.lastErrorType = null;
      h.lastErrorMessage = null;
      h.httpStatus = 200;
      h.consecutiveFailures = 0;
      h.entityCount = p.totalEntities;
      h.validEntityCount = p.validEntities;
      h.rejectedEntityCount = p.rejectedEntities;
      h.feedTimestampEpochSec = p.headerTimestampEpochSec ?? nowEpochSec;
      h.feedTimestamp = p.headerTimestamp || nowIso;
      const { freshness, ageSeconds } = classifyFreshness(
        h.feedTimestampEpochSec,
        nowEpochSec,
        env.gtfsRt.delayedAfterSeconds,
        env.gtfsRt.maxStaleSeconds
      );
      h.freshness = freshness;
      h.ageSeconds = ageSeconds;
      h.status = this.resolveFeedStatus(h, freshness);
    }
    this.applyParsedPayloads(nowEpochSec, nowIso);
  }

  private persistLiveObservations(capturedAt: string, vehicles: NormalizedVehicleRecord[], trips: NormalizedTripUpdateRecord[], alerts: NormalizedServiceAlertRecord[]): void {
    const columns = ['captured_at','route_id','vehicle_count','trip_update_count','avg_delay_seconds','max_delay_seconds','active_alert_count','headway_proxy_seconds','load_proxy','avg_speed_kmh','segment_speed_kmh','speed_sample_count','segment_speed_sample_count','headway_sample_count'];
    const rows = new Map<string, { route_id: string; vehicle_count: number; trip_update_count: number; delays: number[]; alerts: Set<string>; speeds: number[]; vehicles: NormalizedVehicleRecord[] }>();
    const ensure = (routeId: string | null) => {
      if (!routeId) return null;
      let row = rows.get(routeId);
      if (!row) { row = { route_id: routeId, vehicle_count: 0, trip_update_count: 0, delays: [], alerts: new Set(), speeds: [], vehicles: [] }; rows.set(routeId, row); }
      return row;
    };
    for (const v of vehicles) { const r = ensure(v.scopedRouteId || v.routeId); if (r) { r.vehicle_count++; r.vehicles.push(v); if (v.speedKmh !== null && Number.isFinite(v.speedKmh) && v.speedKmh >= 0) r.speeds.push(v.speedKmh); } }
    for (const t of trips) { const r = ensure(t.scopedRouteId || t.routeId); if (r) { r.trip_update_count++; if (t.delaySec !== null) r.delays.push(t.delaySec); } }
    for (const a of alerts) if (a.isActiveNow) for (const route of a.informedRoutes) { const r = ensure(route.scopedRouteId || route.routeId); if (r) r.alerts.add(a.alertId); }
    const quote = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const vehiclePositionPath = path.join(env.processedDir, 'live_vehicle_positions.csv');
    const previousByVehicle = new Map<string, { route_id: string; captured_at: string; latitude: number; longitude: number }>();
    if (fs.existsSync(vehiclePositionPath)) {
      const lines = fs.readFileSync(vehiclePositionPath, 'utf8').split(/\r?\n/).filter(Boolean);
      for (const line of lines.slice(1)) {
        const vals = line.match(/(\"(?:[^\"]|\"\")*\"|[^,]*)(,|$)/g)?.map(v => v.replace(/,$/, '').replace(/^\"|\"$/g, '').replace(/\"\"/g, '\"')) || [];
        if (vals[1]) previousByVehicle.set(vals[1], { route_id: vals[2], captured_at: vals[0], latitude: Number(vals[3]), longitude: Number(vals[4]) });
      }
    }
    const segmentSpeedsByRoute = new Map<string, number[]>();
    const positionLines: string[] = [];
    const haversineKm = (a: Pick<NormalizedVehicleRecord, 'latitude' | 'longitude'>, b: Pick<NormalizedVehicleRecord, 'latitude' | 'longitude'>) => {
      const rad = (n: number) => n * Math.PI / 180;
      const dLat = rad(b.latitude - a.latitude), dLon = rad(b.longitude - a.longitude);
      const x = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.latitude)) * Math.cos(rad(b.latitude)) * Math.sin(dLon / 2) ** 2;
      return 6371 * 2 * Math.atan2(Math.sqrt(x), Math.sqrt(1 - x));
    };
    for (const v of vehicles) {
      const routeId = v.scopedRouteId || v.routeId;
      if (!routeId || !v.vehicleId || !Number.isFinite(v.latitude) || !Number.isFinite(v.longitude)) continue;
      const ts = v.timestamp || capturedAt;
      const prev = previousByVehicle.get(v.vehicleId);
      if (prev && prev.route_id === routeId) {
        const seconds = (Date.parse(ts) - Date.parse(prev.captured_at)) / 1000;
        const distance = haversineKm({ latitude: prev.latitude, longitude: prev.longitude }, v);
        if (seconds >= 15 && seconds <= 600 && distance >= 0.02 && distance <= 10) {
          const speed = distance / (seconds / 3600);
          if (speed <= 100) { const values = segmentSpeedsByRoute.get(routeId) || []; values.push(speed); segmentSpeedsByRoute.set(routeId, values); }
        }
      }
      positionLines.push([ts, v.vehicleId, routeId, v.latitude, v.longitude, v.directionId || '', v.currentStopSequence ?? ''].map(quote).join(','));
    }
    if (!fs.existsSync(vehiclePositionPath)) fs.writeFileSync(vehiclePositionPath, 'captured_at,vehicle_id,route_id,latitude,longitude,direction_id,stop_sequence\n');
    if (positionLines.length) fs.appendFileSync(vehiclePositionPath, `${positionLines.join('\n')}\n`);
    const positionCutoff = Date.now() - 7 * 24 * 60 * 60 * 1000;
    if (fs.existsSync(vehiclePositionPath)) {
      const lines = fs.readFileSync(vehiclePositionPath, 'utf8').split(/\r?\n/).filter(Boolean);
      const kept = lines.slice(1).filter(line => { const ts = line.split(',')[0]?.replace(/^\"|\"$/g, ''); return Number.isNaN(Date.parse(ts)) || Date.parse(ts) >= positionCutoff; });
      fs.writeFileSync(vehiclePositionPath, `${lines[0]}\n${kept.join('\n')}${kept.length ? '\n' : ''}`);
    }
    const output = [...rows.values()].map((r) => {
      const avgDelay = r.delays.length ? r.delays.reduce((a,b) => a+b, 0) / r.delays.length : '';
      const maxDelay = r.delays.length ? Math.max(...r.delays) : '';
      const avgSpeed = r.speeds.length ? r.speeds.reduce((a,b) => a+b, 0) / r.speeds.length : '';
      const segmentSpeeds = segmentSpeedsByRoute.get(r.route_id) || [];
      const segmentSpeed = segmentSpeeds.length ? segmentSpeeds.reduce((a,b) => a+b, 0) / segmentSpeeds.length : '';
      // Headway is an estimate from inter-vehicle geographic spacing and mean observed speed.
      // It is explicitly a proxy because GTFS-RT does not guarantee ordered route-shape positions.
      const sorted = [...r.vehicles].filter(v => v.latitude && v.longitude).sort((a,b) => (a.currentStopSequence ?? 0) - (b.currentStopSequence ?? 0));
      const headways: number[] = [];
      for (let i = 1; i < sorted.length; i++) {
        const distanceKm = haversineKm(sorted[i - 1], sorted[i]);
        const speedKmh = [sorted[i - 1].speedKmh, sorted[i].speedKmh].filter((v): v is number => v !== null && Number.isFinite(v) && v > 1);
        if (sorted[i].directionId === sorted[i - 1].directionId && distanceKm > 0.05 && distanceKm < 10 && speedKmh.length) headways.push(distanceKm / (speedKmh.reduce((a,b) => a+b, 0) / speedKmh.length) * 3600);
      }
      const headway = headways.length ? headways.reduce((a,b) => a+b, 0) / headways.length : '';
      const loadProxy = r.vehicle_count + r.trip_update_count + r.alerts.size;
      return [capturedAt, r.route_id, r.vehicle_count, r.trip_update_count, avgDelay, maxDelay, r.alerts.size, headway, loadProxy, avgSpeed, segmentSpeed, r.speeds.length, segmentSpeeds.length, headways.length].map(quote).join(',');
    });
    // Migrate the rolling CSV header when new telemetry columns are introduced.
    if (fs.existsSync(this.liveObservationsPath)) {
      const old = fs.readFileSync(this.liveObservationsPath, 'utf8').split(/\r?\n/).filter(Boolean);
      const oldHeader = old[0]?.split(',').map(v => v.replace(/^"|"$/g, '')) || [];
      if (oldHeader.join('|') !== columns.join('|')) {
        const migrated = [columns.join(',')];
        for (const line of old.slice(1)) {
          const vals = line.match(/("(?:[^"]|"")*"|[^,]*)(,|$)/g)?.map(v => v.replace(/,$/, '')) || [];
          const map = Object.fromEntries(oldHeader.map((h, i) => [h, vals[i] ?? '']));
          migrated.push(columns.map(c => map[c] ?? '""').join(','));
        }
        fs.writeFileSync(this.liveObservationsPath, `${migrated.join('\n')}\n`);
      }
    } else fs.writeFileSync(this.liveObservationsPath, `${columns.join(',')}\n`);
    if (output.length) fs.appendFileSync(this.liveObservationsPath, `${output.join('\n')}\n`);
    const cutoff = Date.now() - 7 * 24 * 60 * 60 * 1000;
    const lines = fs.readFileSync(this.liveObservationsPath, 'utf8').split(/\r?\n/).filter(Boolean);
    if (lines.length > 1) {
      const retained = lines.slice(1).filter((line) => { const ts = line.split(',')[0]?.replace(/^"|"$/g, ''); return Number.isNaN(Date.parse(ts)) || Date.parse(ts) >= cutoff; });
      fs.writeFileSync(this.liveObservationsPath, `${lines[0]}\n${retained.join('\n')}${retained.length ? '\n' : ''}`);
    }
  }

  private applyParsedPayloads(nowEpochSec: number, nowIso: string): void {
    const vehiclesRaw = this.rawPayloads.vehiclePositions?.vehicles ?? [];
    const tripUpdatesRaw = this.rawPayloads.tripUpdates?.tripUpdates ?? [];
    const alertsRaw = this.rawPayloads.alerts?.alerts ?? [];

    const matched = matchAndEnrichFeedData({
      vehicles: vehiclesRaw,
      tripUpdates: tripUpdatesRaw,
      alerts: alertsRaw,
      headerTimestamps: {
        vehiclePositions: this.state.feeds.vehiclePositions.feedTimestampEpochSec,
        tripUpdates: this.state.feeds.tripUpdates.feedTimestampEpochSec,
        alerts: this.state.feeds.alerts.feedTimestampEpochSec,
      },
      nowEpochSec,
      delayedAfterSeconds: env.gtfsRt.delayedAfterSeconds,
      maxStaleSeconds: env.gtfsRt.maxStaleSeconds,
    });

    this.persistLiveObservations(nowIso, matched.vehicles, matched.tripUpdates, matched.alerts);
    try {
      const replayPath = path.join(env.dbDir, 'replay_snapshots.json');
      const prior = fs.existsSync(replayPath) ? JSON.parse(fs.readFileSync(replayPath, 'utf8')) : [];
      prior.push({ id: `live-${nowEpochSec}`, capturedAt: nowIso, provider: this.provider.id, vehicles: matched.vehicles, tripUpdates: matched.tripUpdates, alerts: matched.alerts });
      fs.writeFileSync(replayPath, JSON.stringify(prior.slice(-2000)));
    } catch { /* replay archival must not interrupt live ingestion */ }

    const retentionCutoffMs = Date.now() - env.gtfsRt.retentionMinutes * 60 * 1000;
    const prunedHistory = [
      ...this.state.healthHistory.filter(
        (item) => new Date(item.capturedAt).getTime() >= retentionCutoffMs
      ),
      {
        capturedAt: nowIso,
        vehicleCount: matched.vehicles.length,
        tripUpdateCount: matched.tripUpdates.length,
        alertCount: matched.alerts.filter((a) => a.isActiveNow).length,
        vehicleFeedStatus: this.state.feeds.vehiclePositions.status,
        tripFeedStatus: this.state.feeds.tripUpdates.status,
        alertFeedStatus: this.state.feeds.alerts.status,
      },
    ].slice(-120);

    this.state = {
      ...this.state,
      version: this.state.version + 1,
      enabled: this.provider.isEnabled(),
      updatedAt: nowIso,
      vehicles: matched.vehicles,
      tripUpdates: matched.tripUpdates,
      alerts: matched.alerts,
      routeSummaries: this.rebuildRouteSummaries(
        matched.vehicles,
        matched.tripUpdates,
        matched.alerts
      ),
      diagnostics: matched.diagnostics,
      healthHistory: prunedHistory,
    };

    try {
      store.saveRealtimeSnapshot(this.state);
    } catch {
      // Non-fatal persistence error; in-memory state remains authoritative
    }

    this.emit('snapshot', this.getStatusOverview());
  }

  public getStatusOverview() {
    this.recomputeDynamicFreshness();
    const manhattanVehicles = this.state.vehicles.filter((v) => v.isManhattanActiveRoute);
    const manhattanTrips = this.state.tripUpdates.filter((t) => t.isManhattanActiveRoute);
    const manhattanAlerts = this.state.alerts.filter(
      (a) => a.isActiveNow && a.matchesManhattanNetwork
    );

    const delaysManhattan = manhattanTrips
      .map((t) => t.delaySec)
      .filter((d): d is number => d !== null);

    return {
      version: this.state.version,
      enabled: this.provider.isEnabled(),
      provider: {
        id: this.provider.id,
        name: this.provider.name,
        agencyId: this.provider.agencyId,
        availableProviders: listRealtimeProviders(),
      },
      updatedAt: this.state.updatedAt,
      refreshIntervalSeconds: env.gtfsRt.refreshIntervalSeconds,
      retentionMinutes: env.gtfsRt.retentionMinutes,
      thresholds: {
        delayedAfterSeconds: env.gtfsRt.delayedAfterSeconds,
        maxStaleSeconds: env.gtfsRt.maxStaleSeconds,
      },
      feeds: this.state.feeds,
      routeSummaries: this.state.routeSummaries,
      counts: {
        totalVehicles: this.state.vehicles.length,
        manhattanVehicles: manhattanVehicles.length,
        totalTripUpdates: this.state.tripUpdates.length,
        manhattanTripUpdates: manhattanTrips.length,
        totalAlerts: this.state.alerts.length,
        activeAlerts: this.state.alerts.filter((a) => a.isActiveNow).length,
        manhattanActiveAlerts: manhattanAlerts.length,
        manhattanAvgDelaySeconds:
          delaysManhattan.length > 0
            ? Math.round(delaysManhattan.reduce((s, d) => s + d, 0) / delaysManhattan.length)
            : null,
        manhattanOnTimePct:
          delaysManhattan.length > 0
            ? Number(
                (
                  (delaysManhattan.filter((d) => d >= -60 && d <= 300).length /
                    delaysManhattan.length) *
                  100
                ).toFixed(1)
              )
            : null,
      },
      diagnostics: this.state.diagnostics,
      healthHistory: this.state.healthHistory.slice(-30),
    };
  }

  public getFeedsHealth() {
    this.recomputeDynamicFreshness();
    return {
      enabled: this.provider.isEnabled(),
      providerId: this.provider.id,
      providerName: this.provider.name,
      updatedAt: this.state.updatedAt,
      refreshIntervalSeconds: env.gtfsRt.refreshIntervalSeconds,
      feeds: Object.values(this.state.feeds),
      diagnostics: this.state.diagnostics,
      healthHistory: this.state.healthHistory,
    };
  }

  public getVehicles(opts: {
    routeId?: string;
    scope?: 'manhattan' | 'all';
    freshness?: string;
    search?: string;
    limit?: number;
  }) {
    this.recomputeDynamicFreshness();
    const scope = opts.scope || 'manhattan';
    const limit = Math.min(1000, Math.max(1, opts.limit || 250));
    const routeRef = opts.routeId ? lookupRouteRef(opts.routeId) : null;

    let items = this.state.vehicles;
    if (scope === 'manhattan' && !opts.routeId) {
      items = items.filter((v) => v.isManhattanActiveRoute);
    }
    if (opts.routeId) {
      const targetScoped = routeRef?.scopedId || opts.routeId;
      const targetRaw = routeRef?.rawRouteId || opts.routeId;
      items = items.filter(
        (v) =>
          v.scopedRouteId === targetScoped ||
          v.routeId === targetRaw ||
          v.routeShortName === targetRaw
      );
    }
    if (opts.freshness) {
      const fLower = opts.freshness.toLowerCase();
      items = items.filter((v) => v.freshness.toLowerCase() === fLower);
    }
    if (opts.search) {
      const q = opts.search.trim().toLowerCase();
      items = items.filter(
        (v) =>
          v.vehicleId.toLowerCase().includes(q) ||
          (v.routeShortName || '').toLowerCase().includes(q) ||
          (v.tripHeadsign || '').toLowerCase().includes(q) ||
          (v.stopName || '').toLowerCase().includes(q)
      );
    }

    return {
      category: 'LIVE_TRANSIT_FEED' as const,
      scope,
      feedHealth: this.state.feeds.vehiclePositions,
      total: items.length,
      vehicles: items.slice(0, limit),
    };
  }

  public getVehicleDetail(vehicleId: string) {
    this.recomputeDynamicFreshness();
    const vehicle =
      this.state.vehicles.find((v) => v.vehicleId === vehicleId || v.entityId === vehicleId) ||
      null;
    if (!vehicle) return null;

    const tripUpdate =
      this.state.tripUpdates.find(
        (tu) =>
          (vehicle.tripId && tu.tripId === vehicle.tripId) ||
          tu.vehicleId === vehicle.vehicleId
      ) || null;

    const routeAlerts = this.state.alerts.filter(
      (al) =>
        al.isActiveNow &&
        al.informedRoutes.some(
          (r) =>
            (vehicle.scopedRouteId && r.scopedRouteId === vehicle.scopedRouteId) ||
            (vehicle.routeId && r.routeId === vehicle.routeId)
        )
    );

    return {
      category: 'LIVE_TRANSIT_FEED' as const,
      vehicle,
      tripUpdate,
      alerts: routeAlerts,
      feedHealth: this.state.feeds.vehiclePositions,
    };
  }

  public getTripUpdates(opts: {
    routeId?: string;
    scope?: 'manhattan' | 'all';
    delaySeverity?: string;
    limit?: number;
  }) {
    this.recomputeDynamicFreshness();
    const scope = opts.scope || 'manhattan';
    const limit = Math.min(500, Math.max(1, opts.limit || 150));
    const routeRef = opts.routeId ? lookupRouteRef(opts.routeId) : null;

    let items = this.state.tripUpdates;
    if (scope === 'manhattan' && !opts.routeId) {
      items = items.filter((t) => t.isManhattanActiveRoute);
    }
    if (opts.routeId) {
      const targetScoped = routeRef?.scopedId || opts.routeId;
      const targetRaw = routeRef?.rawRouteId || opts.routeId;
      items = items.filter(
        (t) =>
          t.scopedRouteId === targetScoped ||
          t.routeId === targetRaw ||
          t.routeShortName === targetRaw
      );
    }
    if (opts.delaySeverity) {
      items = items.filter((t) => t.delaySeverity === opts.delaySeverity);
    }

    return {
      category: 'LIVE_TRANSIT_FEED' as const,
      scope,
      feedHealth: this.state.feeds.tripUpdates,
      total: items.length,
      tripUpdates: items.slice(0, limit).map((tu) => ({
        ...tu,
        stopTimeUpdates: tu.stopTimeUpdates.slice(0, 10),
      })),
    };
  }

  public getDelaysSummary(opts: { routeId?: string; scope?: 'manhattan' | 'all' }) {
    this.recomputeDynamicFreshness();
    const scope = opts.scope || 'manhattan';
    let summaries = this.state.routeSummaries;
    if (scope === 'manhattan' && !opts.routeId) {
      summaries = summaries.filter((r) => r.isManhattanActiveRoute);
    }
    if (opts.routeId) {
      const ref = lookupRouteRef(opts.routeId);
      const targetScoped = ref?.scopedId || opts.routeId;
      summaries = summaries.filter(
        (r) => r.routeId === targetScoped || r.rawRouteId === opts.routeId
      );
    }

    const relevantTrips = this.state.tripUpdates.filter((t) => {
      if (opts.routeId) {
        const ref = lookupRouteRef(opts.routeId);
        return t.scopedRouteId === (ref?.scopedId || opts.routeId) || t.routeId === opts.routeId;
      }
      return scope === 'manhattan' ? t.isManhattanActiveRoute : true;
    });

    const severityDistribution = {
      early: relevantTrips.filter((t) => t.delaySeverity === 'early').length,
      on_time: relevantTrips.filter((t) => t.delaySeverity === 'on_time').length,
      minor_delay: relevantTrips.filter((t) => t.delaySeverity === 'minor_delay').length,
      moderate_delay: relevantTrips.filter((t) => t.delaySeverity === 'moderate_delay').length,
      severe_delay: relevantTrips.filter((t) => t.delaySeverity === 'severe_delay').length,
      unknown: relevantTrips.filter((t) => t.delaySeverity === 'unknown').length,
    };

    const withStopDelay = relevantTrips
      .filter((t) => t.nextStop !== null)
      .sort((a, b) => (b.delaySec ?? -9999) - (a.delaySec ?? -9999))
      .slice(0, 25)
      .map((t) => ({
        tripId: t.tripId,
        routeId: t.scopedRouteId || t.routeId,
        routeShortName: t.routeShortName,
        tripHeadsign: t.tripHeadsign,
        vehicleId: t.vehicleId,
        delaySec: t.delaySec,
        delaySeverity: t.delaySeverity,
        matchedStaticTrip: t.matchedStaticTrip,
        nextStop: t.nextStop,
      }));

    return {
      category: 'LIVE_TRANSIT_FEED' as const,
      scope,
      feedHealth: this.state.feeds.tripUpdates,
      severityDistribution,
      routeSummaries: [...summaries].sort(
        (a, b) => (b.avgDelaySeconds ?? -9999) - (a.avgDelaySeconds ?? -9999)
      ),
      topDelayedTrips: withStopDelay,
    };
  }

  public getAlerts(opts: {
    routeId?: string;
    scope?: 'manhattan' | 'all';
    activeOnly?: boolean;
    effect?: string;
    limit?: number;
  }) {
    this.recomputeDynamicFreshness();
    const scope = opts.scope || 'manhattan';
    const activeOnly = opts.activeOnly !== false;
    const limit = Math.min(500, Math.max(1, opts.limit || 100));
    const routeRef = opts.routeId ? lookupRouteRef(opts.routeId) : null;

    let items = this.state.alerts;
    if (activeOnly) {
      items = items.filter((a) => a.isActiveNow);
    }
    if (scope === 'manhattan' && !opts.routeId) {
      items = items.filter((a) => a.matchesManhattanNetwork);
    }
    if (opts.routeId) {
      const targetScoped = routeRef?.scopedId || opts.routeId;
      const targetRaw = routeRef?.rawRouteId || opts.routeId;
      items = items.filter((a) =>
        a.informedRoutes.some(
          (r) =>
            r.scopedRouteId === targetScoped ||
            r.routeId === targetRaw ||
            r.routeShortName === targetRaw
        )
      );
    }
    if (opts.effect) {
      const eff = opts.effect.toUpperCase();
      items = items.filter((a) => a.effect === eff);
    }

    return {
      category: 'LIVE_TRANSIT_FEED' as const,
      scope,
      feedHealth: this.state.feeds.alerts,
      total: items.length,
      alerts: items.slice(0, limit),
    };
  }

  public async getUnifiedRouteView(routeId: string) {
    this.recomputeDynamicFreshness();
    const network = store.getNetwork();
    const intel = store.getIntelligenceReport();
    const evalRep = store.getEvaluationReport();
    const quality = store.getQualityReport();

    const route = network?.routes?.find((r: any) => r.id === routeId || r.route_id === routeId);
    if (!route) return null;

    const obs = store.getObservationsForRoute(route.id);
    const profile = intel?.route_profiles?.find((p: any) => p.route_id === route.id) || null;
    const recentObs = obs.slice(-48);
    const latestObs = obs.length > 0 ? obs[obs.length - 1] : null;

    let forecastLayer: any = {
      layer: 'ML_PREDICTION',
      supported: false,
      modelVersion: evalRep?.model_version || null,
      selectedModel: evalRep?.selected_model || null,
      forecasts: [],
      reason: 'Forecast unavailable for this route.',
    };

    if (profile?.forecast_supported && evalRep) {
      try {
        const fcRes = await runPythonPipeline<any>([
          'forecast',
          '--base-dir',
          '.',
          '--route-id',
          route.id,
          '--issue-time',
          'latest',
          '--horizon',
          '24',
        ]);
        if (fcRes.data?.supported) {
          forecastLayer = {
            layer: 'ML_PREDICTION',
            supported: true,
            modelVersion: fcRes.data.model_version,
            selectedModel: fcRes.data.selected_model || evalRep.selected_model,
            issuedAt: fcRes.data.issue_time,
            forecasts: fcRes.data.forecasts || [],
            reason: null,
          };
        } else {
          forecastLayer.reason = fcRes.data?.reason || forecastLayer.reason;
        }
      } catch {
        forecastLayer.reason = 'Forecast pipeline unavailable.';
      }
    } else if (profile && !profile.forecast_supported) {
      forecastLayer.reason =
        profile.data_quality_warnings?.[0] ||
        'Insufficient historical ridership observations for ML forecasting.';
    }

    const liveVehicles = this.getVehicles({ routeId: route.id, scope: 'all', limit: 200 });
    const liveTrips = this.getTripUpdates({ routeId: route.id, scope: 'all', limit: 100 });
    const liveAlerts = this.getAlerts({ routeId: route.id, scope: 'all', limit: 50 });
    const routeSummary =
      this.state.routeSummaries.find((s) => s.routeId === route.id) || null;

    return {
      route: {
        id: route.id,
        routeShortName: route.route_short_name,
        routeLongName: route.route_long_name,
        agencyName: route.agency_name,
        geometry: route.geometry || [],
      },
      layers: {
        historicalObservation: {
          layer: 'HISTORICAL_OBSERVATION',
          label: 'HISTORICAL OBSERVATION',
          datasetVersion: quality?.dataset_version || null,
          sourceName:
            quality?.source_manifest?.ridership_source?.name || 'MTA Hourly Ridership',
          observedHoursCount: obs.length,
          latestTimestamp: latestObs?.timestamp || null,
          meanHourlyRidership: profile?.mean_hourly_ridership ?? null,
          peakHourRidership: profile?.peak_hour_ridership ?? null,
          recentSeries: recentObs.map((o) => ({
            timestamp: o.timestamp,
            ridership: o.ridership,
            transfers: o.transfers,
          })),
        },
        scheduledInformation: {
          layer: 'SCHEDULED_INFORMATION',
          label: 'SCHEDULED INFORMATION',
          sourceName:
            quality?.source_manifest?.gtfs_source?.name || 'Static Manhattan GTFS',
          scheduledTripsWeekday: route.scheduled_trips_weekday ?? 0,
          scheduledTripsWeekend: route.scheduled_trips_weekend ?? 0,
          serviceSpanHours: route.service_span_hours ?? 0,
          serviceFrequencyPerHour: route.service_frequency_per_hour ?? 0,
          avgTripDurationMin: route.avg_trip_duration_min ?? 0,
          stopCount: route.stop_count ?? 0,
          hourlyDepartures: route.hourly_departures || {},
        },
        mlPrediction: forecastLayer,
        liveTransitFeed: {
          layer: 'LIVE_TRANSIT_FEED',
          label: 'LIVE TRANSIT FEED',
          enabled: this.provider.isEnabled(),
          providerName: this.provider.name,
          updatedAt: this.state.updatedAt,
          feedStatus: {
            vehiclePositions: this.state.feeds.vehiclePositions.status,
            tripUpdates: this.state.feeds.tripUpdates.status,
            alerts: this.state.feeds.alerts.status,
          },
          freshness: routeSummary?.freshness || this.state.feeds.vehiclePositions.freshness,
          summary: routeSummary,
          vehicles: liveVehicles.vehicles,
          tripUpdates: liveTrips.tripUpdates,
          alerts: liveAlerts.alerts,
        },
      },
    };
  }

  public async getCorridorMapsContext(params: {
    routeId: string;
    latitude?: number;
    longitude?: number;
  }) {
    const routeRef = lookupRouteRef(params.routeId);
    if (!routeRef) {
      return { supported: false, reason: `Route '${params.routeId}' not found in static GTFS.` };
    }

    const apiKey = process.env.GEMINI_API_KEY;
    if (!apiKey || apiKey === 'MY_GEMINI_API_KEY') {
      return {
        supported: false,
        reason: 'Google Maps grounding requires GEMINI_API_KEY configured on the server.',
      };
    }

    const pt =
      params.latitude !== undefined && params.longitude !== undefined
        ? { latitude: params.latitude, longitude: params.longitude }
        : routeRef.geometry.length > 0
        ? {
            latitude: routeRef.geometry[Math.floor(routeRef.geometry.length / 2)][0],
            longitude: routeRef.geometry[Math.floor(routeRef.geometry.length / 2)][1],
          }
        : { latitude: 40.758, longitude: -73.9855 };

    const cacheKey = `${routeRef.scopedId}:${pt.latitude.toFixed(3)}:${pt.longitude.toFixed(3)}`;
    const cached = this.mapsCache.get(cacheKey);
    if (cached && cached.expiresAt > Date.now()) {
      return cached.payload;
    }

    try {
      const ai = new GoogleGenAI({
        apiKey,
        httpOptions: {
          headers: { 'User-Agent': 'aistudio-build' },
        },
      });

      const prompt = `Summarize key Manhattan transit hubs, major transfer intersections, hospitals/campuses, and arterial corridor landmarks along NYC bus route ${routeRef.shortName} (${routeRef.longName}) near (${pt.latitude.toFixed(4)}, ${pt.longitude.toFixed(4)}). Keep it concise and factual for transit operations planners.`;

      const response = await ai.models.generateContent({
        model: 'gemini-4-hydrogen',
        contents: prompt,
        config: {
          tools: [{ googleMaps: {} }],
          toolConfig: {
            retrievalConfig: {
              latLng: {
                latitude: pt.latitude,
                longitude: pt.longitude,
              },
            },
          },
        },
      });

      const chunks = (response as any)?.candidates?.[0]?.groundingMetadata?.groundingChunks || [];
      const places: Array<{ title: string; uri: string; snippet?: string }> = [];
      for (const ch of chunks) {
        if (ch?.maps?.uri) {
          const snippets = ch.maps.placeAnswerSources?.reviewSnippets;
          places.push({
            title: String(ch.maps.title || 'Google Maps Place'),
            uri: String(ch.maps.uri),
            snippet: Array.isArray(snippets) && snippets[0]?.content ? String(snippets[0].content) : undefined,
          });
        }
      }

      const payload = {
        supported: true,
        routeId: routeRef.scopedId,
        routeShortName: routeRef.shortName,
        coordinates: pt,
        summaryMarkdown: response.text || '',
        places,
        generatedAt: new Date().toISOString(),
      };

      this.mapsCache.set(cacheKey, { expiresAt: Date.now() + 10 * 60 * 1000, payload });
      return payload;
    } catch (err: any) {
      return {
        supported: false,
        reason: `Google Maps grounding request failed: ${err?.message || 'Unavailable'}`,
      };
    }
  }
}

export const realtimeTransitService = new RealtimeTransitService();
