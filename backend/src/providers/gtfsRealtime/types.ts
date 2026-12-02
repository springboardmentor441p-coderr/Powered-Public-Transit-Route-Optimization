export type FeedType = 'vehiclePositions' | 'tripUpdates' | 'alerts';

export type FeedHealthStatus =
  | 'Connected'
  | 'Updating'
  | 'Delayed'
  | 'Stale'
  | 'Unavailable'
  | 'Disabled';

export type FreshnessState = 'Fresh' | 'Delayed' | 'Stale' | 'Unavailable';

export type DelaySeverity =
  | 'early'
  | 'on_time'
  | 'minor_delay'
  | 'moderate_delay'
  | 'severe_delay'
  | 'unknown';

export interface ParsedVehicleEntity {
  entityId: string;
  vehicleId: string;
  vehicleLabel: string | null;
  tripId: string | null;
  routeId: string | null;
  directionId: string | null;
  startDate: string | null;
  startTime: string | null;
  latitude: number;
  longitude: number;
  bearing: number | null;
  speedMps: number | null;
  speedKmh: number | null;
  odometer: number | null;
  currentStopSequence: number | null;
  stopId: string | null;
  currentStatus: 'INCOMING_AT' | 'STOPPED_AT' | 'IN_TRANSIT_TO' | null;
  congestionLevel: string | null;
  occupancyStatus: string | null;
  timestampEpochSec: number | null;
  timestamp: string | null;
}

export interface ParsedStopTimeUpdate {
  stopSequence: number | null;
  stopId: string | null;
  arrivalEpochSec: number | null;
  arrivalTime: string | null;
  arrivalDelaySec: number | null;
  departureEpochSec: number | null;
  departureTime: string | null;
  departureDelaySec: number | null;
  scheduleRelationship: 'SCHEDULED' | 'SKIPPED' | 'NO_DATA' | 'UNSCHEDULED' | null;
}

export interface ParsedTripUpdateEntity {
  entityId: string;
  tripId: string | null;
  routeId: string | null;
  directionId: string | null;
  startDate: string | null;
  startTime: string | null;
  scheduleRelationship: string | null;
  vehicleId: string | null;
  vehicleLabel: string | null;
  delaySec: number | null;
  timestampEpochSec: number | null;
  timestamp: string | null;
  stopTimeUpdates: ParsedStopTimeUpdate[];
}

export interface ParsedAlertEntity {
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
  informedEntities: Array<{
    agencyId: string | null;
    routeId: string | null;
    routeType: number | null;
    stopId: string | null;
    tripId: string | null;
  }>;
}

export interface ParsedFeedPayload {
  feedType: FeedType;
  gtfsRealtimeVersion: string | null;
  headerTimestampEpochSec: number | null;
  headerTimestamp: string | null;
  totalEntities: number;
  validEntities: number;
  rejectedEntities: number;
  vehicles: ParsedVehicleEntity[];
  tripUpdates: ParsedTripUpdateEntity[];
  alerts: ParsedAlertEntity[];
}

export interface ProviderFeedConfig {
  url: string | null;
  redactedUrl: string | null;
  hasAuthKey: boolean;
}

export interface ProviderFeedResult {
  ok: boolean;
  feedType: FeedType;
  providerId: string;
  providerName: string;
  redactedUrl: string | null;
  fetchedAt: string;
  httpStatus: number | null;
  latencyMs: number;
  retryAfterSeconds: number | null;
  errorType:
    | 'disabled'
    | 'unconfigured'
    | 'auth'
    | 'rate_limit'
    | 'timeout'
    | 'network'
    | 'http_error'
    | 'empty_response'
    | 'parse_error'
    | null;
  errorMessage: string | null;
  parsed: ParsedFeedPayload | null;
}

export interface GtfsRealtimeProvider {
  id: string;
  name: string;
  agencyId: string;
  isEnabled(): boolean;
  getFeedConfig(feedType: FeedType): ProviderFeedConfig;
  fetchFeed(feedType: FeedType, timeoutMs: number): Promise<ProviderFeedResult>;
}
