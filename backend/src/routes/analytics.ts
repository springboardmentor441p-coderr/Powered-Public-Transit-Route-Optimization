import { Router } from 'express';
import { store } from '../repositories/store.ts';
import { compareRoutes } from '../services/transitService.ts';
import { realtimeTransitService } from '../services/realtimeTransitService.ts';

export const analyticsRouter = Router();

analyticsRouter.get('/overview', (_req, res) => {
  const network = store.getNetwork();
  const eda = store.getEdaReport();
  const intel = store.getIntelligenceReport();
  const evalRep = store.getEvaluationReport();
  const quality = store.getQualityReport();
  const liveStatus = realtimeTransitService.getStatusOverview();

  if (!network || !eda) {
    return res.status(404).json({ error: 'Analytics data not initialized.' });
  }

  const topReviewRoutes =
    intel?.rankings_by_indicator?.composite_priority?.ranked?.slice(0, 6) ||
    intel?.rankings_by_indicator?.demand_per_trip?.ranked?.slice(0, 6) ||
    [];

  const latestForecastTimestamp = eda.dataset_summary?.latest_observation || null;
  const routesWithTripsCount = network.routes.filter(
    (r: any) => r.has_scheduled_trips ?? (r.scheduled_trips_weekday > 0)
  ).length;

  res.json({
    datasetVersion: quality?.dataset_version || null,
    liveTransit: { dataMode: liveStatus.enabled && liveStatus.updatedAt ? 'GTFS-REALTIME' : 'ARCHIVE_FALLBACK', updatedAt: liveStatus.updatedAt, activeVehicles: liveStatus.counts?.manhattanVehicles || 0, trackedTripUpdates: liveStatus.counts?.manhattanTripUpdates || 0, activeAlerts: liveStatus.counts?.manhattanActiveAlerts || 0, routeSummaries: liveStatus.routeSummaries || [] },
    capabilityLevel: quality?.capability_level || 'gtfs_only',
    kpis: {
      totalRoutes: network.routes.length,
      routesWithTripsCount,
      routesWithoutTripsCount: network.routes.length - routesWithTripsCount,
      matchedRoutesCount: eda.dataset_summary?.matched_routes ?? 0,
      totalStops: network.stops.length,
      scheduledTripsWeekday: network.routes.reduce(
        (s: number, r: any) => s + (r.scheduled_trips_weekday || 0),
        0
      ),
      totalObservations: eda.dataset_summary?.matched_observations ?? 0,
      avgHourlyRidership: eda.dataset_summary?.avg_hourly_ridership ?? 0,
      observedCoveragePct: eda.dataset_summary?.observed_coverage_pct ?? 0,
      latestObservationPeriod: latestForecastTimestamp,
      earliestObservationPeriod: eda.dataset_summary?.earliest_observation ?? null,
      totalObservedRidership: eda.dataset_summary?.total_observed_ridership ?? 0,
      forecastHorizonHours: 24,
      latestForecastTimestamp,
    },
    dataQualityIndicators: {
      observedCoveragePct: eda.dataset_summary?.observed_coverage_pct ?? 0,
      quarantinedRows: quality?.ridership_quality?.quarantined_row_count ?? 0,
      duplicateRowsRemoved: quality?.ridership_quality?.exact_duplicates_removed ?? 0,
      unmatchedRoutesCount: quality?.ridership_quality?.route_matching_summary?.unmatched_route_count ?? 0,
      missingRouteHourGaps: quality?.ridership_quality?.total_missing_route_hour_gaps ?? 0,
      routesWithoutTripsCount: quality?.gtfs_quality?.summary?.routes_without_trips ?? (network.routes.length - routesWithTripsCount),
    },
    latestProcessingRun: quality
      ? {
          datasetVersion: quality.dataset_version,
          processedAt: quality.processed_at,
          capabilityLevel: quality.capability_level,
          gtfsSourceName: quality.source_manifest?.gtfs_source?.name || quality.source_manifest?.gtfs_source?.local_file || 'GTFS ZIP',
          ridershipSourceName: quality.source_manifest?.ridership_source?.name || quality.source_manifest?.ridership_source?.local_file || null,
          capturedAt: quality.source_manifest?.captured_at || null,
        }
      : null,
    modelStatus: evalRep
      ? {
          trained: true,
          modelVersion: evalRep.model_version,
          selectedModel: evalRep.selected_model,
          testMae: evalRep.selected_test_metrics?.mae ?? null,
          testRmse: evalRep.selected_test_metrics?.rmse ?? null,
          testWape: evalRep.selected_test_metrics?.wape ?? null,
          trainedAt: evalRep.trained_at,
        }
      : { trained: false },
    dailyTrend: eda.daily_trend || [],
    hourlyPattern: eda.hourly_pattern || [],
    topReviewRoutes,
    routeGeometries: network.routes
      .filter((r: any) => Array.isArray(r.geometry) && r.geometry.length > 1)
      .sort((a: any, b: any) => (b.scheduled_trips_weekday || 0) - (a.scheduled_trips_weekday || 0))
      .slice(0, 45)
      .map((r: any) => ({
        id: r.id,
        route_short_name: r.route_short_name,
        route_long_name: r.route_long_name,
        route_color: r.route_color,
        geometry: r.geometry,
        scheduled_trips_weekday: r.scheduled_trips_weekday,
        shared_stop_pct: r.shared_stop_pct,
      })),
  });
});

analyticsRouter.get('/demand', (_req, res) => {
  const eda = store.getEdaReport();
  if (!eda) {
    return res.status(404).json({ error: 'EDA report not available.' });
  }
  res.json({
    capabilityLevel: eda.capability_level,
    datasetSummary: eda.dataset_summary,
    hourlyPattern: eda.hourly_pattern,
    peakHours: eda.peak_hours || [],
    dayHourHeatmap: eda.day_hour_heatmap,
    dailyTrend: eda.daily_trend,
    routeDemandSummary: eda.route_demand_summary,
    demandDistribution: eda.demand_distribution,
  });
});

analyticsRouter.get('/service', (_req, res) => {
  const eda = store.getEdaReport();
  const network = store.getNetwork();
  if (!eda || !network) {
    return res.status(404).json({ error: 'Service analytics not available.' });
  }
  res.json({
    routeServiceSummary: eda.route_service_summary,
    overlapEdges: eda.overlap_edges,
    agency: network.agency,
  });
});

analyticsRouter.get('/route-comparison', (req, res, next) => {
  try {
    const raw = String(req.query.routeIds || '');
    const routeIds = raw
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    if (routeIds.length < 2) {
      const network = store.getNetwork();
      const defaults = (network?.routes || [])
        .filter((r: any) => (r.scheduled_trips_weekday || 0) > 0)
        .sort((a: any, b: any) => (b.scheduled_trips_weekday || 0) - (a.scheduled_trips_weekday || 0))
        .slice(0, 2)
        .map((r: any) => r.id);
      if (defaults.length < 2) {
        return res.status(400).json({ error: 'Select at least 2 routeIds to compare.' });
      }
      routeIds.push(...defaults);
    }
    const comparison = compareRoutes(routeIds);
    const live = realtimeTransitService.getStatusOverview();
    const summaries = new Map((live.routeSummaries || []).map((r: any) => [r.routeId, r]));
    comparison.routes = (comparison.routes || []).map((route: any) => ({ ...route, livePerformance: summaries.get(route.id) || summaries.get(route.raw_route_id) || null }));
    comparison.dataMode = live.enabled ? 'GTFS-REALTIME' : 'ARCHIVE_FALLBACK';
    comparison.liveUpdatedAt = live.updatedAt;
    res.json(comparison);
  } catch (err) {
    next(err);
  }
});
