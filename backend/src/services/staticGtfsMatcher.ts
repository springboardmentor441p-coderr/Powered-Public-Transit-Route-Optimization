import { store } from '../repositories/store.ts';
import type {
  DelaySeverity,
  FreshnessState,
  ParsedAlertEntity,
  ParsedTripUpdateEntity,
  ParsedVehicleEntity,
} from '../providers/gtfsRealtime/types.ts';

export interface StaticRouteRef {
  scopedId: string;
  rawRouteId: string;
  agencyId: string;
  shortName: string;
  longName: string;
  hasScheduledTrips: boolean;
  scheduledTripsWeekday: number;
  geometry: [number, number][];
}

export interface StaticStopRef {
  stopId: string;
  stopName: string;
  lat: number;
  lon: number;
}

export interface StaticTripRef {
  tripId: string;
  scopedRouteId: string;
  rawRouteId: string;
  directionId: string | null;
  serviceId: string | null;
  headsign: string | null;
  stopTimesByStopId: Map<string, { seq: number | null; arrSec: number | null; depSec: number | null }>;
  stopTimesBySeq: Map<number, { stopId: string; arrSec: number | null; depSec: number | null }>;
}

export interface NormalizedVehicleRecord extends ParsedVehicleEntity {
  scopedRouteId: string | null;
  routeShortName: string | null;
  routeLongName: string | null;
  matchedStaticRoute: boolean;
  matchedStaticTrip: boolean;
  isManhattanActiveRoute: boolean;
  matchMethod: 'trip_id' | 'route_id' | 'unmatched';
  tripHeadsign: string | null;
  stopName: string | null;
  ageSeconds: number | null;
  freshness: FreshnessState;
}

export interface NormalizedStopTimeUpdateRecord {
  stopSequence: number | null;
  stopId: string | null;
  stopName: string | null;
  arrivalEpochSec: number | null;
  arrivalTime: string | null;
  arrivalDelaySec: number | null;
  departureEpochSec: number | null;
  departureTime: string | null;
  departureDelaySec: number | null;
  scheduledArrivalSec: number | null;
  scheduledArrivalTime: string | null;
  delaySource: 'feed_delay' | 'computed_from_static' | 'unavailable';
  scheduleRelationship: 'SCHEDULED' | 'SKIPPED' | 'NO_DATA' | 'UNSCHEDULED' | null;
}

export interface NormalizedTripUpdateRecord {
  entityId: string;
  tripId: string | null;
  routeId: string | null;
  scopedRouteId: string | null;
  routeShortName: string | null;
  directionId: string | null;
  startDate: string | null;
  startTime: string | null;
  scheduleRelationship: string | null;
  vehicleId: string | null;
  vehicleLabel: string | null;
  delaySec: number | null;
  delaySeverity: DelaySeverity;
  timestampEpochSec: number | null;
  timestamp: string | null;
  ageSeconds: number | null;
  freshness: FreshnessState;
  matchedStaticRoute: boolean;
  matchedStaticTrip: boolean;
  isManhattanActiveRoute: boolean;
  matchMethod: 'trip_id' | 'route_id' | 'unmatched';
  tripHeadsign: string | null;
  nextStop: {
    stopId: string | null;
    stopName: string | null;
    stopSequence: number | null;
    predictedTime: string | null;
    scheduledTime: string | null;
    delaySec: number | null;
  } | null;
  stopTimeUpdates: NormalizedStopTimeUpdateRecord[];
}

export interface NormalizedServiceAlertRecord {
  entityId: string;
  alertId: string;
  cause: string;
  effect: string;
  severityLevel: string | null;
  headerText: string;
  descriptionText: string;
  url: string | null;
  activePeriods: Array<{
    startEpochSec: number | null;
    endEpochSec: number | null;
    start: string | null;
    end: string | null;
  }>;
  isActiveNow: boolean;
  informedRoutes: Array<{
    agencyId: string | null;
    routeId: string | null;
    scopedRouteId: string | null;
    routeShortName: string | null;
    matchedStaticRoute: boolean;
    isManhattanActiveRoute: boolean;
  }>;
  informedStops: Array<{
    stopId: string;
    stopName: string | null;
  }>;
  matchesManhattanNetwork: boolean;
  timestamp: string | null;
  freshness: FreshnessState;
}

export interface MatchingDiagnostics {
  vehiclePositions: {
    total: number;
    matchedByTripId: number;
    matchedByRouteOnly: number;
    unmatched: number;
    manhattanActiveCount: number;
    unmatchedRouteIdsSample: string[];
  };
  tripUpdates: {
    total: number;
    matchedByTripId: number;
    matchedByRouteOnly: number;
    unmatched: number;
    manhattanActiveCount: number;
    withDelayMetricCount: number;
    unmatchedRouteIdsSample: string[];
  };
  alerts: {
    total: number;
    activeNow: number;
    matchedStaticRouteCount: number;
    manhattanActiveCount: number;
  };
}

let cachedIndexKey = '';
let cachedStaticIndex: {
  timezone: string;
  routesByScopedId: Map<string, StaticRouteRef>;
  routesByRawId: Map<string, StaticRouteRef>;
  stopsById: Map<string, StaticStopRef>;
  tripsById: Map<string, StaticTripRef>;
} | null = null;

function buildStaticIndex() {
  const network = store.getNetwork();
  const tripScheds = store.getTripSchedules();
  const key = `${network?.routes?.length || 0}:${network?.stops?.length || 0}:${
    tripScheds ? Object.keys(tripScheds.trips || {}).length : 0
  }`;
  if (cachedStaticIndex && cachedIndexKey === key) {
    return cachedStaticIndex;
  }

  const routesByScopedId = new Map<string, StaticRouteRef>();
  const routesByRawId = new Map<string, StaticRouteRef>();
  const stopsById = new Map<string, StaticStopRef>();
  const tripsById = new Map<string, StaticTripRef>();

  for (const r of network?.routes || []) {
    const ref: StaticRouteRef = {
      scopedId: String(r.id),
      rawRouteId: String(r.route_id || r.route_short_name),
      agencyId: String(r.agency_id || 'MTA NYCT'),
      shortName: String(r.route_short_name || r.route_id),
      longName: String(r.route_long_name || ''),
      hasScheduledTrips: Boolean(r.has_scheduled_trips ?? (r.scheduled_trips_weekday > 0)),
      scheduledTripsWeekday: Number(r.scheduled_trips_weekday || 0),
      geometry: Array.isArray(r.geometry) ? r.geometry : [],
    };
    routesByScopedId.set(ref.scopedId, ref);
    if (!routesByRawId.has(ref.rawRouteId) || ref.hasScheduledTrips) {
      routesByRawId.set(ref.rawRouteId, ref);
    }
    if (!routesByRawId.has(ref.shortName.toUpperCase()) || ref.hasScheduledTrips) {
      routesByRawId.set(ref.shortName.toUpperCase(), ref);
    }
  }

  for (const s of network?.stops || []) {
    const ref: StaticStopRef = {
      stopId: String(s.stop_id),
      stopName: String(s.stop_name || s.stop_id),
      lat: Number(s.lat),
      lon: Number(s.lon),
    };
    stopsById.set(ref.stopId, ref);
  }

  const tripsObj = tripScheds?.trips || {};
  for (const [tripId, raw] of Object.entries(tripsObj)) {
    const stopTimesByStopId = new Map<
      string,
      { seq: number | null; arrSec: number | null; depSec: number | null }
    >();
    const stopTimesBySeq = new Map<
      number,
      { stopId: string; arrSec: number | null; depSec: number | null }
    >();
    for (const tuple of raw.st || []) {
      const [stopId, seq, arrSec, depSec] = tuple;
      stopTimesByStopId.set(stopId, { seq, arrSec, depSec });
      if (seq !== null) {
        stopTimesBySeq.set(seq, { stopId, arrSec, depSec });
      }
    }
    tripsById.set(tripId, {
      tripId,
      scopedRouteId: raw.r,
      rawRouteId: raw.rr,
      directionId: raw.d,
      serviceId: raw.s,
      headsign: raw.h,
      stopTimesByStopId,
      stopTimesBySeq,
    });
  }

  cachedIndexKey = key;
  cachedStaticIndex = {
    timezone: network?.agency?.timezone || tripScheds?.timezone || 'America/New_York',
    routesByScopedId,
    routesByRawId,
    stopsById,
    tripsById,
  };
  return cachedStaticIndex;
}

export function normalizeStopId(rawStopId: string | null): string | null {
  if (!rawStopId) return null;
  const trimmed = rawStopId.trim();
  if (!trimmed) return null;
  return trimmed.replace(/^MTA_/i, '');
}

export function lookupRouteRef(routeId: string | null): StaticRouteRef | null {
  if (!routeId) return null;
  const idx = buildStaticIndex();
  const direct =
    idx.routesByScopedId.get(routeId) ||
    idx.routesByRawId.get(routeId) ||
    idx.routesByRawId.get(routeId.toUpperCase());
  return direct || null;
}

export function lookupStopRef(rawStopId: string | null): StaticStopRef | null {
  if (!rawStopId) return null;
  const idx = buildStaticIndex();
  return (
    idx.stopsById.get(rawStopId) ||
    idx.stopsById.get(normalizeStopId(rawStopId) || '') ||
    null
  );
}

export function classifyFreshness(
  timestampEpochSec: number | null,
  nowEpochSec: number,
  delayedAfterSeconds: number,
  maxStaleSeconds: number
): { freshness: FreshnessState; ageSeconds: number | null } {
  if (timestampEpochSec === null || !Number.isFinite(timestampEpochSec)) {
    return { freshness: 'Unavailable', ageSeconds: null };
  }
  const ageSeconds = Math.max(0, Math.round(nowEpochSec - timestampEpochSec));
  if (ageSeconds <= delayedAfterSeconds) {
    return { freshness: 'Fresh', ageSeconds };
  }
  if (ageSeconds <= maxStaleSeconds) {
    return { freshness: 'Delayed', ageSeconds };
  }
  return { freshness: 'Stale', ageSeconds };
}

export function classifyDelaySeverity(delaySec: number | null): DelaySeverity {
  if (delaySec === null || !Number.isFinite(delaySec)) return 'unknown';
  if (delaySec < -60) return 'early';
  if (delaySec <= 300) return 'on_time';
  if (delaySec <= 600) return 'minor_delay';
  if (delaySec <= 900) return 'moderate_delay';
  return 'severe_delay';
}

const midnightCache = new Map<string, number>();

/**
 * Computes UTC epoch seconds corresponding to GTFS service-day 00:00:00 in agency timezone.
 * Using noon local time minus 12 hours handles EST/EDT transitions cleanly per GTFS spec.
 */
export function getServiceDayStartEpochSec(startDateYmd: string | null, timeZone: string): number | null {
  if (!startDateYmd || !/^\d{8}$/.test(startDateYmd)) return null;
  const cacheKey = `${timeZone}:${startDateYmd}`;
  const cached = midnightCache.get(cacheKey);
  if (cached !== undefined) return cached;

  const year = Number(startDateYmd.slice(0, 4));
  const month = Number(startDateYmd.slice(4, 6));
  const day = Number(startDateYmd.slice(6, 8));
  const noonUtc = Date.UTC(year, month - 1, day, 12, 0, 0);
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    }).formatToParts(new Date(noonUtc));

    const getNum = (t: string) => Number(parts.find((p) => p.type === t)?.value || '0');
    const localYear = getNum('year');
    const localMonth = getNum('month');
    const localDay = getNum('day');
    const localHour = getNum('hour') % 24;
    const localMin = getNum('minute');
    const localSec = getNum('second');

    const localAsUtc = Date.UTC(localYear, localMonth - 1, localDay, localHour, localMin, localSec);
    const offsetMs = localAsUtc - noonUtc;
    // GTFS service midnight is noon local time minus 12 hours
    const localNoonTarget = Date.UTC(year, month - 1, day, 12, 0, 0) - offsetMs;
    const serviceMidnightSec = Math.round((localNoonTarget - 12 * 3600 * 1000) / 1000);
    if (midnightCache.size > 60) midnightCache.clear();
    midnightCache.set(cacheKey, serviceMidnightSec);
    return serviceMidnightSec;
  } catch {
    return null;
  }
}

export function formatGtfsSeconds(sec: number | null): string | null {
  if (sec === null || !Number.isFinite(sec)) return null;
  const total = Math.round(sec);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

export function matchAndEnrichFeedData(params: {
  vehicles: ParsedVehicleEntity[];
  tripUpdates: ParsedTripUpdateEntity[];
  alerts: ParsedAlertEntity[];
  headerTimestamps: {
    vehiclePositions: number | null;
    tripUpdates: number | null;
    alerts: number | null;
  };
  nowEpochSec: number;
  delayedAfterSeconds: number;
  maxStaleSeconds: number;
}) {
  const idx = buildStaticIndex();
  const {
    vehicles,
    tripUpdates,
    alerts,
    headerTimestamps,
    nowEpochSec,
    delayedAfterSeconds,
    maxStaleSeconds,
  } = params;

  const vpUnmatchedSet = new Set<string>();
  let vpMatchedByTrip = 0;
  let vpMatchedByRoute = 0;
  let vpUnmatched = 0;
  let vpManhattanActive = 0;

  const normalizedVehicles: NormalizedVehicleRecord[] = vehicles.map((v) => {
    const tripMatch = v.tripId ? idx.tripsById.get(v.tripId) : undefined;
    const routeRef =
      (tripMatch ? idx.routesByScopedId.get(tripMatch.scopedRouteId) : null) ||
      lookupRouteRef(v.routeId);
    const stopRef = lookupStopRef(v.stopId);

    const matchedStaticTrip = Boolean(tripMatch);
    const matchedStaticRoute = Boolean(routeRef);
    const isManhattanActiveRoute = Boolean(routeRef?.hasScheduledTrips);
    const matchMethod: 'trip_id' | 'route_id' | 'unmatched' = matchedStaticTrip
      ? 'trip_id'
      : matchedStaticRoute
      ? 'route_id'
      : 'unmatched';

    if (matchedStaticTrip) vpMatchedByTrip++;
    else if (matchedStaticRoute) vpMatchedByRoute++;
    else {
      vpUnmatched++;
      if (v.routeId && vpUnmatchedSet.size < 25) vpUnmatchedSet.add(v.routeId);
    }
    if (isManhattanActiveRoute) vpManhattanActive++;

    const refTs = v.timestampEpochSec ?? headerTimestamps.vehiclePositions;
    const { freshness, ageSeconds } = classifyFreshness(
      refTs,
      nowEpochSec,
      delayedAfterSeconds,
      maxStaleSeconds
    );

    return {
      ...v,
      scopedRouteId: routeRef?.scopedId || tripMatch?.scopedRouteId || null,
      routeShortName: routeRef?.shortName || v.routeId || null,
      routeLongName: routeRef?.longName || null,
      matchedStaticRoute,
      matchedStaticTrip,
      isManhattanActiveRoute,
      matchMethod,
      tripHeadsign: tripMatch?.headsign || null,
      stopName: stopRef?.stopName || null,
      ageSeconds,
      freshness,
    };
  });

  const tuUnmatchedSet = new Set<string>();
  let tuMatchedByTrip = 0;
  let tuMatchedByRoute = 0;
  let tuUnmatched = 0;
  let tuManhattanActive = 0;
  let tuWithDelay = 0;

  const normalizedTripUpdates: NormalizedTripUpdateRecord[] = tripUpdates.map((tu) => {
    const tripMatch = tu.tripId ? idx.tripsById.get(tu.tripId) : undefined;
    const routeRef =
      (tripMatch ? idx.routesByScopedId.get(tripMatch.scopedRouteId) : null) ||
      lookupRouteRef(tu.routeId);

    const matchedStaticTrip = Boolean(tripMatch);
    const matchedStaticRoute = Boolean(routeRef);
    const isManhattanActiveRoute = Boolean(routeRef?.hasScheduledTrips);
    const matchMethod: 'trip_id' | 'route_id' | 'unmatched' = matchedStaticTrip
      ? 'trip_id'
      : matchedStaticRoute
      ? 'route_id'
      : 'unmatched';

    if (matchedStaticTrip) tuMatchedByTrip++;
    else if (matchedStaticRoute) tuMatchedByRoute++;
    else {
      tuUnmatched++;
      if (tu.routeId && tuUnmatchedSet.size < 25) tuUnmatchedSet.add(tu.routeId);
    }
    if (isManhattanActiveRoute) tuManhattanActive++;

    const serviceMidnightSec = getServiceDayStartEpochSec(tu.startDate, idx.timezone);

    const stopTimeUpdates: NormalizedStopTimeUpdateRecord[] = tu.stopTimeUpdates.map((stu) => {
      const stopRef = lookupStopRef(stu.stopId);
      const normSid = normalizeStopId(stu.stopId);
      const staticStop =
        (normSid ? tripMatch?.stopTimesByStopId.get(normSid) : undefined) ||
        (stu.stopId ? tripMatch?.stopTimesByStopId.get(stu.stopId) : undefined) ||
        (stu.stopSequence !== null ? tripMatch?.stopTimesBySeq.get(stu.stopSequence) : undefined);

      const scheduledArrSec = staticStop?.arrSec ?? staticStop?.depSec ?? null;
      const scheduledIso =
        serviceMidnightSec !== null && scheduledArrSec !== null
          ? new Date((serviceMidnightSec + scheduledArrSec) * 1000).toISOString()
          : null;

      let arrDelay = stu.arrivalDelaySec;
      let depDelay = stu.departureDelaySec;
      let delaySource: 'feed_delay' | 'computed_from_static' | 'unavailable' =
        arrDelay !== null || depDelay !== null ? 'feed_delay' : 'unavailable';

      if (
        arrDelay === null &&
        stu.arrivalEpochSec !== null &&
        serviceMidnightSec !== null &&
        scheduledArrSec !== null
      ) {
        arrDelay = Math.round(stu.arrivalEpochSec - (serviceMidnightSec + scheduledArrSec));
        delaySource = 'computed_from_static';
      }
      if (
        depDelay === null &&
        stu.departureEpochSec !== null &&
        serviceMidnightSec !== null &&
        staticStop?.depSec !== null &&
        staticStop?.depSec !== undefined
      ) {
        depDelay = Math.round(stu.departureEpochSec - (serviceMidnightSec + staticStop.depSec));
        if (delaySource === 'unavailable') delaySource = 'computed_from_static';
      }

      return {
        stopSequence: stu.stopSequence ?? (staticStop && 'seq' in staticStop ? staticStop.seq : null),
        stopId: normSid || stu.stopId,
        stopName: stopRef?.stopName || null,
        arrivalEpochSec: stu.arrivalEpochSec,
        arrivalTime: stu.arrivalTime,
        arrivalDelaySec: arrDelay,
        departureEpochSec: stu.departureEpochSec,
        departureTime: stu.departureTime,
        departureDelaySec: depDelay,
        scheduledArrivalSec: scheduledArrSec,
        scheduledArrivalTime: scheduledIso || formatGtfsSeconds(scheduledArrSec),
        delaySource,
        scheduleRelationship: stu.scheduleRelationship,
      };
    });

    // Pick next upcoming stop update (first stop with time >= now - 60s, or first stop update)
    const upcoming =
      stopTimeUpdates.find(
        (s) =>
          (s.arrivalEpochSec !== null && s.arrivalEpochSec >= nowEpochSec - 60) ||
          (s.departureEpochSec !== null && s.departureEpochSec >= nowEpochSec - 60)
      ) ||
      stopTimeUpdates[0] ||
      null;

    // Derive trip delay only from explicit feed delay or next upcoming stop delay (never fabricate)
    const derivedDelaySec =
      tu.delaySec ??
      upcoming?.arrivalDelaySec ??
      upcoming?.departureDelaySec ??
      stopTimeUpdates.find((s) => s.arrivalDelaySec !== null)?.arrivalDelaySec ??
      stopTimeUpdates.find((s) => s.departureDelaySec !== null)?.departureDelaySec ??
      null;

    if (derivedDelaySec !== null) tuWithDelay++;

    const refTs = tu.timestampEpochSec ?? headerTimestamps.tripUpdates;
    const { freshness, ageSeconds } = classifyFreshness(
      refTs,
      nowEpochSec,
      delayedAfterSeconds,
      maxStaleSeconds
    );

    return {
      entityId: tu.entityId,
      tripId: tu.tripId,
      routeId: tu.routeId || routeRef?.rawRouteId || null,
      scopedRouteId: routeRef?.scopedId || tripMatch?.scopedRouteId || null,
      routeShortName: routeRef?.shortName || tu.routeId || null,
      directionId: tu.directionId ?? tripMatch?.directionId ?? null,
      startDate: tu.startDate,
      startTime: tu.startTime,
      scheduleRelationship: tu.scheduleRelationship,
      vehicleId: tu.vehicleId,
      vehicleLabel: tu.vehicleLabel,
      delaySec: derivedDelaySec,
      delaySeverity: classifyDelaySeverity(derivedDelaySec),
      timestampEpochSec: tu.timestampEpochSec,
      timestamp: tu.timestamp,
      ageSeconds,
      freshness,
      matchedStaticRoute,
      matchedStaticTrip,
      isManhattanActiveRoute,
      matchMethod,
      tripHeadsign: tripMatch?.headsign || null,
      nextStop: upcoming
        ? {
            stopId: upcoming.stopId,
            stopName: upcoming.stopName,
            stopSequence: upcoming.stopSequence,
            predictedTime: upcoming.arrivalTime || upcoming.departureTime,
            scheduledTime: upcoming.scheduledArrivalTime,
            delaySec: upcoming.arrivalDelaySec ?? upcoming.departureDelaySec,
          }
        : null,
      stopTimeUpdates,
    };
  });

  const { freshness: alertsFreshness } = classifyFreshness(
    headerTimestamps.alerts,
    nowEpochSec,
    delayedAfterSeconds,
    maxStaleSeconds
  );
  const alertsTsIso =
    headerTimestamps.alerts !== null ? new Date(headerTimestamps.alerts * 1000).toISOString() : null;

  let alertsActiveNow = 0;
  let alertsMatchedStatic = 0;
  let alertsManhattanActive = 0;

  const normalizedAlerts: NormalizedServiceAlertRecord[] = alerts.map((al) => {
    const isActiveNow =
      al.activePeriods.length === 0 ||
      al.activePeriods.some((ap) => {
        const afterStart = ap.startEpochSec === null || nowEpochSec >= ap.startEpochSec;
        const beforeEnd = ap.endEpochSec === null || nowEpochSec <= ap.endEpochSec;
        return afterStart && beforeEnd;
      });
    if (isActiveNow) alertsActiveNow++;

    const seenRoutes = new Set<string>();
    const informedRoutes: NormalizedServiceAlertRecord['informedRoutes'] = [];
    const seenStops = new Set<string>();
    const informedStops: NormalizedServiceAlertRecord['informedStops'] = [];

    for (const ie of al.informedEntities) {
      if (ie.routeId) {
        const rKey = `${ie.agencyId || ''}:${ie.routeId}`;
        if (!seenRoutes.has(rKey)) {
          seenRoutes.add(rKey);
          const ref = lookupRouteRef(ie.routeId);
          informedRoutes.push({
            agencyId: ie.agencyId,
            routeId: ie.routeId,
            scopedRouteId: ref?.scopedId || null,
            routeShortName: ref?.shortName || ie.routeId,
            matchedStaticRoute: Boolean(ref),
            isManhattanActiveRoute: Boolean(ref?.hasScheduledTrips),
          });
        }
      }
      if (ie.stopId) {
        const normSid = normalizeStopId(ie.stopId) || ie.stopId;
        if (!seenStops.has(normSid)) {
          seenStops.add(normSid);
          const sRef = lookupStopRef(ie.stopId);
          informedStops.push({
            stopId: normSid,
            stopName: sRef?.stopName || null,
          });
        }
      }
    }

    const hasMatchedRoute = informedRoutes.some((r) => r.matchedStaticRoute);
    const matchesManhattanNetwork = informedRoutes.some((r) => r.isManhattanActiveRoute);
    if (hasMatchedRoute) alertsMatchedStatic++;
    if (matchesManhattanNetwork) alertsManhattanActive++;

    return {
      entityId: al.entityId,
      alertId: al.alertId,
      cause: al.cause,
      effect: al.effect,
      severityLevel: al.severityLevel,
      headerText: al.headerText,
      descriptionText: al.descriptionText,
      url: al.url,
      activePeriods: al.activePeriods.map((ap) => ({
        startEpochSec: ap.startEpochSec,
        endEpochSec: ap.endEpochSec,
        start: ap.start,
        end: ap.end,
      })),
      isActiveNow,
      informedRoutes,
      informedStops,
      matchesManhattanNetwork,
      timestamp: alertsTsIso,
      freshness: alertsFreshness,
    };
  });

  const diagnostics: MatchingDiagnostics = {
    vehiclePositions: {
      total: normalizedVehicles.length,
      matchedByTripId: vpMatchedByTrip,
      matchedByRouteOnly: vpMatchedByRoute,
      unmatched: vpUnmatched,
      manhattanActiveCount: vpManhattanActive,
      unmatchedRouteIdsSample: Array.from(vpUnmatchedSet),
    },
    tripUpdates: {
      total: normalizedTripUpdates.length,
      matchedByTripId: tuMatchedByTrip,
      matchedByRouteOnly: tuMatchedByRoute,
      unmatched: tuUnmatched,
      manhattanActiveCount: tuManhattanActive,
      withDelayMetricCount: tuWithDelay,
      unmatchedRouteIdsSample: Array.from(tuUnmatchedSet),
    },
    alerts: {
      total: normalizedAlerts.length,
      activeNow: alertsActiveNow,
      matchedStaticRouteCount: alertsMatchedStatic,
      manhattanActiveCount: alertsManhattanActive,
    },
  };

  return {
    vehicles: normalizedVehicles,
    tripUpdates: normalizedTripUpdates,
    alerts: normalizedAlerts,
    diagnostics,
  };
}
