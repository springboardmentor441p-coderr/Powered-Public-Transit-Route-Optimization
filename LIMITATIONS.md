# Known Limitations & Epistemic Boundaries

RouteRanker is engineered to surface verified transit data honestly and explicitly refuses to fabricate unavailable metrics. All analytical outputs are subject to the following documented constraints:

## 1. Data & Sensor Limitations

1. **No Vehicle Occupancy / Crowding Sensors**: The active MTA Manhattan Bus GTFS feed and NY Open Data `gxb3-akrn` hourly ridership feed measure farebox/OMNY **boardings and transfers**, not passenger alightings or vehicle seated/standing capacity. Therefore, RouteRanker does **not** report onboard load factors or label routes as "crowded," "underperforming," or "inefficient."
2. **Schedule vs Actual Vehicle AVL**: Scheduled trips and service hours are computed from static GTFS timetables (`trips.txt`, `stop_times.txt`, `calendar.txt`), not real-time GTFS-RT/SIRI AVL vehicle-tracking logs. Cancelled trips or traffic bunching are not captured in the scheduled denominator.
3. **3 Unmatched Zero-Only Route Codes**: In the 21-day Manhattan observation window (`2026-10-08` to `2026-10-28`), MTA hourly ridership contains `M14A`, `M14D`, and `M99` (`504` rows each, all confirmed `0.0` observed boardings across the entire window) which do not match distinct active short names in `gtfs_m.zip` (`M14A+`/`M14A-SBS` and `M14D+`/`M14D-SBS` carry the active ridership separately). Unmatched rows are diagnosed (`status_code`, `candidate_gtfs_counterpart`) in `quality_report.json` rather than silently dropped or double-counted.
4. **Cross-Borough & Unscheduled Entries in GTFS**: The active `gtfs_m.zip` bundle includes `307` route definitions (`41` with active scheduled Manhattan trips and `266` inactive/unscheduled records), while `43` Manhattan corridors have matched hourly ridership observations. Non-Manhattan, unscheduled, or unobserved routes are explicitly flagged `eligible: false` and `forecast_supported: false`.

## 2. Forecasting & Monitoring Limitations

1. **Historical Coverage Prerequisite**: Routes with fewer than `24` hours of matched historical observations cannot compute lag conditioning features (`lag_24h_ridership`, `seasonal_avg_ridership`) and return `supported: false` from `/api/ml/forecast`.
2. **Exogenous Disruptions Excluded**: Weather events, street closures, subway service diversions, parades, and holidays are not included in the current feature matrix. Sudden out-of-distribution demand shocks (such as federal holidays like Columbus Day `2026-10-12`, visible in the daily trend dip to `209,961` boardings) produce elevated residuals unless calendar-holiday indicators are added.
3. **21-Day Observation Window**: With 21 consecutive days (`2026-10-08` to `2026-10-28`), `lag_168h_ridership` covers days 8–21 cleanly (`100%` coverage in val/test splits), but longer-term seasonal shifts (winter vs summer ridership) require multi-month ingestion and periodic retraining.
4. **Passenger-Count Labels Required for Live Accuracy**: The application now supports authenticated ingestion at `POST /api/ml/live-observations` and computes rolling MAE/RMSE/R²/WAPE against timestamp-aligned forecasts. These metrics remain unavailable until an authoritative route-hour passenger-count provider is connected; GTFS-Realtime vehicle positions, trip updates, and alerts are not passenger labels. Live telemetry refresh updates operational clustering/intelligence but does not retrain the supervised demand model on proxy data.

## 3. Optimization Scenario Boundaries

- **Single-Route What-If Arithmetic Only**: Optimization Studio calculates deterministic service-hour (`trips * avg_trip_duration_min / 60`), implied average headway (`service_span_min / trips`), and rides-per-trip (`scenarioDemand / proposedTrips`) impacts alongside rule-based operational warnings (`category: "SCENARIO"`). It does **not** solve a network-wide vehicle blocking, depot layover, or crew-rostering integer optimization program, nor model dynamic passenger mode shift unless entered via `hypotheticalDemandChangePct`.

## 4. Live Transit Intelligence (GTFS-Realtime) Boundaries

1. **Manhattan Static GTFS vs. Citywide MTA Bus Feed**: The official `gtfsrt.prod.obanyc.com` and `camsys/bus-alerts` endpoints stream vehicles and alerts across all five NYC boroughs. RouteRanker defaults views to `scope=manhattan` (routes with scheduled trips in `gtfs_m.zip`) and surfaces explicit unmatched diagnostics rather than dropping or mislabeling outer-borough routes when `scope=all` is selected.
2. **Speed and Headway Are Estimates**: Route-level average speed uses the GTFS-RT vehicle speed field. Segment-speed estimates are derived from successive GPS positions for the same vehicle and filtered for plausible distance/time intervals. Headway is estimated from vehicle spacing and reported speed, ordered by stop sequence and direction; it is not schedule-based stop-to-stop headway adherence. The estimates are null when sample support is insufficient.
3. **Optional Telemetry Fields Are Never Fabricated**: When MTA GTFS-Realtime `VehiclePosition` entities omit `speed`, `bearing`, `occupancyStatus`, or `congestionLevel`, RouteRanker preserves them as `null` (`N/A` in UI) rather than synthesizing values.
4. **External Feed Rate Limits & Availability**: Live feeds depend on upstream MTA endpoint uptime and rate limits. When upstream feeds time out or return errors, the scheduler applies bounded exponential backoff and surfaces `Delayed` / `Stale` / `Unavailable` states without interrupting historical or ML capabilities.

