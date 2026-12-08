# RouteRanker Final Live Refactor Notes

## Completed in this revision

- Authenticated route-hour passenger-count ingestion at `POST /api/ml/live-observations`.
- Live prediction capture and timestamp-aligned rolling MAE, RMSE, R² and WAPE at `GET /api/ml/live-evaluation`.
- Current-time recursive forecasting now incorporates recent passenger-count labels from `data/processed/live_ridership_observations.csv` when present; it otherwise uses the existing archived ridership history.
- Seven-day raw vehicle-position history at `data/processed/live_vehicle_positions.csv`.
- Route-level average vehicle speed from GTFS-RT speed values.
- Segment-speed estimates from successive GPS positions for the same vehicle, with elapsed-time and distance plausibility filters.
- Direction/stop-sequence-aware estimated headway proxy from vehicle spacing and reported speed.
- Network Explorer displays route-level live speed/headway estimates and sample counts.
- Data Management displays live observation, hourly feature, vehicle-position row counts, last poll time and refresh intervals.
- Reports & Settings provides persisted feed polling interval, ML refresh interval and automatic/live-preferred/archive mode controls.
- Live provenance displays configured data mode and latest feed timestamp.

## Important external data requirement

MTA GTFS-Realtime exposes vehicle positions, trip updates and service alerts, not passenger boarding counts. Do not interpret `load_proxy`, vehicle counts, delays, or speed as passenger demand. To activate rolling live demand accuracy and live passenger-label lag features, connect an authoritative passenger-count provider and POST route-hour labels using the authenticated endpoint documented in `API_DOCUMENTATION.md`.

## Verification performed

- `python -m py_compile ml/pipeline.py ml/feature_engineering.py`: passed.
- `PYTHONPATH=ml pytest ml/tests -q`: 4 passed.
- Synthetic `live_refresh` integration run: passed; wrote hourly operational features, live cluster report and live intelligence report.
- TypeScript/TSX syntax transpilation: 54 files, zero syntax diagnostics.
- Full `npm run build` / TypeScript type-check: not completed because Node dependencies were not present and `npm install` timed out in this environment. Run `npm install`, then `npm run lint` and `npm run build` locally before deployment.
