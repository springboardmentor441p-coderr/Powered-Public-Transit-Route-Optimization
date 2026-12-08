# Data Dictionary — RouteRanker

## 1. Processed GTFS Entities (`data/processed/network.json`)
| Field | Type | Unit / Format | Description |
| :--- | :--- | :--- | :--- |
| `id` | string | `{agency_id}::{route_id}` | Agency-scoped unique route identifier |
| `agency_id` | string | string | GTFS agency identifier |
| `route_short_name` | string | string | Public route label preserving original punctuation (e.g., `M15-SBS`) |
| `route_long_name` | string | string | Full corridor name |
| `stop_count` | integer | stops | Count of unique GTFS stops served across trips |
| `route_length_km` | float | kilometers | Haversine length computed from GTFS `shapes.txt` or stop polyline |
| `scheduled_trips_weekday` | integer | trips/day | Scheduled trips active on representative weekday via `calendar.txt` + `calendar_dates.txt` |
| `scheduled_service_hours_weekday` | float | vehicle-hours | Sum of scheduled trip runtimes on representative weekday |
| `avg_trip_duration_min` | float | minutes | Mean scheduled trip duration |
| `shared_stop_pct` | float | percent (0–100) | Share of route stops also served by >= 1 other route |

## 2. Hourly Observations (`data/processed/observations.csv`)
| Field | Type | Unit / Format | Description |
| :--- | :--- | :--- | :--- |
| `agency_id` | string | string | Matched GTFS agency ID |
| `route_id` | string | `{agency_id}::{route_id}` | Matched agency-scoped route ID |
| `timestamp` | string | ISO-8601 (`America/New_York`) | Local hour bucket start |
| `ridership` | float | boardings/hour | Aggregated sum across `fare_class_category` and `payment_method` (target) |
| `transfers` | float | transfers/hour | Aggregated transfers tracked separately (never added to `ridership`) |
| `is_zero_observed` | boolean | bool | `true` when source explicitly reported 0 boardings; missing hours are omitted (`NaN`), never 0 |

## 3. Static Trip Schedule Index (`data/processed/trip_schedules.json`)
| Field | Type | Unit / Format | Description |
| :--- | :--- | :--- | :--- |
| `r` | string | `{agency_id}::{route_id}` | Agency-scoped GTFS route identifier |
| `rr` | string | string | Raw GTFS `route_id` |
| `d` | string \| null | `"0"` \| `"1"` | GTFS `direction_id` |
| `s` | string \| null | string | GTFS `service_id` |
| `h` | string \| null | string | GTFS `trip_headsign` |
| `st` | array | `[stop_id, seq, arr_sec, dep_sec]` | Ordered static stop schedule in seconds from service-day midnight (supports >= 86400 post-midnight) |

## 4. Live GTFS-Realtime Normalized Entities (`/api/realtime/*`)
| Field | Type | Unit / Format | Description |
| :--- | :--- | :--- | :--- |
| `freshness` | enum | `Fresh \| Delayed \| Stale \| Unavailable` | Derived from `now - feedTimestamp` against `GTFS_RT_DELAYED_AFTER_SECONDS` and `GTFS_RT_MAX_STALE_SECONDS` |
| `delaySec` | integer \| null | seconds | Schedule adherence delta (`> 0` behind schedule, `< 0` ahead). Never fabricated when absent from feed/static lookup |
| `delaySeverity` | enum | `early \| on_time \| minor_delay \| moderate_delay \| severe_delay \| unknown` | Classified using `-60s`, `+300s` (5m), `+600s` (10m), and `+900s` (15m) thresholds |
| `matchMethod` | enum | `trip_id \| route_id \| unmatched` | How a live vehicle or trip update resolved against static Manhattan GTFS |

