import { Router } from 'express';
import { HttpError } from '../middleware/errorHandler.ts';
import { store } from '../repositories/store.ts';

export const networkRouter = Router();

networkRouter.get('/summary', (_req, res) => {
  const network = store.getNetwork();
  const quality = store.getQualityReport();
  const eda = store.getEdaReport();
  if (!network) {
    return res.status(404).json({ error: 'Network has not been processed yet.' });
  }
  res.json({
    agency: network.agency,
    datasetVersion: quality?.dataset_version || null,
    capabilityLevel: quality?.capability_level || 'gtfs_only',
    totalRoutes: network.routes.length,
    totalStops: network.stops.length,
    scheduledTripsWeekday: network.routes.reduce((s: number, r: any) => s + (r.scheduled_trips_weekday || 0), 0),
    observedCoveragePct: eda?.dataset_summary?.observed_coverage_pct ?? 0,
    latestObservationPeriod: eda?.dataset_summary?.latest_observation ?? null,
    earliestObservationPeriod: eda?.dataset_summary?.earliest_observation ?? null,
    overlapEdgesCount: network.overlap_edges?.length || 0,
  });
});

networkRouter.get('/coverage', (_req, res) => {
  const network = store.getNetwork();
  if (!network) {
    return res.status(404).json({ error: 'Network not loaded.' });
  }
  const routesWithoutTrips = network.routes.filter((r: any) => !(r.has_scheduled_trips ?? (r.scheduled_trips_weekday > 0)));
  const routesMissingGeometry = network.routes.filter((r: any) => !(r.has_geometry ?? (Array.isArray(r.geometry) && r.geometry.length >= 2)));
  res.json({
    overlapEdges: network.overlap_edges || [],
    routesWithoutTripsCount: routesWithoutTrips.length,
    routesMissingGeometryCount: routesMissingGeometry.length,
    routesWithoutTripsSample: routesWithoutTrips.slice(0, 30).map((r: any) => ({
      id: r.id,
      route_short_name: r.route_short_name,
      route_long_name: r.route_long_name,
    })),
    routes: network.routes.map((r: any) => ({
      id: r.id,
      route_short_name: r.route_short_name,
      route_long_name: r.route_long_name,
      stop_count: r.stop_count,
      route_length_km: r.route_length_km,
      shared_stop_pct: r.shared_stop_pct,
      service_span_hours: r.service_span_hours,
      service_frequency_per_hour: r.service_frequency_per_hour,
      has_scheduled_trips: r.has_scheduled_trips ?? (r.scheduled_trips_weekday > 0),
      has_geometry: r.has_geometry ?? (Array.isArray(r.geometry) && r.geometry.length >= 2),
    })),
  });
});

export const routesRouter = Router();

routesRouter.get('/', (req, res) => {
  const network = store.getNetwork();
  const intel = store.getIntelligenceReport();
  if (!network) {
    return res.status(404).json({ error: 'Network not loaded.' });
  }
  const search = String(req.query.search || '').toLowerCase().trim();
  const onlyActive = String(req.query.onlyActive || '').toLowerCase() === 'true';
  const onlyObserved = String(req.query.onlyObserved || '').toLowerCase() === 'true';
  const page = Math.max(1, Number(req.query.page || 1));
  const limit = Math.min(500, Math.max(1, Number(req.query.limit || 500)));

  const profileMap = new Map<string, any>();
  for (const p of intel?.route_profiles || []) {
    profileMap.set(p.route_id, p);
  }

  let items = network.routes.map((r: any) => {
    const p = profileMap.get(r.id);
    const hasTrips = r.has_scheduled_trips ?? (r.scheduled_trips_weekday > 0);
    const hasGeom = r.has_geometry ?? (Array.isArray(r.geometry) && r.geometry.length >= 2);
    return {
      id: r.id,
      agency_id: r.agency_id,
      agency_name: r.agency_name,
      route_id: r.route_id,
      route_short_name: r.route_short_name,
      route_long_name: r.route_long_name,
      route_color: r.route_color,
      stop_count: r.stop_count,
      route_length_km: r.route_length_km,
      scheduled_trips_weekday: r.scheduled_trips_weekday,
      scheduled_trips_weekend: r.scheduled_trips_weekend,
      avg_trip_duration_min: r.avg_trip_duration_min,
      scheduled_service_hours_weekday: r.scheduled_service_hours_weekday,
      service_frequency_per_hour: r.service_frequency_per_hour,
      shared_stop_pct: r.shared_stop_pct,
      directions: r.directions,
      has_scheduled_trips: hasTrips,
      has_geometry: hasGeom,
      geometry: r.geometry,
      peer_group: p?.peer_group || 'Unassigned',
      observed_hours: p?.observed_hours || 0,
      coverage_pct: p?.coverage_pct || 0,
      mean_hourly_ridership: p?.mean_hourly_ridership ?? null,
      demand_per_trip: p?.demand_per_trip ?? null,
      demand_per_service_hour: p?.demand_per_service_hour ?? null,
      composite_priority: p?.composite_priority ?? null,
      peak_hours: p?.peak_hours ?? [],
      data_quality_warnings: p?.data_quality_warnings ?? [],
      eligible: p?.eligible ?? false,
      forecast_supported: p?.forecast_supported ?? false,
    };
  });

  const summaryCounts = {
    totalAll: items.length,
    withTrips: items.filter((i: any) => i.has_scheduled_trips).length,
    withoutTrips: items.filter((i: any) => !i.has_scheduled_trips).length,
    observed: items.filter((i: any) => i.observed_hours > 0).length,
  };

  items.sort((a: any, b: any) => {
    if (a.forecast_supported !== b.forecast_supported) return a.forecast_supported ? -1 : 1;
    const aActive = a.has_scheduled_trips ? 1 : 0;
    const bActive = b.has_scheduled_trips ? 1 : 0;
    if (aActive !== bActive) return bActive - aActive;
    const aDem = a.mean_hourly_ridership ?? -1;
    const bDem = b.mean_hourly_ridership ?? -1;
    if (aDem !== bDem) return bDem - aDem;
    return a.route_short_name.localeCompare(b.route_short_name);
  });

  if (onlyActive) {
    items = items.filter((r: any) => r.has_scheduled_trips);
  }
  if (onlyObserved) {
    items = items.filter((r: any) => r.observed_hours > 0);
  }
  if (search) {
    items = items.filter(
      (r: any) =>
        r.route_short_name.toLowerCase().includes(search) ||
        r.route_long_name.toLowerCase().includes(search) ||
        r.id.toLowerCase().includes(search)
    );
  }

  const total = items.length;
  const paged = items.slice((page - 1) * limit, page * limit);
  res.json({ total, page, limit, summaryCounts, routes: paged });
});

routesRouter.get('/:id', (req, res, next) => {
  try {
    const routeId = decodeURIComponent(req.params.id);
    const network = store.getNetwork();
    const intel = store.getIntelligenceReport();
    const route = network?.routes?.find((r: any) => r.id === routeId);
    if (!route) {
      throw new HttpError(404, `Route '${routeId}' not found.`);
    }
    const profile = intel?.route_profiles?.find((p: any) => p.route_id === routeId) || null;
    const overlaps = (network.overlap_edges || []).filter(
      (e: any) => e.route_a === routeId || e.route_b === routeId
    );
    const stopLookup = new Map<string, any>();
    for (const s of network.stops || []) {
      stopLookup.set(s.stop_id, s);
    }
    const stopsSet = new Set(route.stop_ids || []);
    const routeStops = (network.stops || []).filter((s: any) => stopsSet.has(s.stop_id));

    const repSeq: string[] = Array.isArray(route.representative_stop_sequence)
      ? route.representative_stop_sequence
      : [];
    const stopSequence = repSeq
      .map((sid, idx) => {
        const st = stopLookup.get(sid);
        return {
          sequence: idx + 1,
          stop_id: sid,
          stop_name: st?.stop_name || sid,
          lat: st?.lat ?? null,
          lon: st?.lon ?? null,
          route_count: st?.route_count ?? 1,
        };
      });

    const gtfsQualityWarnings: string[] = [];
    if (!(route.has_scheduled_trips ?? (route.scheduled_trips_weekday > 0))) {
      gtfsQualityWarnings.push('0 scheduled trips found in GTFS trips.txt for this route.');
    }
    if (!(route.has_geometry ?? (Array.isArray(route.geometry) && route.geometry.length >= 2))) {
      gtfsQualityWarnings.push('Missing shape or coordinate geometry in GTFS feed.');
    }
    if ((route.stop_count || 0) === 0) {
      gtfsQualityWarnings.push('No stop_times stops associated with this route.');
    }

    res.json({
      route,
      profile,
      overlaps: overlaps.slice(0, 15),
      stops: routeStops,
      stopSequence,
      gtfsQualityWarnings,
    });
  } catch (err) {
    next(err);
  }
});

routesRouter.get('/:id/history', (req, res, next) => {
  try {
    const routeId = decodeURIComponent(req.params.id);
    const network = store.getNetwork();
    const route = network?.routes?.find((r: any) => r.id === routeId);
    if (!route) {
      throw new HttpError(404, `Route '${routeId}' not found.`);
    }
    const obs = store.getObservationsForRoute(routeId);
    res.json({
      routeId,
      routeShortName: route.route_short_name,
      category: 'OBSERVED',
      hourlyDeparturesSchedule: route.hourly_departures,
      observations: obs,
    });
  } catch (err) {
    next(err);
  }
});

routesRouter.get('/:id/geometry', (req, res, next) => {
  try {
    const routeId = decodeURIComponent(req.params.id);
    const network = store.getNetwork();
    const route = network?.routes?.find((r: any) => r.id === routeId);
    if (!route) {
      throw new HttpError(404, `Route '${routeId}' not found.`);
    }
    const stopsSet = new Set(route.stop_ids || []);
    const stops = (network.stops || []).filter((s: any) => stopsSet.has(s.stop_id));
    res.json({
      routeId,
      routeShortName: route.route_short_name,
      geometry: route.geometry,
      stops,
    });
  } catch (err) {
    next(err);
  }
});

export const stopsRouter = Router();

stopsRouter.get('/', (req, res) => {
  const network = store.getNetwork();
  if (!network) {
    return res.status(404).json({ error: 'Network not loaded.' });
  }
  const routeId = req.query.routeId ? String(req.query.routeId) : null;
  const limit = Math.min(1000, Math.max(1, Number(req.query.limit || 400)));
  let stops = network.stops || [];
  if (routeId) {
    stops = stops.filter((s: any) => Array.isArray(s.routes) && s.routes.includes(routeId));
  }
  res.json({
    total: stops.length,
    stops: stops.slice(0, limit),
  });
});
