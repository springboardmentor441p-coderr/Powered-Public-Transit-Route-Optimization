# Feature Engineering

All engineered features in RouteRanker are generated chronologically in `ml/feature_engineering.py` and documented dynamically in `data/processed/feature_definitions.json`. Features are strictly separated into four categories—Calendar, Demand (strictly causal), Service (GTFS schedule), and Geographic (GTFS network)—and joined by exact timestamp rather than row-index shifting.

## 1. Feature Catalog

| Feature Name | Category | Unit | Definition & Formula | Availability Cutoff |
| :--- | :--- | :--- | :--- | :--- |
| `hour_of_day` | Calendar | hour (`0`–`23`) | Local `America/New_York` hour of target timestamp | Known at issue time |
| `day_of_week` | Calendar | index (`0`=Mon..`6`=Sun) | Local weekday index of target timestamp | Known at issue time |
| `month` | Calendar | month (`1`–`12`) | Calendar month of target timestamp | Known at issue time |
| `is_weekend` | Calendar | binary (`0`/`1`) | `1` if Saturday or Sunday, else `0` | Known at issue time |
| `is_peak_hour` | Calendar | binary (`0`/`1`) | `1` during weekday AM (`07:00`–`09:59`) or PM (`16:00`–`19:59`) | Known at issue time |
| `lag_1h_ridership` | Demand | boardings/hour | Exact lookup at `(route_id, ts - 1 hour)`; `NaN` if unrecorded | `t >= issue_time + 1h` only when observed |
| `lag_24h_ridership` | Demand | boardings/hour | Exact lookup at `(route_id, ts - 24 hours)`; `NaN` if unrecorded | Known up to 24h horizon |
| `lag_168h_ridership` | Demand | boardings/hour | Exact lookup at `(route_id, ts - 168 hours / 7 days)` | Known up to 7d horizon |
| `seasonal_avg_ridership` | Demand | boardings/hour | Expanding historical mean for same `(route_id, hour_of_day, is_weekend)` strictly `< ts` (`shift(1).expanding().mean()`) | Strictly causal (`< ts`) |
| `prior_observation_count` | Demand | count | Cumulative count of observed hours for the route strictly `< ts` | Strictly causal (`< ts`) |
| `demand_trend_24h_vs_168h` | Demand | boardings/hour | `lag_24h_ridership - lag_168h_ridership` (`NaN` if either lag missing) | Known when both lags observed |
| `scheduled_trips_hour` | Service | trips/hour | GTFS trips scheduled to depart on the route during `hour_of_day` (weekday vs weekend profile) | Known from GTFS schedule |
| `scheduled_trips_day` | Service | trips/day | GTFS representative daily scheduled trip count (`scheduled_trips_weekday` or `scheduled_trips_weekend`) | Known from GTFS schedule |
| `avg_trip_duration_min` | Service | minutes | Mean scheduled GTFS runtime from `stop_times.txt` | Known from GTFS schedule |
| `route_stop_count` | Geographic | stops | Unique GTFS stops served by the route | Known from GTFS network |
| `route_length_km` | Geographic | kilometers | Haversine polyline distance along GTFS `shapes.txt` (or stop sequence) | Known from GTFS network |
| `shared_stop_pct` | Geographic | percent | Percentage of the route's stops served by at least one neighboring route | Known from GTFS network |

Plus one categorical identifier feature:
- `route_id` (`CATEGORICAL_FEATURES`): One-hot encoded (`OneHotEncoder(handle_unknown="ignore")`) inside the scikit-learn `ColumnTransformer` preprocessing pipeline.

## 2. Anti-Leakage Rules Enforced

1. **Exact Timestamp Joins (`lag_1h`, `lag_24h`, `lag_168h`)**: Lags are computed by merging `(route_id, ts - Δt)` against the deduplicated `observations.csv` lookup map, never with `df.shift(k)`. If an hour is genuinely missing in an incomplete feed, the lag remains `NaN` rather than silently pulling an earlier timestamp.
2. **Strictly Causal Expanding Seasonal Mean**: `seasonal_avg_ridership` sorts observations chronologically by `(route_id, hour_of_day, is_weekend, ts)` and applies `shift(1).expanding().mean()` so the current timestamp `t` never contaminates its own feature.
3. **Training-Only Imputation & Scaling**: `SimpleImputer(strategy="median")` and `StandardScaler` (for Linear Regression) are wrapped inside `sklearn.pipeline.Pipeline`, fitting statistics exclusively on the chronological training partition (`train_df`) before transforming validation or test partitions.
4. **No Target Leakage**: `transfers` is retained as a separate observational metric in EDA and replay metadata and is excluded from the target (`ridership`) and contemporaneous predictors.
