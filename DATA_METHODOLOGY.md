# Data Methodology — RouteRanker

## Sources
1. **Manhattan GTFS Static Feed**: `https://rrgtfsfeeds.s3.amazonaws.com/gtfs_m.zip` (307 route records—41 with active scheduled trips and 266 inactive/supplemental entries—37,872 trips, 1,823 active stops, 1,174,640 stop times).
2. **MTA Bus Hourly Ridership**: `https://data.ny.gov/resource/gxb3-akrn.json` (Manhattan routes `M*` across a 21-day window: `2026-10-08` to `2026-10-28`, 46,368 raw fare rows aggregated into 23,184 route-hour buckets; 21,672 matched rows across 43 corridors).

## Validation & Cleaning Rules
- **Post-Midnight GTFS Times**: Service times >= `24:00:00` (41,441 stop times in Manhattan GTFS) are parsed deterministically into elapsed seconds rather than failing standard clock parsers.
- **Calendar Exceptions**: Active services per date combine `calendar.txt` day-of-week masks with `calendar_dates.txt` additions (`exception_type=1`) and removals (`exception_type=2`).
- **Fare Aggregation**: Multiple fare-class/payment records per `(bus_route, transit_timestamp)` are summed into a single route-hour observation. `transfers` are retained separately and never added to `ridership`.
- **Zero vs Missing**: Genuine zero observations (`2,963` matched route-hours) are preserved; unrecorded hours remain absent (`NaN`) so lag features never treat missing hours as zero demand.
- **Canonical SBS Matching & Unmatched Root-Cause Attribution**: Ridership route codes undergo exact matching first and unambiguous canonical `-SBS`/`+` normalization second. Remaining unmatched CSV identifiers (`M14A`, `M14D`, `M99` in the active Manhattan slice—all confirmed 0.0 boardings across 504 hours) are diagnosed with `status_code` and `candidate_gtfs_counterpart` inside `quality_report.json` without silent mutation.
