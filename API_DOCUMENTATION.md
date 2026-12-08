# API Documentation

Base URL: `/api` (Express server on port `3000`). Authenticated endpoints require `Authorization: Bearer <jwt_or_firebase_id_token>`.

## 1. Health & Authentication (`/api/health`, `/api/auth`)

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/health` | Public | Returns `{ status: "ok", service: "RouteRanker API" }`. |
| `POST` | `/api/auth/register` | Public | Registers a local planner/analyst user (`{ email, password, displayName, role? }`), hashes password with bcrypt, returns `{ token, user }`. |
| `POST` | `/api/auth/login` | Public | Authenticates email + password and issues a 12h HS256 JWT. |
| `POST` | `/api/auth/logout` | Public | Stateless logout acknowledgment `{ ok: true }`. |
| `GET` | `/api/auth/me` | Required | Verifies local JWT or Firebase ID token and returns `{ user }`. |

## 2. Data Ingestion & Quality (`/api/data`)

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/data/sources` | Public | Returns `source_manifest.json`, active `capabilityLevel`, `datasetVersion`, and `processedArtifacts` inventory (`exists`, `bytes`, `updatedAt`). |
| `GET` | `/api/data/versions` | Public | Lists registered dataset versions with route/stop/observation counts. |
| `GET` | `/api/data/quality` | Public | Returns `data/processed/quality_report.json` (GTFS checks, missing-value counts, route matching summary, unmatched diagnoses, quarantine counts, coverage, unsupported features). |
| `POST` | `/api/data/upload` | Required | Multipart upload (`gtfs` `.zip` and/or `ridership` `.csv`, max 60MB each). Path-confines uploads, cleans up temp files on failure, and invokes `ml/pipeline.py process`. |
| `POST` | `/api/data/process` | Required | Re-processes active files or fetches default Manhattan MTA feeds (`{ fetchDefaultMta: true }`). |

## 3. Transit Network, Routes & Stops (`/api/network`, `/api/routes`, `/api/stops`)

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/network/summary` | Public | Agency summary, route/stop/active-trip totals, weekday scheduled trips, coverage %, observation window, overlap edge count. |
| `GET` | `/api/network/coverage` | Public | Shared-stop overlap edges (`overlapEdges`), route coverage statistics, and GTFS missing-shape / zero-trip counts. |
| `GET` | `/api/routes` | Public | Paginated route catalog (`?search=&page=1&limit=500&onlyActive=true|false&onlyObserved=true|false`) enriched with intelligence eligibility, `summaryCounts`, and peer group. |
| `GET` | `/api/routes/:id` | Public | Detailed route record, intelligence profile, ordered `stopSequence`, `gtfsQualityWarnings`, top overlapping routes, and GTFS stops. (`:id` URL-encoded, e.g. `MTA%20NYCT%3A%3AM15%2B`). |
| `GET` | `/api/routes/:id/history` | Public | Chronological hourly `OBSERVED` ridership/transfer history + GTFS hourly departure schedule. |
| `GET` | `/api/routes/:id/geometry` | Public | Route polyline coordinates and stop coordinates for Leaflet rendering. |
| `GET` | `/api/stops` | Public | Stops catalog (`?routeId=&limit=400`). |

## 4. Exploratory Analytics (`/api/analytics`)

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/analytics/overview` | Public | Dashboard KPIs (including `routesWithTripsCount`, `matchedRoutesCount`, `totalObservations`, `avgHourlyRidership`, `forecastHorizonHours`, `latestForecastTimestamp`, `dataQualityIndicators`, `latestProcessingRun`), active model metrics, daily trend, hourly profile, composite-priority top routes, and map geometries. |
| `GET` | `/api/analytics/demand` | Public | Hourly pattern, peak hours, day-of-week × hour matrix (`dayHourHeatmap`), daily trends, route demand distribution. |
| `GET` | `/api/analytics/service` | Public | GTFS weekday trips, service hours, stop counts, and shared-stop overlap network. |
| `GET` | `/api/analytics/route-comparison` | Public | Side-by-side comparison (`?routeIds=id1,id2,...`) returning metrics, normalized overlapping hourly profiles, and disclaimers. |

## 5. Machine Learning & Review Priorities (`/api/ml`)

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/ml/train` | Required | Runs `ml/pipeline.py train` to execute chronological split, train/evaluate models, calibrate split-conformal residual quantiles, and persist artifacts. |
| `GET` | `/api/ml/models` | Public | Returns trained model metadata, clustering summary, and `feature_definitions.json`. |
| `GET` | `/api/ml/evaluation` | Public | Returns full `evaluation_report.json` (baselines vs ML, feature importances, hyperparameters, split-regime shift analysis, conformal intervals, peak/off-peak breakdown, route-level MAE/RMSE/WAPE, test predictions, monitoring status). |
| `POST` | `/api/ml/forecast` | Public | Runs strictly causal recursive forecast (`{ routeId, horizonHours, issueTime? }`; pass `issueTime: "latest"` for post-observation forward forecasting). Returns `{ supported: false, reason }` if `< 24` observed hours. |
| `GET` | `/api/ml/clusters` | Public | Returns `cluster_report.json` (K-Means + DBSCAN summary, PCA scatter coordinates & feature loadings, cluster means). |
| `GET` | `/api/ml/review-priorities` | Public | Returns explainable indicator rankings (`?indicator=composite_priority|demand_per_trip|demand_per_service_hour|demand_variability_cv|corridor_overlap_pct`), including eligible `ranked` (`contributing_factors`, `peak_hours`, `recommended_investigation`) and excluded `unranked` routes. |

## 6. Optimization Scenarios (`/api/optimization`)

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/optimization/scenarios` | Optional | Lists persisted hypothetical scenarios (sensitive fields stripped). |
| `GET` | `/api/optimization/scenarios/:id` | Public | Fetches a single scenario by ID. |
| `POST` | `/api/optimization/scenarios` | Required | Validates scenario inputs via Zod, computes service-hour, rides-per-trip, estimated headway (`baselineHeadwayMin`, `scenarioHeadwayMin`), and `constraintWarnings` (`category: "SCENARIO"`), persists, and audits. |
| `DELETE` | `/api/optimization/scenarios/:id` | Required | Deletes a saved scenario after owner/admin authorization check and writes an `SCENARIO_DELETED` audit record. |
| `POST` | `/api/optimization/compare` | Public | POST variant of multi-route comparison (`{ routeIds: string[] }`). |

## 7. Virtual Historical Replay (`/api/replay`)

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/replay/sessions` | Optional | Lists replay sessions (summary metadata, `scenarioReference`, `revealedMetrics`). |
| `POST` | `/api/replay/sessions` | Required | Initializes a leakage-free replay session for a route (`{ routeId, speed?, startIndex?, startTime?, windowHours?, scenarioId? }`). Future steps (`index > currentIndex`) have `observedRidership: null` and `revealed: false`. |
| `GET` | `/api/replay/sessions/:id` | Public | Returns full replay session state with masked unrevealed steps, `scenarioReference`, and `revealedMetrics`. |
| `POST` | `/api/replay/sessions/:id/play` | Required | Sets session status to `playing` (owner-checked). |
| `POST` | `/api/replay/sessions/:id/pause` | Required | Sets session status to `paused` (owner-checked). |
| `POST` | `/api/replay/sessions/:id/advance` | Required | Reveals the next chronological hour (`observedRidership` + `predictedRidership`), updates `revealedMetrics`, and updates `currentTime`/`status`. |
| `POST` | `/api/replay/sessions/:id/reset` | Required | Rewinds session back to `startIndex`, resets `revealedMetrics`, and re-masks future observations (`revealed: false`). |

## 8. Reports (`/api/reports`)

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/reports/summary` | Public | Exportable network, data quality, review priority, and cluster summary JSON. |
| `GET` | `/api/reports/model` | Public | Exportable evaluation report and feature catalog JSON. |
| `GET` | `/api/reports/scenarios` | Public | Exportable list of saved what-if optimization scenarios (sensitive owner emails stripped). |

## 9. Live Transit Intelligence (`/api/realtime`)

| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/realtime/status` | Public | Returns GTFS-RT provider state, per-feed health (`Connected`, `Updating`, `Delayed`, `Stale`, `Unavailable`, `Disabled`), Manhattan/citywide counts, and static matching diagnostics. |
| `GET` | `/api/realtime/feeds/health` | Public | Detailed per-feed freshness, latency, HTTP status, valid/rejected entity counts, and credential-redacted endpoint URLs. |
| `GET` | `/api/realtime/vehicles` | Public | Filtered live VehiclePositions (`?scope=manhattan|all&routeId=&freshness=&search=&limit=`). |
| `GET` | `/api/realtime/vehicles/:vehicleId` | Public | Single vehicle telemetry paired with matching live `tripUpdate` and active route `alerts`. |
| `GET` | `/api/realtime/trip-updates` | Public | Live TripUpdates with static GTFS stop-time schedule comparison and delay classification (`?scope=&routeId=&delaySeverity=&limit=`). |
| `GET` | `/api/realtime/delays` | Public | Per-route delay rollups (`avgDelaySeconds`, `medianDelaySeconds`, `maxDelaySeconds`, `onTimePct`), severity distribution, and top delayed trips. |
| `GET` | `/api/realtime/alerts` | Public | Active MTA service alerts (`?scope=&routeId=&activeOnly=true|false&effect=&limit=`). |
| `GET` | `/api/realtime/routes/:routeId/vehicles` | Public | Live vehicles currently operating on the specified route. |
| `GET` | `/api/realtime/routes/:routeId/alerts` | Public | Active service alerts impacting the specified route. |
| `GET` | `/api/realtime/routes/:routeId/unified` | Public | Four-layer comparison payload returning strictly separated `HISTORICAL_OBSERVATION`, `SCHEDULED_INFORMATION`, `ML_PREDICTION`, and `LIVE_TRANSIT_FEED` sections. |
| `GET` | `/api/realtime/stream` | Public | Server-Sent Events (`text/event-stream`) streaming `snapshot` updates with 20s heartbeat keepalive. |
| `POST` | `/api/realtime/refresh` | Required | Rate-limited manual refresh of configured official provider feeds (rejects custom external URLs). |
| `POST` | `/api/realtime/corridor-context` | Public | Optional server-side Gemini + Google Maps grounding lookup (`{ routeId, latitude?, longitude? }`) returning Markdown corridor landmarks and verified Google Maps URLs. |


## Live passenger-count evaluation and runtime controls

- `GET /api/ml/live-evaluation` returns rolling MAE, RMSE, R² and WAPE only for forecast/actual pairs aligned to the same route and UTC hour. It returns `available: false` with an explanation until labels exist.
- `POST /api/ml/live-observations` (authenticated) accepts `{ "routeId": "MTA NYCT::M42", "timestamp": "2026-12-04T20:00:00Z", "actualRidership": 123, "source": "provider-name" }`. Values are passenger counts, not vehicle counts or GTFS-RT proxies.
- Forecasts requested with a current-time `issueTime` are saved to `data/processed/live_forecast_predictions.csv` and joined with subsequently ingested actual labels.
- `GET /api/reports/live-settings` reads runtime configuration. `PATCH /api/reports/live-settings` (authenticated) accepts `pollingIntervalSeconds` (15–3600), `mlRefreshIntervalMinutes` (1–1440), and `dataMode` (`auto`, `live`, `archive`).
- `POST /api/ml/refresh-live` (authenticated) refreshes operational hourly features and clustering from GTFS-Realtime telemetry.

## Live speed and headway semantics

- `avg_speed_kmh` is the average speed field supplied by GTFS-Realtime vehicle positions.
- `segment_speed_kmh` is derived from successive GPS observations for the same vehicle on the same route, using geodesic displacement divided by elapsed time. Samples outside the configured plausibility window are excluded; it is an observed segment-speed estimate, not a road-traffic sensor measurement.
- `headway_proxy_seconds` estimates spacing from consecutive vehicle positions ordered by stop sequence and direction, divided by their mean reported speed. It is a proxy and is not equivalent to schedule-based stop-to-stop headway adherence.
- Raw vehicle positions are retained in `data/processed/live_vehicle_positions.csv` for seven days to calculate successive-position speed estimates.
