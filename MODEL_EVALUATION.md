# Model Evaluation Report

This document records the exact empirical outputs stored in `ml/artifacts/evaluation_report.json` and `ml/artifacts/cluster_report.json` from training on the 21-day Manhattan MTA dataset.

## 1. Demand Forecasting Run Summary

- **Model Version**: `rr-demand-20261130-135715`
- **Dataset Version**: `mta-manhattan-20261130-130928` (`gtfs_plus_hourly`)
- **Trained At**: `2026-11-30T13:57:15Z`
- **Selected Serving Model**: `XGBoost Regressor`
- **Selection Criterion**: Lowest Validation MAE (tiebreak: Validation RMSE) across identical eligible observations
- **Beats Best Baseline on Validation**: `true`
- **Top Features by Gain**: `seasonal_avg_ridership` (`57.0%`), `lag_24h_ridership` (`13.56%`), `route_id` (`9.33%`), `lag_1h_ridership` (`7.64%`), `scheduled_trips_hour` (`3.23%`)
- **Split-Conformal Residual Calibration (Validation Split)**: Peak P50 `±31.75` / P90 `±122.25`; Off-Peak P50 `±10.11` / P90 `±54.37` (used for 50% and 90% prediction bands on forecast curves)

### Chronological Split Windows
- **Train (`14,491` rows)**: `2026-10-09T04:00:00+00:00` → `2026-10-23T04:00:00+00:00`
- **Validation (`3,096` rows)**: `2026-10-23T05:00:00+00:00` → `2026-10-26T04:00:00+00:00` (`66.7%` weekend hours, mean `214.23` boardings/hr)
- **Test (`3,053` rows)**: `2026-10-26T05:00:00+00:00` → `2026-10-29T03:00:00+00:00` (`0.0%` weekend hours, mean `288.50` boardings/hr)
- **Evaluation Coverage**: `100.0%` across all models and baselines (`n_evaluated = 3,096` val / `3,053` test)

## 2. Baseline & Model Benchmark Comparison

| Model / Baseline | Category | Val MAE | Val RMSE | Val WAPE | Test MAE | Test RMSE | Test WAPE |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Last-Period Baseline** | Baseline | 51.255 | 92.791 | 23.92% | 87.931 | 163.185 | 30.48% |
| **Seasonal-Average Baseline** | Baseline | 30.106 | 55.810 | 14.05% | 25.939 | 47.543 | 8.99% |
| **Linear Regression** | Linear ML | 27.912 | 45.989 | 13.03% | 35.334 | 55.710 | 12.25% |
| **Random Forest Regressor** | Tree Ensemble | 24.511 | 45.416 | 11.44% | **23.326** | **42.233** | **8.09%** |
| **XGBoost Regressor** *(Selected)* | Gradient Boosted | **24.105** | **42.710** | **11.25%** | 24.954 | 44.246 | 8.65% |

*Note*: Following strict model-selection discipline without peeking at held-out Test results, `XGBoost Regressor` was selected because it achieved the lowest Validation MAE (`24.105` vs `24.511` for Random Forest and `30.106` for the best baseline). On the weekday-only held-out Test slice, Random Forest achieved slightly lower test MAE (`23.326` vs `24.954`), illustrating realistic regime variance across weekday vs weekend compositions—both tree models beat the Seasonal-Average baseline (`25.939` test MAE) and reduce validation WAPE from `14.05%` to `11.25%`.

## 3. Peak vs Off-Peak Holdout Error Breakdown (`XGBoost Regressor`)

| Segment | Test Rows | Coverage | MAE (boardings/hr) | RMSE | WAPE |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **Peak Hours** (Weekday 07–09, 16–19) | 903 | 100.0% | 44.394 | 68.140 | 8.49% |
| **Off-Peak Hours** | 2,150 | 100.0% | 16.789 | 28.807 | 8.83% |
| **All Test Observations** | 3,053 | 100.0% | 24.954 | 44.246 | 8.65% |

## 4. Selected Route-Level Test Errors (43 Evaluated Manhattan Routes)

| Route | Test Hours | Mean Actual | Mean Predicted | MAE | RMSE | WAPE |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `M15-SBS` | 71 | 1,111.66 | 1,126.42 | 59.654 | 97.160 | 5.37% |
| `M101` | 71 | 602.99 | 621.08 | 56.739 | 82.568 | 9.41% |
| `M15` | 71 | 637.45 | 621.66 | 52.090 | 72.885 | 8.17% |
| `M60-SBS` | 71 | 391.13 | 426.26 | 47.516 | 87.450 | 12.15% |
| `M86-SBS` | 71 | 637.82 | 673.34 | 47.228 | 76.434 | 7.40% |
| `M4` | 71 | 545.21 | 519.01 | 41.183 | 63.136 | 7.55% |
| `M14D-SBS` | 71 | 541.54 | 556.68 | 37.495 | 59.651 | 6.92% |
| `M1` | 71 | 378.83 | 378.96 | 28.893 | 42.052 | 7.63% |
| `M42` | 71 | 355.38 | 360.79 | 23.448 | 31.877 | 6.60% |
| `M35` | 71 | 7.27 | 11.08 | 4.875 | 6.335 | 67.08% |

## 5. Peer Clustering Evaluation (`ml/artifacts/cluster_report.json`)

- **Primary Algorithm**: K-Means (`selected_k = 4`, Silhouette Score = `0.4043`, PCA 2-component explained variance = `66.29% + 24.55% = 90.84%`).
- **K-Sweep Silhouette Scores**:
  - `k=2`: `0.4414` (inertia `149.97`)
  - `k=3`: `0.3822` (inertia `103.62`)
  - `k=4`: `0.4043` (inertia `71.92`, selected)
  - `k=5`: `0.3952` (inertia `54.44`)
  - `k=6`: `0.3771` (inertia `41.10`)
- **DBSCAN Comparison** (`eps=1.4`): Identified `2` core clusters and flagged `7` structural outlier routes (`M4`, `M101`, `M14D-SBS`, `M15`, `M15-SBS`, `M60-SBS`, `M86-SBS`).

### Resulting Peer Groups (41 Clustered Routes with GTFS Schedule + Ridership)
- **Peer Group 1 (12 routes)**: High-demand long north-south trunk corridors (`M1`, `M2`, `M3`, `M4`, `M5`, `M7`, `M11`, `M15`, `M60-SBS`, `M101`, `M102`, `M103`). Avg hourly demand `361.02`, avg length `13.95 km`, avg stops `123.5`.
- **Peer Group 2 (17 routes)**: Lower-intensity or local feeder corridors (`M8`, `M9`, `M10`, `M12`, `M20`, `M21`, `M22`, `M34-SBS`, `M34A-SBS`, `M35`, `M50`, `M55`, `M57`, `M72`, `M98`, `M106`, `M116`). Avg hourly demand `98.17`, avg length `5.58 km`, avg stops `44.82`.
- **Peer Group 3 (11 routes)**: High-frequency crosstown / Select Bus corridors (`M14A-SBS`, `M14D-SBS`, `M23-SBS`, `M31`, `M42`, `M66`, `M79-SBS`, `M86-SBS`, `M96`, `M104`, `M125`). Avg hourly demand `323.46`, avg weekday trips `301.27`, avg length `4.67 km`.
- **Peer Group 4 (1 route)**: Outlier extreme-volume trunk (`M15-SBS`). Avg hourly demand `944.72`, avg weekday trips `340.0`, demand/trip `66.69`.
