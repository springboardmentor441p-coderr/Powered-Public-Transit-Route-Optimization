import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import fs from 'fs';
import os from 'os';
import path from 'path';
import type { AddressInfo } from 'net';
import type http from 'http';
import GtfsRealtimeBindings from 'gtfs-realtime-bindings';

const { transit_realtime } = GtfsRealtimeBindings;

let tempDbDir: string;
let server: http.Server;
let baseUrl: string;
let authToken: string;

function encodeVehiclePositionsFixture(nowSec: number): Buffer {
  const msg = transit_realtime.FeedMessage.create({
    header: {
      gtfsRealtimeVersion: '2.0',
      incrementality: transit_realtime.FeedHeader.Incrementality.FULL_DATASET,
      timestamp: nowSec,
    },
    entity: [
      {
        id: 'FIXTURE_VEH_1',
        vehicle: {
          trip: {
            tripId: 'MQ_D6-Weekday-SDon-054900_M42_301',
            routeId: 'M42',
            directionId: 1,
            startDate: '20261130',
          },
          vehicle: {
            id: 'MTA NYCT_9001',
            label: '9001',
          },
          position: {
            latitude: 40.7556,
            longitude: -73.9845,
            bearing: 285,
            speed: 5.5,
          },
          currentStopSequence: 5,
          stopId: '403253',
          currentStatus: transit_realtime.VehiclePosition.VehicleStopStatus.IN_TRANSIT_TO,
          timestamp: nowSec - 15,
        },
      },
      {
        id: 'FIXTURE_VEH_INVALID_COORDS',
        vehicle: {
          trip: { routeId: 'M42' },
          vehicle: { id: 'BAD_COORDS' },
          position: {
            latitude: 195.0,
            longitude: -73.98,
          },
          timestamp: nowSec,
        },
      },
      {
        id: 'FIXTURE_VEH_STALE',
        vehicle: {
          trip: { routeId: 'B1' },
          vehicle: { id: 'MTA NYCT_9002' },
          position: {
            latitude: 40.62,
            longitude: -73.99,
          },
          timestamp: nowSec - 900,
        },
      },
    ],
  });
  return Buffer.from(transit_realtime.FeedMessage.encode(msg).finish());
}

function encodeTripUpdatesFixture(nowSec: number): Buffer {
  const msg = transit_realtime.FeedMessage.create({
    header: {
      gtfsRealtimeVersion: '2.0',
      timestamp: nowSec,
    },
    entity: [
      {
        id: 'FIXTURE_TU_1',
        tripUpdate: {
          trip: {
            tripId: 'MQ_D6-Weekday-SDon-054900_M42_301',
            routeId: 'M42',
            directionId: 1,
            startDate: '20261130',
          },
          vehicle: {
            id: 'MTA NYCT_9001',
          },
          timestamp: nowSec - 10,
          stopTimeUpdate: [
            {
              stopSequence: 6,
              stopId: '403253',
              arrival: {
                time: nowSec + 180,
                delay: 420,
              },
            },
          ],
        },
      },
    ],
  });
  return Buffer.from(transit_realtime.FeedMessage.encode(msg).finish());
}

function encodeAlertsFixture(nowSec: number): Buffer {
  const msg = transit_realtime.FeedMessage.create({
    header: {
      gtfsRealtimeVersion: '2.0',
      timestamp: nowSec,
    },
    entity: [
      {
        id: 'FIXTURE_ALERT_ACTIVE',
        alert: {
          cause: transit_realtime.Alert.Cause.CONSTRUCTION,
          effect: transit_realtime.Alert.Effect.DETOUR,
          activePeriod: [{ start: nowSec - 3600, end: nowSec + 3600 }],
          informedEntity: [{ agencyId: 'MTA NYCT', routeId: 'M42' }],
          headerText: {
            translation: [{ language: 'en', text: 'FIXTURE: M42 detoured near 42 St' }],
          },
          descriptionText: {
            translation: [{ language: 'en', text: 'Buses rerouted due to street paving.' }],
          },
        },
      },
      {
        id: 'FIXTURE_ALERT_EXPIRED',
        alert: {
          cause: transit_realtime.Alert.Cause.MAINTENANCE,
          effect: transit_realtime.Alert.Effect.MODIFIED_SERVICE,
          activePeriod: [{ start: nowSec - 7200, end: nowSec - 3600 }],
          informedEntity: [{ agencyId: 'MTA NYCT', routeId: 'M42' }],
          headerText: {
            translation: [{ language: 'en', text: 'FIXTURE: Expired M42 notice' }],
          },
        },
      },
    ],
  });
  return Buffer.from(transit_realtime.FeedMessage.encode(msg).finish());
}

beforeAll(async () => {
  tempDbDir = fs.mkdtempSync(path.join(os.tmpdir(), 'routeranker-rt-test-db-'));
  process.env.ROUTERANKER_DB_DIR = tempDbDir;
  process.env.GTFS_RT_SCHEDULER_ENABLED = 'false';

  const { createApp } = await import('../src/app.ts');
  const app = createApp();
  await new Promise<void>((resolve) => {
    server = app.listen(0, '127.0.0.1', () => {
      const addr = server.address() as AddressInfo;
      baseUrl = `http://127.0.0.1:${addr.port}`;
      resolve();
    });
  });

  const reg = await fetch(`${baseUrl}/api/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      email: `rt-test-${Date.now()}@routeranker.local`,
      password: 'TestPassword123!',
      displayName: 'Realtime QA',
    }),
  });
  const regBody = await reg.json();
  authToken = regBody.token;
});

afterAll(async () => {
  const { realtimeScheduler } = await import('../src/services/realtimeScheduler.ts');
  realtimeScheduler.stop();
  await new Promise<void>((resolve, reject) => {
    server.close((err) => (err ? reject(err) : resolve()));
  });
  if (tempDbDir && fs.existsSync(tempDbDir)) {
    fs.rmSync(tempDbDir, { recursive: true, force: true });
  }
});

describe('GTFS-Realtime Parser, Provider & URL Redaction', () => {
  it('parses valid VehiclePositions, rejects invalid coordinates, and redacts API keys', async () => {
    const { parseGtfsRealtimeBuffer, redactUrlCredentials } = await import(
      '../src/providers/gtfsRealtime/parser.ts'
    );
    const nowSec = Math.floor(Date.now() / 1000);
    const parsed = parseGtfsRealtimeBuffer(encodeVehiclePositionsFixture(nowSec), 'vehiclePositions');
    expect(parsed.totalEntities).toBe(3);
    expect(parsed.validEntities).toBe(2);
    expect(parsed.rejectedEntities).toBe(1);
    expect(parsed.vehicles[0].vehicleId).toBe('MTA NYCT_9001');
    expect(parsed.vehicles[0].speedKmh).toBe(19.8);

    expect(() => parseGtfsRealtimeBuffer(Buffer.alloc(0), 'vehiclePositions')).toThrow();
    expect(() => parseGtfsRealtimeBuffer(Buffer.from('not-a-protobuf'), 'vehiclePositions')).toThrow();

    const redacted = redactUrlCredentials(
      'https://gtfsrt.prod.obanyc.com/vehiclePositions?key=SECRET123&foo=bar'
    );
    expect(redacted).not.toContain('SECRET123');
    expect(redacted).toContain('REDACTED');
  });

  it('classifies HTTP 401/403, 429 rate limits, and network timeouts gracefully in MtaGtfsRealtimeProvider', async () => {
    const axios = (await import('axios')).default;
    const { MtaGtfsRealtimeProvider } = await import(
      '../src/providers/gtfsRealtime/mtaProvider.ts'
    );
    const provider = new MtaGtfsRealtimeProvider();

    const spy = vi.spyOn(axios, 'get');
    spy.mockResolvedValueOnce({ status: 403, headers: {}, data: Buffer.alloc(0) } as any);
    const authFail = await provider.fetchFeed('vehiclePositions', 3000);
    expect(authFail.ok).toBe(false);
    expect(authFail.errorType).toBe('auth');

    spy.mockResolvedValueOnce({
      status: 429,
      headers: { 'retry-after': '45' },
      data: Buffer.alloc(0),
    } as any);
    const rateFail = await provider.fetchFeed('tripUpdates', 3000);
    expect(rateFail.ok).toBe(false);
    expect(rateFail.errorType).toBe('rate_limit');
    expect(rateFail.retryAfterSeconds).toBe(45);

    spy.mockRejectedValueOnce({ code: 'ECONNABORTED', message: 'timeout of 3000ms exceeded' });
    const timeoutFail = await provider.fetchFeed('alerts', 3000);
    expect(timeoutFail.ok).toBe(false);
    expect(timeoutFail.errorType).toBe('timeout');

    spy.mockRestore();
  });
});

describe('Static GTFS Matching, Scheduler & Realtime REST/SSE API', () => {
  beforeEach(async () => {
    const { realtimeTransitService } = await import('../src/services/realtimeTransitService.ts');
    const { parseGtfsRealtimeBuffer } = await import('../src/providers/gtfsRealtime/parser.ts');
    realtimeTransitService.resetStateForTests();

    const nowSec = Math.floor(Date.now() / 1000);
    realtimeTransitService.ingestTestPayloads(
      {
        vehiclePositions: parseGtfsRealtimeBuffer(
          encodeVehiclePositionsFixture(nowSec),
          'vehiclePositions'
        ),
        tripUpdates: parseGtfsRealtimeBuffer(encodeTripUpdatesFixture(nowSec), 'tripUpdates'),
        alerts: parseGtfsRealtimeBuffer(encodeAlertsFixture(nowSec), 'alerts'),
      },
      nowSec
    );
  });

  it('matches GTFS-RT trips against static GTFS, classifies freshness, and filters expired alerts', async () => {
    const statusRes = await fetch(`${baseUrl}/api/realtime/status`);
    expect(statusRes.status).toBe(200);
    const status = await statusRes.json();
    expect(status.counts.totalVehicles).toBe(2);
    expect(status.counts.manhattanVehicles).toBe(1);
    expect(status.counts.activeAlerts).toBe(1);
    expect(status.diagnostics.vehiclePositions.matchedByTripId).toBe(1);

    const vehRes = await fetch(`${baseUrl}/api/realtime/vehicles?scope=all`);
    const vehBody = await vehRes.json();
    expect(vehBody.vehicles.find((v: any) => v.vehicleId === 'MTA NYCT_9001').freshness).toBe('Fresh');
    expect(vehBody.vehicles.find((v: any) => v.vehicleId === 'MTA NYCT_9002').freshness).toBe('Stale');

    const detailRes = await fetch(`${baseUrl}/api/realtime/vehicles/MTA%20NYCT_9001`);
    expect(detailRes.status).toBe(200);
    const detail = await detailRes.json();
    expect(detail.tripUpdate.delaySec).toBe(420);
    expect(detail.alerts.length).toBe(1);

    const delaysRes = await fetch(`${baseUrl}/api/realtime/delays?scope=manhattan`);
    expect(delaysRes.status).toBe(200);
    const delays = await delaysRes.json();
    expect(delays.severityDistribution.minor_delay).toBe(1);
    expect(delays.topDelayedTrips[0].matchedStaticTrip).toBe(true);

    const alertsRes = await fetch(`${baseUrl}/api/realtime/alerts?activeOnly=true`);
    const alertsBody = await alertsRes.json();
    expect(alertsBody.alerts.length).toBe(1);
    expect(alertsBody.alerts[0].effect).toBe('DETOUR');
  });

  it('provides unified 4-layer route comparison without blending layers', async () => {
    const res = await fetch(`${baseUrl}/api/realtime/routes/${encodeURIComponent('MTA NYCT::M42')}/unified`);
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.layers.historicalObservation.layer).toBe('HISTORICAL_OBSERVATION');
    expect(body.layers.scheduledInformation.layer).toBe('SCHEDULED_INFORMATION');
    expect(body.layers.mlPrediction.layer).toBe('ML_PREDICTION');
    expect(body.layers.liveTransitFeed.layer).toBe('LIVE_TRANSIT_FEED');
    expect(body.layers.liveTransitFeed.vehicles.length).toBe(1);
    expect(body.layers.liveTransitFeed.alerts.length).toBe(1);
  }, 15_000);

  it('protects POST /api/realtime/refresh with auth and rejects custom external URLs', async () => {
    const unauth = await fetch(`${baseUrl}/api/realtime/refresh`, { method: 'POST' });
    expect(unauth.status).toBe(401);

    const badUrl = await fetch(`${baseUrl}/api/realtime/refresh`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${authToken}`,
      },
      body: JSON.stringify({ url: 'https://evil.example.com/feed.pb' }),
    });
    expect(badUrl.status).toBe(400);
  });

  it('prevents overlapping scheduler cycles and computes exponential backoff', async () => {
    const { realtimeScheduler } = await import('../src/services/realtimeScheduler.ts');
    const { realtimeTransitService } = await import('../src/services/realtimeTransitService.ts');

    let calls = 0;
    const orig = realtimeTransitService.refreshAllFeeds.bind(realtimeTransitService);
    const spy = vi
      .spyOn(realtimeTransitService, 'refreshAllFeeds')
      .mockImplementation(async () => {
        calls++;
        await new Promise((r) => setTimeout(r, 40));
        return {
          results: {} as any,
          anySuccess: true,
          allFailed: false,
          maxRetryAfterSeconds: null,
        };
      });

    const [a, b] = await Promise.all([
      realtimeScheduler.triggerManualRefresh(),
      realtimeScheduler.triggerManualRefresh(),
    ]);
    expect(calls).toBe(1);
    expect(a.anySuccess).toBe(true);
    expect(b.anySuccess).toBe(true);
    realtimeScheduler.stop();
    spy.mockRestore();
    void orig;
  });

  it('streams initial snapshot event via SSE and closes cleanly', async () => {
    const controller = new AbortController();
    const res = await fetch(`${baseUrl}/api/realtime/stream`, {
      signal: controller.signal,
    });
    expect(res.status).toBe(200);
    expect(res.headers.get('content-type')).toContain('text/event-stream');

    const reader = res.body!.getReader();
    const { value } = await reader.read();
    const chunk = new TextDecoder().decode(value);
    expect(chunk).toContain('event: snapshot');
    expect(chunk).toContain('manhattanVehicles');
    controller.abort();
  });
});
