import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import fs from 'fs';
import os from 'os';
import path from 'path';
import type { AddressInfo } from 'net';
import type http from 'http';

let tempDbDir: string;
let server: http.Server;
let baseUrl: string;
let authToken: string;

beforeAll(async () => {
  tempDbDir = fs.mkdtempSync(path.join(os.tmpdir(), 'routeranker-vitest-db-'));
  process.env.ROUTERANKER_DB_DIR = tempDbDir;
  const { createApp } = await import('../src/app.ts');
  const app = createApp();
  await new Promise<void>((resolve) => {
    server = app.listen(0, '127.0.0.1', () => {
      const addr = server.address() as AddressInfo;
      baseUrl = `http://127.0.0.1:${addr.port}`;
      resolve();
    });
  });
});

afterAll(async () => {
  await new Promise<void>((resolve, reject) => {
    server.close((err) => (err ? reject(err) : resolve()));
  });
  if (tempDbDir && fs.existsSync(tempDbDir)) {
    fs.rmSync(tempDbDir, { recursive: true, force: true });
  }
});

describe('RouteRanker REST API Integration', () => {
  it('returns network summary, analytics overview, and full untruncated route catalog', async () => {
    const res = await fetch(`${baseUrl}/api/network/summary`);
    expect(res.status).toBe(200);
    const data = await res.json();
    expect(data.totalRoutes).toBeGreaterThan(200);
    expect(data.totalStops).toBeGreaterThan(0);

    const ov = await fetch(`${baseUrl}/api/analytics/overview`);
    expect(ov.status).toBe(200);
    const ovData = await ov.json();
    expect(ovData.kpis.totalRoutes).toBe(data.totalRoutes);
    expect(ovData.kpis.avgHourlyRidership).toBeGreaterThan(0);
    expect(ovData.dataQualityIndicators).toBeTruthy();

    const fullCatalog = await fetch(`${baseUrl}/api/routes?limit=500`);
    expect(fullCatalog.status).toBe(200);
    const catalogData = await fullCatalog.json();
    expect(catalogData.total).toBe(data.totalRoutes);
    expect(catalogData.routes.length).toBe(data.totalRoutes);
  });

  it('returns ordered stopSequence and GTFS quality flags on route detail', async () => {
    const routesRes = await fetch(`${baseUrl}/api/routes?onlyObserved=true&limit=10`);
    const routesBody = await routesRes.json();
    const first = routesBody.routes[0];
    const detailRes = await fetch(`${baseUrl}/api/routes/${encodeURIComponent(first.id)}`);
    expect(detailRes.status).toBe(200);
    const detail = await detailRes.json();
    expect(Array.isArray(detail.stopSequence)).toBe(true);
    expect(detail.stopSequence.length).toBeGreaterThan(0);
    expect(detail.stopSequence[0].sequence).toBe(1);
    expect(Array.isArray(detail.gtfsQualityWarnings)).toBe(true);
  });

  it('enforces authentication on protected mutations and issues JWT on register/login', async () => {
    const unauth = await fetch(`${baseUrl}/api/optimization/scenarios`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: 'Unauth test' }),
    });
    expect(unauth.status).toBe(401);

    const email = `vitest-${Date.now()}@routeranker.local`;
    const reg = await fetch(`${baseUrl}/api/auth/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        email,
        password: 'TestPassword123!',
        displayName: 'Vitest Planner',
      }),
    });
    expect(reg.status).toBe(201);
    const regBody = await reg.json();
    expect(regBody.token).toBeTruthy();
    authToken = regBody.token;

    const me = await fetch(`${baseUrl}/api/auth/me`, {
      headers: { Authorization: `Bearer ${authToken}` },
    });
    expect(me.status).toBe(200);
    const meBody = await me.json();
    expect(meBody.user.email).toBe(email);
  });

  it('computes exact scenario arithmetic, omits ownerEmail publicly, and allows owner delete', async () => {
    const routesRes = await fetch(`${baseUrl}/api/routes?onlyObserved=true&limit=5`);
    const routesBody = await routesRes.json();
    const targetRoute = routesBody.routes[0];

    const createRes = await fetch(`${baseUrl}/api/optimization/scenarios`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${authToken}`,
      },
      body: JSON.stringify({
        name: 'Vitest Frequency +20%',
        routeId: targetRoute.id,
        baselineDate: '2026-10-20',
        baselineDemand: 2400,
        scheduledTrips: 80,
        avgTripDurationMinutes: 45,
        proposedTrips: 96,
        hypotheticalDemandChangePct: 0,
        assumptions: 'Demand held constant for frequency test.',
      }),
    });
    expect(createRes.status).toBe(201);
    const { scenario } = await createRes.json();
    expect(scenario.ownerEmail).toBeUndefined();
    expect(scenario.baselineServiceHours).toBe(60);
    expect(scenario.scenarioServiceHours).toBe(72);
    expect(scenario.baselineRidesPerTrip).toBe(30);
    expect(scenario.scenarioRidesPerTrip).toBe(25);
    expect(scenario.category).toBe('SCENARIO');
    expect(scenario.baselineHeadwayMin).toBeGreaterThan(0);

    const listRes = await fetch(`${baseUrl}/api/optimization/scenarios`);
    const listData = await listRes.json();
    expect(listData.scenarios.some((s: any) => s.id === scenario.id && s.ownerEmail === undefined)).toBe(true);

    const delRes = await fetch(`${baseUrl}/api/optimization/scenarios/${scenario.id}`, {
      method: 'DELETE',
      headers: { Authorization: `Bearer ${authToken}` },
    });
    expect(delRes.status).toBe(200);
  });

  it('supports leakage-free historical replay session create, advance, and reset', async () => {
    const routesRes = await fetch(`${baseUrl}/api/routes?limit=50`);
    const routesBody = await routesRes.json();
    const supportedRoute = routesBody.routes.find((r: any) => r.forecast_supported);
    expect(supportedRoute).toBeTruthy();

    const createRes = await fetch(`${baseUrl}/api/replay/sessions`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${authToken}`,
      },
      body: JSON.stringify({ routeId: supportedRoute.id, speed: 2, windowHours: 48 }),
    });
    expect(createRes.status).toBe(201);
    const { session } = await createRes.json();
    expect(session.status).toBe('paused');
    expect(session.totalSteps).toBe(48);
    const firstHiddenStep = session.steps[session.currentIndex + 1];
    expect(firstHiddenStep.revealed).toBe(false);
    expect(firstHiddenStep.observedRidership).toBeNull();

    const advRes = await fetch(`${baseUrl}/api/replay/sessions/${session.id}/advance`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${authToken}` },
    });
    expect(advRes.status).toBe(200);
    const { session: advanced } = await advRes.json();
    expect(advanced.currentIndex).toBe(session.currentIndex + 1);
    expect(advanced.steps[advanced.currentIndex].revealed).toBe(true);
    expect(advanced.steps[advanced.currentIndex].observedRidership).not.toBeNull();
    expect(advanced.revealedMetrics.nEvaluated).toBeGreaterThanOrEqual(1);

    const resetRes = await fetch(`${baseUrl}/api/replay/sessions/${session.id}/reset`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${authToken}` },
    });
    expect(resetRes.status).toBe(200);
    const { session: reset } = await resetRes.json();
    expect(reset.status).toBe('paused');
  });

  it('supports latest forward forecasts and handles unsupported routes gracefully', async () => {
    const routesRes = await fetch(`${baseUrl}/api/routes?limit=500`);
    const routesBody = await routesRes.json();
    const supported = routesBody.routes.find((r: any) => r.forecast_supported);
    if (supported) {
      const latestFcRes = await fetch(`${baseUrl}/api/ml/forecast`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ routeId: supported.id, issueTime: 'latest', horizonHours: 12 }),
      });
      expect(latestFcRes.status).toBe(200);
      const latestBody = await latestFcRes.json();
      expect(latestBody.supported).toBe(true);
      expect(latestBody.issue_mode).toBe('latest');
      expect(latestBody.forecasts.length).toBe(12);
    }

    const unsupported = routesBody.routes.find((r: any) => !r.forecast_supported);
    if (unsupported) {
      const fcRes = await fetch(`${baseUrl}/api/ml/forecast`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ routeId: unsupported.id, horizonHours: 12 }),
      });
      expect(fcRes.status).toBe(200);
      const fcBody = await fcRes.json();
      expect(fcBody.supported).toBe(false);
      expect(fcBody.reason).toBeTruthy();
    }
  }, 15_000);
});
