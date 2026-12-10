import crypto from 'crypto';
import {
  ReplayStepRecord,
  StoredReplaySession,
  StoredScenario,
  store,
} from '../repositories/store.ts';
import { HttpError } from '../middleware/errorHandler.ts';
import { runPythonPipeline } from './pythonBridge.ts';

export interface ScenarioCalculationInput {
  name: string;
  routeId: string;
  baselineDate: string;
  baselineDemand: number;
  scheduledTrips: number;
  avgTripDurationMinutes: number;
  proposedTrips: number;
  hypotheticalDemandChangePct: number;
  assumptions: string;
}

export function sanitizeScenario<T extends { ownerEmail?: string }>(scenario: T): Omit<T, 'ownerEmail'> {
  const { ownerEmail: _omitted, ...safe } = scenario;
  return safe;
}

export function calculateScenarioMetrics(
  input: ScenarioCalculationInput,
  ownerId: string
): StoredScenario {
  const network = store.getNetwork();
  const route = network?.routes?.find((r: any) => r.id === input.routeId);
  if (!route) {
    throw new HttpError(404, `Route '${input.routeId}' not found in active network.`);
  }
  const quality = store.getQualityReport();
  const datasetVersion = quality?.dataset_version || 'unknown';

  const baselineServiceHours = (input.scheduledTrips * input.avgTripDurationMinutes) / 60;
  const scenarioServiceHours = (input.proposedTrips * input.avgTripDurationMinutes) / 60;

  const scenarioDemand = input.baselineDemand * (1 + input.hypotheticalDemandChangePct / 100);

  const baselineRidesPerTrip = input.baselineDemand / input.scheduledTrips;
  const scenarioRidesPerTrip = scenarioDemand / input.proposedTrips;

  const baselineRidesPerHour = baselineServiceHours > 0 ? input.baselineDemand / baselineServiceHours : 0;
  const scenarioRidesPerHour = scenarioServiceHours > 0 ? scenarioDemand / scenarioServiceHours : 0;

  const spanMinutes = Number(route.service_span_hours || 0) > 0 ? Number(route.service_span_hours) * 60 : 18 * 60;
  const baselineHeadwayMin = Number((spanMinutes / input.scheduledTrips).toFixed(1));
  const scenarioHeadwayMin = Number((spanMinutes / input.proposedTrips).toFixed(1));
  const headwayDeltaMin = Number((scenarioHeadwayMin - baselineHeadwayMin).toFixed(1));

  const constraintWarnings: string[] = [];
  const tripRatio = input.proposedTrips / input.scheduledTrips;
  if (tripRatio > 1.35) {
    constraintWarnings.push(
      `+${((tripRatio - 1) * 100).toFixed(0)}% trip increase requires additional peak vehicle blocks, operator shifts, and terminal layover capacity not modeled in GTFS.`
    );
  } else if (tripRatio < 0.75) {
    constraintWarnings.push(
      `${((tripRatio - 1) * 100).toFixed(0)}% trip reduction widens average headway to ~${scenarioHeadwayMin} min; verify policy headway and accessibility floors.`
    );
  }
  if (scenarioHeadwayMin < 4) {
    constraintWarnings.push(
      `Implied ~${scenarioHeadwayMin} min corridor headway elevates bus-bunching and terminal saturation risk without signal priority.`
    );
  }
  if (Math.abs(input.hypotheticalDemandChangePct) > 0) {
    constraintWarnings.push(
      `Demand shift (${input.hypotheticalDemandChangePct >= 0 ? '+' : ''}${input.hypotheticalDemandChangePct}%) is a user-supplied scenario assumption, not an estimated price/service elasticity.`
    );
  }

  const pct = (base: number, next: number) =>
    base === 0 ? 0 : Number((((next - base) / base) * 100).toFixed(2));

  return {
    id: `scn_${crypto.randomUUID().slice(0, 12)}`,
    ownerId,
    name: input.name,
    agencyId: route.agency_id,
    routeId: route.id,
    routeShortName: route.route_short_name,
    baselineDate: input.baselineDate,
    baselineDemand: Number(input.baselineDemand.toFixed(2)),
    scheduledTrips: Number(input.scheduledTrips.toFixed(2)),
    avgTripDurationMinutes: Number(input.avgTripDurationMinutes.toFixed(2)),
    proposedTrips: Number(input.proposedTrips.toFixed(2)),
    hypotheticalDemandChangePct: Number(input.hypotheticalDemandChangePct.toFixed(2)),
    scenarioDemand: Number(scenarioDemand.toFixed(2)),
    baselineServiceHours: Number(baselineServiceHours.toFixed(2)),
    scenarioServiceHours: Number(scenarioServiceHours.toFixed(2)),
    baselineRidesPerTrip: Number(baselineRidesPerTrip.toFixed(2)),
    scenarioRidesPerTrip: Number(scenarioRidesPerTrip.toFixed(2)),
    baselineRidesPerHour: Number(baselineRidesPerHour.toFixed(2)),
    scenarioRidesPerHour: Number(scenarioRidesPerHour.toFixed(2)),
    baselineHeadwayMin,
    scenarioHeadwayMin,
    headwayDeltaMin,
    constraintWarnings,
    deltas: {
      tripsDiff: Number((input.proposedTrips - input.scheduledTrips).toFixed(2)),
      tripsPct: pct(input.scheduledTrips, input.proposedTrips),
      serviceHoursDiff: Number((scenarioServiceHours - baselineServiceHours).toFixed(2)),
      serviceHoursPct: pct(baselineServiceHours, scenarioServiceHours),
      ridesPerTripDiff: Number((scenarioRidesPerTrip - baselineRidesPerTrip).toFixed(2)),
      ridesPerTripPct: pct(baselineRidesPerTrip, scenarioRidesPerTrip),
      ridesPerHourDiff: Number((scenarioRidesPerHour - baselineRidesPerHour).toFixed(2)),
      ridesPerHourPct: pct(baselineRidesPerHour, scenarioRidesPerHour),
    },
    category: 'SCENARIO',
    dataSource: quality?.source_manifest?.ridership_source?.name || 'GTFS + MTA Ridership',
    datasetVersion,
    assumptions: input.assumptions,
    createdAt: new Date().toISOString(),
  };
}

export function compareRoutes(routeIds: string[]) {
  const network = store.getNetwork();
  const intel = store.getIntelligenceReport();
  if (!network) {
    throw new HttpError(404, 'No processed transit network found.');
  }

  const selectedRoutes = routeIds.map((rid) => {
    const r = network.routes.find((item: any) => item.id === rid);
    if (!r) {
      throw new HttpError(404, `Route '${rid}' not found.`);
    }
    const profile = intel?.route_profiles?.find((p: any) => p.route_id === rid) || null;
    const obs = store.getObservationsForRoute(rid);
    return { route: r, profile, obs };
  });

  // Pairwise stop overlap & corridor merge review evaluation
  const pairwise = [];
  for (let i = 0; i < selectedRoutes.length; i++) {
    for (let j = i + 1; j < selectedRoutes.length; j++) {
      const a = selectedRoutes[i].route;
      const b = selectedRoutes[j].route;
      const setA = new Set<string>(a.stop_ids || []);
      const setB = new Set<string>(b.stop_ids || []);
      const sharedStops = [...setA].filter((s) => setB.has(s));
      const unionSize = new Set([...setA, ...setB]).size;
      const jaccard = unionSize > 0 ? sharedStops.length / unionSize : 0;
      const exclusiveA = setA.size - sharedStops.length;
      const exclusiveB = setB.size - sharedStops.length;

      const commonDirs = (a.directions || []).filter((d: string) => (b.directions || []).includes(d));
      const spanDiff = Math.abs((a.service_span_hours || 0) - (b.service_span_hours || 0));

      const mergeReview = {
        corridor_duplication_candidate: jaccard >= 0.35 && commonDirs.length > 0,
        shared_stop_count: sharedStops.length,
        jaccard_similarity: Number(jaccard.toFixed(4)),
        exclusive_stops_a: exclusiveA,
        exclusive_stops_b: exclusiveB,
        common_directions: commonDirs,
        service_span_gap_hours: Number(spanDiff.toFixed(2)),
        caution:
          'Shared stops alone do not justify merging routes. Operational feasibility requires stop-sequence alignment, exclusive-coverage walking access analysis, transfer penalty modeling, and fleet/layover constraints.',
      };

      pairwise.push({
        route_a: a.id,
        route_a_short: a.route_short_name,
        route_b: b.id,
        route_b_short: b.route_short_name,
        shared_stop_ids: sharedStops,
        merge_review: mergeReview,
      });
    }
  }

  return {
    routes: selectedRoutes.map(({ route, profile, obs }) => ({
      id: route.id,
      agency_id: route.agency_id,
      route_short_name: route.route_short_name,
      route_long_name: route.route_long_name,
      stop_count: route.stop_count,
      route_length_km: route.route_length_km,
      scheduled_trips_weekday: route.scheduled_trips_weekday,
      scheduled_service_hours_weekday: route.scheduled_service_hours_weekday,
      service_frequency_per_hour: route.service_frequency_per_hour,
      shared_stop_pct: route.shared_stop_pct,
      geometry: route.geometry,
      profile,
      hourly_series: obs.slice(-72).map((o) => ({
        timestamp: o.timestamp,
        ridership: o.ridership,
      })),
    })),
    pairwise,
  };
}

function computeRevealedReplayMetrics(steps: ReplayStepRecord[]) {
  const evalSteps = steps.filter(
    (s) => s.revealed && s.observedRidership !== null && s.predictedRidership !== null
  );
  if (evalSteps.length === 0) {
    return { nEvaluated: 0, mae: null, wape: null };
  }
  let absSum = 0;
  let actualSum = 0;
  for (const s of evalSteps) {
    absSum += Math.abs((s.observedRidership as number) - (s.predictedRidership as number));
    actualSum += Math.abs(s.observedRidership as number);
  }
  return {
    nEvaluated: evalSteps.length,
    mae: Number((absSum / evalSteps.length).toFixed(2)),
    wape: actualSum > 0 ? Number(((absSum / actualSum) * 100).toFixed(2)) : null,
  };
}

export async function createReplaySession(
  routeId: string,
  ownerId: string,
  speed = 1,
  startIndex?: number,
  options?: { startTime?: string; windowHours?: number; scenarioId?: string }
): Promise<StoredReplaySession> {
  const network = store.getNetwork();
  const route = network?.routes?.find((r: any) => r.id === routeId);
  if (!route) {
    throw new HttpError(404, `Route '${routeId}' not found.`);
  }

  const obs = store.getObservationsForRoute(routeId);
  if (obs.length < 30) {
    throw new HttpError(
      400,
      `Historical replay requires at least 30 hourly observations for route '${route.route_short_name}' (found ${obs.length}).`
    );
  }

  const windowHours = Math.min(obs.length, Math.max(30, options?.windowHours || 72));
  let windowObs = obs.slice(-windowHours);
  if (options?.startTime) {
    const startIdx = obs.findIndex((o) => o.timestamp >= options.startTime!);
    if (startIdx >= 0 && obs.length - startIdx >= 30) {
      windowObs = obs.slice(startIdx, startIdx + windowHours);
    }
  }

  const splitIdx = Math.min(Math.max(24, startIndex || Math.floor(windowObs.length / 2)), windowObs.length - 6);
  const issueTimeIso = windowObs[splitIdx - 1].timestamp;
  const horizon = windowObs.length - splitIdx;

  let scenarioRef: StoredReplaySession['scenarioReference'] = null;
  if (options?.scenarioId) {
    const scn = store.getScenarios().find((s) => s.id === options.scenarioId);
    if (scn) {
      scenarioRef = {
        scenarioId: scn.id,
        scenarioName: scn.name,
        tripScaleFactor: scn.scheduledTrips > 0 ? Number((scn.proposedTrips / scn.scheduledTrips).toFixed(3)) : 1,
        demandScaleFactor: Number((1 + (scn.hypotheticalDemandChangePct || 0) / 100).toFixed(3)),
        category: 'SCENARIO',
      };
    }
  }

  let forecastByTs = new Map<string, number>();
  let modelVersion = 'unavailable';
  try {
    const fcRes = await runPythonPipeline<any>([
      'forecast',
      '--base-dir',
      '.',
      '--route-id',
      routeId,
      '--issue-time',
      issueTimeIso,
      '--horizon',
      String(horizon),
    ]);
    if (fcRes.data?.supported) {
      modelVersion = fcRes.data.model_version || 'trained';
      for (const f of fcRes.data.forecasts || []) {
        forecastByTs.set(f.timestamp, f.predicted_ridership);
      }
    }
  } catch {
    // Allow replay of observed history even if forecast model isn't trained yet
  }

  const quality = store.getQualityReport();
  const steps: ReplayStepRecord[] = windowObs.map((row, idx) => {
    const revealed = idx < splitIdx;
    const pred = forecastByTs.get(row.timestamp) ?? null;
    const scenarioVal =
      pred !== null && scenarioRef
        ? Number((pred * scenarioRef.demandScaleFactor).toFixed(2))
        : null;
    return {
      index: idx,
      timestamp: row.timestamp,
      observedRidership: revealed ? row.ridership : null,
      transfers: revealed ? row.transfers : null,
      predictedRidership: pred,
      scenarioRidership: scenarioVal,
      forecastIssuedAt: pred !== null ? issueTimeIso : null,
      revealed,
      category: revealed ? 'OBSERVED' : 'PREDICTED',
    };
  });

  const session: StoredReplaySession = {
    id: `rep_${crypto.randomUUID().slice(0, 12)}`,
    ownerId,
    routeId,
    routeShortName: route.route_short_name,
    datasetVersion: quality?.dataset_version || 'unknown',
    modelVersion,
    status: 'paused',
    speed,
    currentIndex: splitIdx - 1,
    totalSteps: steps.length,
    currentTime: steps[splitIdx - 1].timestamp,
    startTime: steps[0].timestamp,
    endTime: steps[steps.length - 1].timestamp,
    scenarioReference: scenarioRef,
    revealedMetrics: computeRevealedReplayMetrics(steps),
    steps,
    createdAt: new Date().toISOString(),
    updatedAt: new Date().toISOString(),
  };

  const all = store.getReplaySessions();
  all.unshift(session);
  store.saveReplaySessions(all.slice(0, 50));
  return session;
}

export function advanceReplaySession(sessionId: string, ownerId: string): StoredReplaySession {
  const all = store.getReplaySessions();
  const idx = all.findIndex((s) => s.id === sessionId);
  if (idx === -1) throw new HttpError(404, 'Replay session not found.');
  const session = all[idx];
  if (session.ownerId !== ownerId && session.ownerId !== 'public') {
    throw new HttpError(403, 'Not authorized to modify this replay session.');
  }

  if (session.currentIndex >= session.totalSteps - 1) {
    session.status = 'completed';
    session.revealedMetrics = computeRevealedReplayMetrics(session.steps);
    session.updatedAt = new Date().toISOString();
    all[idx] = session;
    store.saveReplaySessions(all);
    return session;
  }

  const nextIdx = session.currentIndex + 1;
  const obs = store.getObservationsForRoute(session.routeId);
  const obsMap = new Map(obs.map((o) => [o.timestamp, o]));

  const step = session.steps[nextIdx];
  const actual = obsMap.get(step.timestamp);
  step.revealed = true;
  step.observedRidership = actual ? actual.ridership : null;
  step.transfers = actual ? actual.transfers : null;
  step.category = 'OBSERVED';

  session.currentIndex = nextIdx;
  session.currentTime = step.timestamp;
  if (nextIdx >= session.totalSteps - 1) {
    session.status = 'completed';
  }
  session.revealedMetrics = computeRevealedReplayMetrics(session.steps);
  session.updatedAt = new Date().toISOString();
  all[idx] = session;
  store.saveReplaySessions(all);
  return session;
}

export function resetReplaySession(sessionId: string, ownerId: string): StoredReplaySession {
  const all = store.getReplaySessions();
  const idx = all.findIndex((s) => s.id === sessionId);
  if (idx === -1) throw new HttpError(404, 'Replay session not found.');
  const session = all[idx];
  if (session.ownerId !== ownerId && session.ownerId !== 'public') {
    throw new HttpError(403, 'Not authorized to modify this replay session.');
  }

  const obs = store.getObservationsForRoute(session.routeId);
  const obsMap = new Map(obs.map((o) => [o.timestamp, o]));
  const splitIdx = Math.min(36, Math.max(24, Math.floor(session.totalSteps / 2)));

  session.steps = session.steps.map((s, i) => {
    const revealed = i < splitIdx;
    const actual = obsMap.get(s.timestamp);
    return {
      ...s,
      revealed,
      observedRidership: revealed && actual ? actual.ridership : null,
      transfers: revealed && actual ? actual.transfers : null,
      category: revealed ? 'OBSERVED' : 'PREDICTED',
    };
  });
  session.currentIndex = splitIdx - 1;
  session.currentTime = session.steps[splitIdx - 1].timestamp;
  session.status = 'paused';
  session.revealedMetrics = computeRevealedReplayMetrics(session.steps);
  session.updatedAt = new Date().toISOString();

  all[idx] = session;
  store.saveReplaySessions(all);
  return session;
}
