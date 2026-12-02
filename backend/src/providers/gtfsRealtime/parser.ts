import GtfsRealtimeBindings from 'gtfs-realtime-bindings';
import type {
  FeedType,
  ParsedAlertEntity,
  ParsedFeedPayload,
  ParsedStopTimeUpdate,
  ParsedTripUpdateEntity,
  ParsedVehicleEntity,
} from './types.ts';

const { transit_realtime } = GtfsRealtimeBindings;

const VEHICLE_STATUS_MAP: Record<number, 'INCOMING_AT' | 'STOPPED_AT' | 'IN_TRANSIT_TO'> = {
  0: 'INCOMING_AT',
  1: 'STOPPED_AT',
  2: 'IN_TRANSIT_TO',
};

const CONGESTION_MAP: Record<number, string> = {
  0: 'UNKNOWN_CONGESTION_LEVEL',
  1: 'RUNNING_SMOOTHLY',
  2: 'STOP_AND_GO',
  3: 'CONGESTION',
  4: 'SEVERE_CONGESTION',
};

const OCCUPANCY_MAP: Record<number, string> = {
  0: 'EMPTY',
  1: 'MANY_SEATS_AVAILABLE',
  2: 'FEW_SEATS_AVAILABLE',
  3: 'STANDING_ROOM_ONLY',
  4: 'CRUSHED_STANDING_ROOM_ONLY',
  5: 'FULL',
  6: 'NOT_ACCEPTING_PASSENGERS',
  7: 'NO_DATA_AVAILABLE',
  8: 'NOT_BOARDABLE',
};

const STOP_REL_MAP: Record<number, 'SCHEDULED' | 'SKIPPED' | 'NO_DATA' | 'UNSCHEDULED'> = {
  0: 'SCHEDULED',
  1: 'SKIPPED',
  2: 'NO_DATA',
  3: 'UNSCHEDULED',
};

const TRIP_REL_MAP: Record<number, string> = {
  0: 'SCHEDULED',
  1: 'ADDED',
  2: 'UNSCHEDULED',
  3: 'CANCELED',
  5: 'REPLACEMENT',
  6: 'DUPLICATED',
};

const ALERT_CAUSE_MAP: Record<number, string> = {
  1: 'UNKNOWN_CAUSE',
  2: 'OTHER_CAUSE',
  3: 'TECHNICAL_PROBLEM',
  4: 'STRIKE',
  5: 'DEMONSTRATION',
  6: 'ACCIDENT',
  7: 'HOLIDAY',
  8: 'WEATHER',
  9: 'MAINTENANCE',
  10: 'CONSTRUCTION',
  11: 'POLICE_ACTIVITY',
  12: 'MEDICAL_EMERGENCY',
};

const ALERT_EFFECT_MAP: Record<number, string> = {
  1: 'NO_SERVICE',
  2: 'REDUCED_SERVICE',
  3: 'SIGNIFICANT_DELAYS',
  4: 'DETOUR',
  5: 'ADDITIONAL_SERVICE',
  6: 'MODIFIED_SERVICE',
  7: 'OTHER_EFFECT',
  8: 'UNKNOWN_EFFECT',
  9: 'STOP_MOVED',
  10: 'NO_EFFECT',
  11: 'ACCESSIBILITY_ISSUE',
};

const ALERT_SEVERITY_MAP: Record<number, string> = {
  1: 'UNKNOWN_SEVERITY',
  2: 'INFO',
  3: 'WARNING',
  4: 'SEVERE',
};

function toNumberOrNull(val: unknown): number | null {
  if (val === null || val === undefined) return null;
  if (typeof val === 'number') return Number.isFinite(val) ? val : null;
  if (typeof val === 'object' && val !== null && 'toNumber' in val && typeof (val as any).toNumber === 'function') {
    const n = (val as any).toNumber();
    return Number.isFinite(n) ? n : null;
  }
  const n = Number(val);
  return Number.isFinite(n) ? n : null;
}

function epochToIso(epochSec: number | null): string | null {
  if (epochSec === null || !Number.isFinite(epochSec) || epochSec <= 0) return null;
  const d = new Date(epochSec * 1000);
  if (Number.isNaN(d.getTime())) return null;
  return d.toISOString();
}

function stripHtmlBasic(raw: string): string {
  return raw
    .replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/gi, ' ')
    .replace(/&amp;/gi, '&')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&#x200c;/gi, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function pickTranslation(translated: any): string {
  const list = translated?.translation;
  if (!Array.isArray(list) || list.length === 0) return '';
  const en = list.find((t: any) => typeof t?.language === 'string' && t.language.toLowerCase().startsWith('en'));
  const target = en || list[0];
  return stripHtmlBasic(String(target?.text || ''));
}

export function redactUrlCredentials(rawUrl: string): string {
  try {
    const parsed = new URL(rawUrl);
    for (const keyName of ['key', 'api_key', 'apikey', 'token', 'access_token']) {
      if (parsed.searchParams.has(keyName)) {
        parsed.searchParams.set(keyName, 'REDACTED');
      }
    }
    return parsed.toString();
  } catch {
    return rawUrl.replace(/([?&](?:key|api_key|apikey|token)=)[^&]+/gi, '$1REDACTED');
  }
}

function hasOwn(obj: unknown, key: string): boolean {
  return obj !== null && obj !== undefined && Object.prototype.hasOwnProperty.call(obj, key);
}

function readOwnNumber(obj: any, key: string): number | null {
  if (!hasOwn(obj, key)) return null;
  return toNumberOrNull(obj[key]);
}

export function isValidCoordinate(lat: number | null, lon: number | null): boolean {
  if (lat === null || lon === null) return false;
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return false;
  if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return false;
  if (Math.abs(lat) < 0.0001 && Math.abs(lon) < 0.0001) return false;
  return true;
}

export function parseGtfsRealtimeBuffer(
  buffer: Buffer | Uint8Array,
  feedType: FeedType
): ParsedFeedPayload {
  if (!buffer || buffer.byteLength === 0) {
    throw new Error('Empty Protocol Buffer payload received.');
  }

  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  const message = transit_realtime.FeedMessage.decode(bytes);
  if (!message || !message.header) {
    throw new Error('Decoded GTFS-Realtime message is missing required header.');
  }

  const headerTs = readOwnNumber(message.header, 'timestamp');
  const entities = Array.isArray(message.entity) ? message.entity : [];

  const vehicles: ParsedVehicleEntity[] = [];
  const tripUpdates: ParsedTripUpdateEntity[] = [];
  const alerts: ParsedAlertEntity[] = [];
  let rejectedEntities = 0;

  for (const entity of entities) {
    const entityId = String(entity.id || '');
    if (!entityId) {
      rejectedEntities++;
      continue;
    }

    if (feedType === 'vehiclePositions' && entity.vehicle) {
      const vp = entity.vehicle;
      const lat = readOwnNumber(vp.position, 'latitude');
      const lon = readOwnNumber(vp.position, 'longitude');
      if (!isValidCoordinate(lat, lon)) {
        rejectedEntities++;
        continue;
      }
      const vehicleId = String(vp.vehicle?.id || entityId).trim();
      if (!vehicleId) {
        rejectedEntities++;
        continue;
      }
      const speedMps = readOwnNumber(vp.position, 'speed');
      const tsEpoch = readOwnNumber(vp, 'timestamp') ?? headerTs;
      const rawDir = readOwnNumber(vp.trip, 'directionId');
      const dirVal = rawDir !== null ? String(rawDir) : null;
      const rawStatus = readOwnNumber(vp, 'currentStatus');
      const rawCong = readOwnNumber(vp, 'congestionLevel');
      const rawOcc = readOwnNumber(vp, 'occupancyStatus');

      vehicles.push({
        entityId,
        vehicleId,
        vehicleLabel: vp.vehicle?.label ? String(vp.vehicle.label) : null,
        tripId: vp.trip?.tripId ? String(vp.trip.tripId) : null,
        routeId: vp.trip?.routeId ? String(vp.trip.routeId) : null,
        directionId: dirVal,
        startDate: vp.trip?.startDate ? String(vp.trip.startDate) : null,
        startTime: vp.trip?.startTime ? String(vp.trip.startTime) : null,
        latitude: Number((lat as number).toFixed(6)),
        longitude: Number((lon as number).toFixed(6)),
        bearing: readOwnNumber(vp.position, 'bearing'),
        speedMps: speedMps !== null && speedMps >= 0 ? Number(speedMps.toFixed(2)) : null,
        speedKmh: speedMps !== null && speedMps >= 0 ? Number((speedMps * 3.6).toFixed(1)) : null,
        odometer: readOwnNumber(vp.position, 'odometer'),
        currentStopSequence: readOwnNumber(vp, 'currentStopSequence'),
        stopId: vp.stopId ? String(vp.stopId) : null,
        currentStatus: rawStatus !== null ? VEHICLE_STATUS_MAP[rawStatus] || null : null,
        congestionLevel:
          rawCong !== null && rawCong !== 0 ? CONGESTION_MAP[rawCong] || null : null,
        occupancyStatus: rawOcc !== null ? OCCUPANCY_MAP[rawOcc] || null : null,
        timestampEpochSec: tsEpoch,
        timestamp: epochToIso(tsEpoch),
      });
    } else if (feedType === 'tripUpdates' && entity.tripUpdate) {
      const tu = entity.tripUpdate;
      const tripId = tu.trip?.tripId ? String(tu.trip.tripId) : null;
      const routeId = tu.trip?.routeId ? String(tu.trip.routeId) : null;
      if (!tripId && !routeId) {
        rejectedEntities++;
        continue;
      }

      const stopTimeUpdates: ParsedStopTimeUpdate[] = Array.isArray(tu.stopTimeUpdate)
        ? tu.stopTimeUpdate.map((stu: any) => {
            const arrEpoch = readOwnNumber(stu.arrival, 'time');
            const depEpoch = readOwnNumber(stu.departure, 'time');
            const stuRel = readOwnNumber(stu, 'scheduleRelationship');
            return {
              stopSequence: readOwnNumber(stu, 'stopSequence'),
              stopId: stu.stopId ? String(stu.stopId) : null,
              arrivalEpochSec: arrEpoch,
              arrivalTime: epochToIso(arrEpoch),
              arrivalDelaySec: readOwnNumber(stu.arrival, 'delay'),
              departureEpochSec: depEpoch,
              departureTime: epochToIso(depEpoch),
              departureDelaySec: readOwnNumber(stu.departure, 'delay'),
              scheduleRelationship: stuRel !== null ? STOP_REL_MAP[stuRel] || null : null,
            };
          })
        : [];

      const tsEpoch = readOwnNumber(tu, 'timestamp') ?? headerTs;
      const topDelay = readOwnNumber(tu, 'delay');
      const rawDir = readOwnNumber(tu.trip, 'directionId');
      const tripRel = readOwnNumber(tu.trip, 'scheduleRelationship');

      tripUpdates.push({
        entityId,
        tripId,
        routeId,
        directionId: rawDir !== null ? String(rawDir) : null,
        startDate: tu.trip?.startDate ? String(tu.trip.startDate) : null,
        startTime: tu.trip?.startTime ? String(tu.trip.startTime) : null,
        scheduleRelationship: tripRel !== null ? TRIP_REL_MAP[tripRel] || null : null,
        vehicleId: tu.vehicle?.id ? String(tu.vehicle.id) : null,
        vehicleLabel: tu.vehicle?.label ? String(tu.vehicle.label) : null,
        delaySec: topDelay,
        timestampEpochSec: tsEpoch,
        timestamp: epochToIso(tsEpoch),
        stopTimeUpdates,
      });
    } else if (feedType === 'alerts' && entity.alert) {
      const al = entity.alert;
      const headerText = pickTranslation(al.headerText);
      const descriptionText = pickTranslation(al.descriptionText);
      if (!headerText && !descriptionText) {
        rejectedEntities++;
        continue;
      }

      const activePeriods = Array.isArray(al.activePeriod)
        ? al.activePeriod.map((ap: any) => {
            const startEpochSec = readOwnNumber(ap, 'start');
            const endEpochSec = readOwnNumber(ap, 'end');
            return {
              startEpochSec,
              endEpochSec,
              start: epochToIso(startEpochSec),
              end: epochToIso(endEpochSec),
            };
          })
        : [];

      const informedEntities = Array.isArray(al.informedEntity)
        ? al.informedEntity.map((ie: any) => ({
            agencyId: ie.agencyId ? String(ie.agencyId) : null,
            routeId: ie.routeId ? String(ie.routeId) : null,
            routeType: readOwnNumber(ie, 'routeType'),
            stopId: ie.stopId ? String(ie.stopId) : null,
            tripId: ie.trip?.tripId ? String(ie.trip.tripId) : null,
          }))
        : [];

      const rawCause = readOwnNumber(al, 'cause');
      const rawEffect = readOwnNumber(al, 'effect');
      const rawSeverity = readOwnNumber(al as any, 'severityLevel');

      alerts.push({
        entityId,
        alertId: entityId,
        cause: rawCause !== null ? ALERT_CAUSE_MAP[rawCause] || 'UNKNOWN_CAUSE' : 'UNKNOWN_CAUSE',
        effect: rawEffect !== null ? ALERT_EFFECT_MAP[rawEffect] || 'UNKNOWN_EFFECT' : 'UNKNOWN_EFFECT',
        severityLevel: rawSeverity !== null ? ALERT_SEVERITY_MAP[rawSeverity] || null : null,
        headerText: headerText || 'Service Alert',
        descriptionText,
        url: pickTranslation(al.url) || null,
        activePeriods,
        informedEntities,
      });
    } else {
      rejectedEntities++;
    }
  }

  const validEntities =
    feedType === 'vehiclePositions'
      ? vehicles.length
      : feedType === 'tripUpdates'
      ? tripUpdates.length
      : alerts.length;

  return {
    feedType,
    gtfsRealtimeVersion: message.header.gtfsRealtimeVersion
      ? String(message.header.gtfsRealtimeVersion)
      : null,
    headerTimestampEpochSec: headerTs,
    headerTimestamp: epochToIso(headerTs),
    totalEntities: entities.length,
    validEntities,
    rejectedEntities,
    vehicles,
    tripUpdates,
    alerts,
  };
}
