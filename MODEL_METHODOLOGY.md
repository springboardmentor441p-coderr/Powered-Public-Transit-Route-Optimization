# Model Methodology

RouteRanker implements three complementary analytical/ML engines in Python (`ml/`), each designed around strict epistemic transparency and non-fabricated conclusions.

## 1. Demand Forecasting (`ml/forecasting.py`)

### Objective
Predict hourly route boardings (`ridership`) for GTFS routes with at least 24 hours of matched historical observations.

### Chronological Partitioning
Observations eligible for lag-conditioned evaluation (`lag_24h_ridership` or `seasonal_avg_ridership` non-null) are sorted strictly by UTC timestamp `ts` and split by timestamp quantiles:
- **Training set**: Earliest 70% of distinct timestamps (`2026-10-09T04:00Z` to `2026-10-23T04:00Z`, `14,491` rows)
- **Validation set**: Next 15% (`2026-10-23T05:00Z` to `2026-10-26T04:00Z`, `3,096` rows)
- **Holdout Test set**: Final 15% (`2026-10-26T05:00Z` to `2026-10-29T03:00Z`, `3,053` rows)

Random shuffling and random k-fold cross-validation are intentionally prohibited for time-series forecasting.

### Baselines & Candidate Models
All models and baselines are evaluated on the exact same eligible subset (`val_common_mask` / `test_common_mask`) so comparisons are 100% apples-to-apples:
1. **Last-Period Baseline**: `lag_1h_ridership` with fallback to `lag_24h_ridership`.
2. **Seasonal-Average Baseline**: Strictly causal expanding mean for `(route_id, hour_of_day, is_weekend)` with fallback to `lag_24h_ridership`.
3. **Linear Regression**: `SimpleImputer(strategy="median")` + `StandardScaler` + `OneHotEncoder` + OLS `LinearRegression`.
4. **Random Forest Regressor**: `SimpleImputer(strategy="median")` + `OneHotEncoder` + `RandomForestRegressor(n_estimators=120, max_depth=14, min_samples_leaf=3, random_state=42)`.
5. **XGBoost Regressor**: `SimpleImputer(strategy="median")` + `OneHotEncoder` + `XGBRegressor(n_estimators=150, max_depth=6, learning_rate=0.07, subsample=0.85, colsample_bytree=0.85, random_state=42)`.

### Model Selection Criterion & Uncertainty Bands
The serving model (`ml/artifacts/demand_model.joblib`) is selected automatically and strictly by **lowest Validation MAE** (tiebroken by Validation RMSE), then evaluated once on the held-out chronological Test set. Multi-step forecasts (`generate_route_forecast`) run in strictly causal recursive horizon mode (`lag_1h_ridership` draws only from pre-cutoff observations or prior recursive step forecasts, `lag_24h`/`lag_168h` draw strictly from pre-cutoff history, and GTFS schedule features adjust to target weekday/weekend hours). Empirical 50% and 90% prediction bands (`lower_50`/`upper_50`, `lower_90`/`upper_90`) use split-conformal absolute residual quantiles calibrated exclusively on the validation partition separately for peak vs off-peak hours. Routes with `< 24` observed hours return `supported: false` with an explicit explanation.

## 2. Route Peer Clustering (`ml/clustering.py`)

### Objective
Group Manhattan routes with valid GTFS + ridership coverage into structural peer groups (`Peer Group 1`..`Peer Group K`) to enable fair corridor comparisons.

### Features & Preprocessing
7 standardized (`StandardScaler`) route-level structural and demand features:
- `avg_hourly_demand`, `demand_std`, `scheduled_trips_weekday`, `scheduled_service_hours_weekday`, `route_length_km`, `stop_count`, `demand_per_scheduled_trip`.

### Algorithm Selection
- Sweeps **K-Means** across `k ∈ [2..6]`, computing inertia and silhouette scores, and selects `k = 4` (or best balanced `k >= 3` silhouette) when sufficient routes exist.
- Evaluates **DBSCAN** (`eps=1.4`) as a density-based alternative to detect structural outlier corridors (such as `M15-SBS` or `M86-SBS`) and emits per-route `dbscan_label` and a plain-language `comparison_note`.
- Projects clusters to 2D via **PCA** (`pca_x`, `pca_y`) with exported `pca_loadings` for each feature on PC1 and PC2.

### Interpretation Guardrail
Clusters represent **structural and demand profile similarity only**—never efficiency, quality, or crowding labels.

## 3. Explainable Review Priorities & Optimization (`ml/intelligence.py` & `backend/src/services/transitService.ts`)

- **Review Indicators**:
  - `composite_priority` (default): `35% Pct(Demand/Trip) + 35% Pct(Demand/Service Hr) + 15% Pct(Variability CV) + 15% Pct(Shared-Stop Overlap)` (`0`–`100`)
  - `demand_per_trip`: `SUM(matched_ridership) / SUM(matched_scheduled_trips)`
  - `demand_per_service_hour`: `SUM(matched_ridership) / SUM(matched_scheduled_service_hours)`
  - `demand_variability_cv`: `STD(hourly_ridership) / MEAN(hourly_ridership)`
  - `corridor_overlap_pct`: `(shared_stops_with_other_routes / total_route_stops) * 100`
- **Matched-Period Ratio of Sums**: Computed over the exact calendar days where ridership was observed, avoiding bias from averaging daily ratios. Each priority includes `contributing_factors`, `peak_hours`, and `recommended_investigation`.
- **Scenario Arithmetic**: What-if adjustments in Optimization Studio operate on explicit baseline inputs (`scheduledTrips`, `avgTripDurationMinutes`, `proposedTrips`, `hypotheticalDemandChangePct`), estimate implied average headways and operational constraint warnings, and record every result under `category: "SCENARIO"` alongside plain-language assumptions.
