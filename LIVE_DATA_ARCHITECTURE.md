# RouteRanker live transit data architecture

## Ingestion and retention

- The configured MTA GTFS-Realtime provider continues to poll vehicle positions, trip updates, and service alerts.
- Each successful normalized snapshot is appended to `data/processed/live_observations.csv` with a seven-day rolling retention window.
- `ml/pipeline.py live_refresh` aggregates this telemetry into `data/processed/live_hourly_features.csv`, and refreshes operational KMeans/DBSCAN clustering plus the live operational intelligence report.
- `data/db/replay_snapshots.json` stores up to 2,000 captured live snapshots; `GET /api/replay/live-snapshots` exposes them without mixing raw feed snapshots into the existing user replay-session schema.
- The scheduler runs the live feature refresh every `GTFS_RT_ML_REFRESH_INTERVAL_MINUTES` (default 5) after a successful feed poll. `POST /api/ml/refresh-live` triggers it on demand.

## API additions / live connections

- `GET /api/realtime/telemetry`: current mode, feed timestamps, counts, and route summaries.
- `GET /api/data/live-status`: rolling file row counts and polling/refresh intervals.
- `GET /api/optimization/live-baseline?routeId=...`: live operational baseline for scenario planning.
- `GET /api/replay/live-snapshots`: captured real feed snapshots.
- Overview and route-comparison analytics now include live fleet/alert/delay summaries. Network Explorer overlays live vehicle positions on static GTFS route geometry. The provenance banner on pages polls the live telemetry endpoint and displays feed mode and timestamp.

## Important data limitation

GTFS-Realtime vehicle positions, trip updates, and alerts do **not** contain actual passenger boarding counts. The `load_proxy` field is an explicitly labelled operational proxy (vehicles + trip updates + active alerts), not passenger load or ridership. Therefore the live pipeline does not train `demand_model.joblib` on proxy values, does not overwrite genuine demand-model evaluation metrics, and does not claim rolling MAE/RMSE/R² against unavailable passenger-count labels. Demand forecasts use the existing supervised model and historical observed ridership features, with an issue timestamp set to the current time when the UI's current-time mode is selected. To make demand forecasting and live model accuracy genuinely live, connect an authoritative real-time passenger-count/boarding feed and align it to route-hour labels.

## Configuration

- `GTFS_RT_ENABLED` — enable provider ingestion.
- `GTFS_RT_SCHEDULER_ENABLED` — enable polling scheduler.
- `GTFS_RT_REFRESH_INTERVAL_SECONDS` — feed polling interval (minimum 15 seconds).
- `GTFS_RT_ML_REFRESH_INTERVAL_MINUTES` — live operational feature refresh interval (default 5 minutes).
- `GTFS_RT_RETENTION_MINUTES` — in-memory snapshot retention.

If GTFS-Realtime has not produced a snapshot, the UI identifies the mode as `ARCHIVE_FALLBACK`; archive files remain available for historical analytics and demand-model features.

## Remaining live evaluation and runtime controls

- `POST /api/ml/live-observations` is the ingestion boundary for trusted route-hour passenger-count labels. This is deliberately separate from GTFS-RT because the MTA vehicle/trip/alert feeds do not publish passenger boardings.
- `GET /api/ml/live-evaluation` calculates rolling MAE, RMSE, R² and WAPE only from route-hour-aligned live predictions and actual passenger labels. It reports unavailable rather than inventing accuracy when no labels have arrived.
- Current-time forecasts are persisted to `live_forecast_predictions.csv`; recent passenger labels are merged into the causal forecasting history before a new forecast is generated.
- Reports & Settings exposes persisted runtime controls for feed polling, ML refresh interval and `auto` / `live` / `archive` mode.
- `live_vehicle_positions.csv` retains raw vehicle position history for seven days. Route-level average speed uses GTFS-RT speed values; segment speed is derived from consecutive GPS observations for the same vehicle. Headway remains a clearly labelled spacing/speed proxy.
