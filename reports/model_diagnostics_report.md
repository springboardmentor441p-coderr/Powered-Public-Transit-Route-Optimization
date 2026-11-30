# NYC Bus Passenger Demand Forecasting â€” Model Diagnostics Report

**Project:** Powered Public Transit Route Optimization
**Scope:** Eight selected NYC bus routes
**Evaluation version:** Availability-aware forecasting experiment
**Report date:** 29 November 2026
**Model version:** Extra Trees 1.0.0

---

## 1. Objective

This report documents the training, evaluation and diagnostic analysis of the availability-aware hourly passenger demand forecasting model developed for eight selected New York City bus routes.

The evaluation examines:

- Chronological model development and final testing.
- Forecast performance against three evaluated baseline methods.
- An additional one-week same-hour historical availability audit.
- Prediction coverage across the complete test set.
- Route-specific, hourly, day-type and demand-level performance.
- Historical data availability assumptions and their effect on forecast inputs.
- Remaining evaluation limitations and improvements.

The current report supersedes the previous report dated 17 November 2026. The previous report described an earlier lag-based experiment, and its metrics must not be treated as results from the current model.

## 2. Dataset and Target Definition

### 2.1 Data source and routes

The forecasting dataset was obtained from the NYC MTA hourly ridership source, dataset identifier `gxb3-akrn`.

The model covers the following eight bus routes:

B6, BX12+, M101, M15, M15+, Q27, Q44+ and Q58.

The target represents hourly passenger boarding estimates recorded for each route. It does not represent unique passengers, simultaneous onboard occupancy or vehicle capacity.

### 2.2 Dataset preparation

| Dataset stage | Records |
|---|---:|
| Raw hourly ridership data | 116,928 |
| Cleaned hourly ridership data | 115,776 |
| Availability-aware feature dataset | 114,424 |

The cleaned observations cover 1 January 2025, 00:00 through 1 September 2026, 23:00.

During cleaning, 1,152 suspected complete-zero records from 10â€“15 January 2026 were excluded from the cleaned modelling dataset. These records were treated as a suspected data-quality issue, not as a confirmed service outage. The raw source data was retained.

The availability-aware feature dataset contains 114,424 records after applying the historical information-availability policy.

### 2.3 Forecast target, grain and horizon

| Item | Definition |
|---|---|
| Target | Hourly passenger boarding estimate |
| Observation grain | One bus route per hourly time bucket |
| Route coverage | Eight selected NYC bus routes |
| Forecast issue time | Beginning of the target hour |
| Forecast horizon | One hourly target bucket |
| Time interpretation | NYC local hourly timestamps |

The model is evaluated as an hourly forecasting experiment. Its results should not be interpreted as a fixed-origin multi-day forecast.

## 3. Historical Information Availability and Features

### 3.1 Publication-delay policy

The current model applies an assumed seven-day publication delay when constructing historical forecasting inputs.

The issue-time feature construction therefore uses the latest eligible historical ridership observation under that policy rather than assuming that the most recent recorded observation is immediately available.

Two availability-related features are included:

- `demand_latest_available`
- `historical_observation_age_hours`

The observed historical age of the selected input ranges from 169 to 313 hours.

The seven-day delay is an explicit modelling assumption. It does not establish that the MTA publishes or makes every historical observation available after exactly seven days.

### 3.2 Model features

The final Extra Trees model uses the following features:

1. `bus_route`
2. `hour`
3. `day_of_week`
4. `day_of_month`
5. `month`
6. `is_weekend`
7. `demand_latest_available`
8. `historical_observation_age_hours`

The previous experiment used previous-hour, previous-day and previous-week passenger-count features. Those are not the feature definitions of the current model.

The current feature design explicitly includes the age and availability of the latest eligible historical demand observation.

## 4. Chronological Training and Evaluation Methodology

### 4.1 Data partitions

The availability-aware feature dataset was divided chronologically into training, validation and test partitions.

| Partition | Records | Date coverage |
|---|---:|---|
| Training | 80,096 | 8 Jan 2025, 01:00 â€“ 7 Mar 2026, 04:00 |
| Validation | 17,160 | Through 4 Jun 2026, 13:00 |
| Test | 17,168 | 4 Jun 2026, 14:00 â€“ 1 Sep 2026, 23:00 |
| **Total** | **114,424** | |

The test partition was kept separate from model selection and used for final performance evaluation.

### 4.2 Candidate models

Two ensemble regression models were compared during model selection:

- Random Forest Regressor
- Extra Trees Regressor

### 4.3 Validation results

| Model | MAE | RMSE | WAPE | RÂ² |
|---|---:|---:|---:|---:|
| Extra Trees | 65.81 | 106.53 | 11.69% | 0.9465 |
| Random Forest | 68.60 | 113.46 | 12.19% | 0.9393 |

Extra Trees achieved the lower validation MAE and was selected as the final trained model.

The final test comparison reported later in this document evaluates this trained model against additional historical baselines. The fact that Extra Trees was selected during validation does not imply that it has the lowest test error among every subsequently evaluated method.

## 5. Baseline Methods

Three baseline methods were evaluated alongside Extra Trees. A fourth candidate, the one-week same-hour baseline, was examined for historical availability but could not produce eligible predictions under the current assumptions.

### 5.1 Latest Available Baseline

Uses the latest eligible historical passenger observation under the same seven-day availability policy as the forecasting experiment.

This provides a simple historical reference for evaluating whether the forecasting methods improve on the most recently available demand observation.

### 5.2 Two-Week Same-Hour Baseline

Uses the corresponding historical observation from exactly 14 calendar days earlier, for the same route and clock hour.

The lookup uses the exact historical timestamp rather than relying on the previous row in the dataset.

### 5.3 Availability-Aware Seasonal Average

Calculates the arithmetic mean of eligible historical passenger observations from:

- 14 days earlier.
- 21 days earlier.
- 28 days earlier.

Each historical observation must belong to the same route and exact clock hour as the target record.

The baseline applies the following availability rule:

Historical observation timestamp + 1 hour + 7-day publication delay must be less than or equal to the forecast issue time.

The one-hour observation-availability allowance and seven-day publication-delay assumption are applied separately to each historical observation.

At least two eligible historical observations are required to calculate a seasonal average. Missing observations are not replaced with zero.

For this test set, all three eligible historical observations were available for every target record. Therefore, every seasonal-average prediction used all three historical values.

### 5.4 One-Week Same-Hour Availability Audit

The seven-day same-hour historical observation was also examined.

Under the current issue-time and availability assumptions, a seven-day-old observation becomes available one hour after the beginning of the target hour. It is therefore not eligible at the forecast issue time.

The one-week same-hour baseline produced zero eligible predictions and was excluded from the performance comparison. It is retained as an availability audit rather than presented as an evaluated forecasting method.

### 5.5 Common-row evaluation

Extra Trees, Latest Available, Two-Week Same-Hour and Availability-Aware Seasonal Average were compared on the same 17,168 test records.

The one-week candidate was excluded because it had no eligible observations.

## 6. Overall Test Performance

### 6.1 Test metrics

| Method | Test records | MAE | RMSE | WAPE |
|---|---:|---:|---:|---:|
| Extra Trees | 17,168 | 63.77 | 100.07 | 11.93% |
| Latest Available Baseline | 17,168 | 142.11 | 220.73 | 26.58% |
| Two-Week Same-Hour Baseline | 17,168 | 69.38 | 117.29 | 12.98% |
| **Availability-Aware Seasonal Average** | **17,168** | **59.77** | **98.47** | **11.18%** |

The Availability-Aware Seasonal Average achieved the lowest MAE, RMSE and WAPE among the four evaluated methods.

### 6.2 Relative MAE comparison

Extra Trees achieved:

- **55.13% lower MAE** than the Latest Available Baseline.
- **8.09% lower MAE** than the Two-Week Same-Hour Baseline.

However, the Availability-Aware Seasonal Average achieved approximately **6.27% lower MAE than Extra Trees**, using Extra Trees MAE as the reference.

The seasonal average also achieved lower RMSE and WAPE than Extra Trees.

Consequently, Extra Trees cannot be described as the strongest overall method on this test set. The seasonal average is the strongest overall method among the four evaluated approaches under the declared availability assumptions.

The results still show that Extra Trees improves substantially on the Latest Available Baseline and the Two-Week Same-Hour Baseline.

### 6.3 Mean signed error

| Method | Mean signed error |
|---|---:|
| Extra Trees | +22.07 |
| Latest Available Baseline | +4.15 |
| Two-Week Same-Hour Baseline | +3.36 |
| Availability-Aware Seasonal Average | +6.81 |

Signed error is calculated as:

`Predicted passengers - Actual passengers`

The positive Extra Trees value indicates an average tendency to overpredict across the test records. The seasonal average also has a positive mean signed error, but its average signed error is smaller.

A positive mean signed error does not mean that every individual prediction was an overprediction.

## 7. Prediction Coverage

The four evaluated methods produced predictions for every eligible test record. The one-week same-hour candidate did not produce any eligible predictions.

### 7.1 Coverage counts

| Coverage measure | Records |
|---|---:|
| Full test records | 17,168 |
| Extra Trees predictions | 17,168 |
| Latest Available Baseline predictions | 17,168 |
| One-Week Same-Hour eligible observations | 0 |
| Two-Week Same-Hour predictions | 17,168 |
| Availability-Aware Seasonal Average predictions | 17,168 |
| Common comparison records | 17,168 |

### 7.2 Coverage percentages

| Method or candidate | Prediction coverage |
|---|---:|
| Extra Trees | 100% |
| Latest Available Baseline | 100% |
| One-Week Same-Hour candidate | 0% |
| Two-Week Same-Hour Baseline | 100% |
| Availability-Aware Seasonal Average | 100% |
| Common comparison | 100% |

The seasonal-average coverage result is supported by the row-level prediction audit. All 17,168 records had three available historical observations at 14, 21 and 28 days before the target timestamp.

The seven-day historical observations were unavailable for all 17,168 records under the current issue-time policy.

This coverage result applies to the prepared test dataset and the selected availability policy. It does not establish that every possible route and future timestamp will have sufficient history for a forecast.

## 8. Route-wise Performance

Each selected route contributed 2,146 test records.

| Route | Extra Trees MAE | Latest Available MAE | Two-Week Same-Hour MAE | Seasonal Average MAE |
|---|---:|---:|---:|---:|
| B6 | 56.77 | 132.32 | 60.20 | **52.61** |
| BX12+ | 52.73 | 144.08 | 61.34 | **52.58** |
| M101 | 69.54 | 115.54 | 68.18 | **57.91** |
| M15 | **67.59** | 122.14 | 78.98 | 70.13 |
| M15+ | **85.22** | 277.15 | 114.22 | 99.08 |
| Q27 | 59.19 | 90.21 | 46.37 | **40.72** |
| Q44+ | 56.60 | 140.18 | 65.66 | **54.67** |
| Q58 | 62.53 | 115.25 | 60.11 | **50.49** |

### 8.1 Route-level observations

Extra Trees achieved lower MAE than the Latest Available Baseline on all eight routes.

The Availability-Aware Seasonal Average achieved lower MAE than Extra Trees on six routes:

- B6
- BX12+
- M101
- Q27
- Q44+
- Q58

Extra Trees achieved lower MAE than the seasonal average on:

- M15
- M15+

The difference between Extra Trees and the seasonal average on BX12+ was small. The seasonal average achieved an MAE of approximately 52.58, compared with 52.73 for Extra Trees.

M15+ recorded the highest Extra Trees MAE at 85.22. Its seasonal-average MAE was also relatively high at 99.08, although lower than the Latest Available and Two-Week Same-Hour baselines.

Q27 had an Extra Trees MAE of 59.19, while the Two-Week Same-Hour Baseline achieved 46.37 and the seasonal average achieved 40.72.

These differences show that forecasting performance varies by route. The network-wide result should not be interpreted as evidence that one method is best for every route.

## 9. Day-Type Performance

The test results were evaluated separately for weekdays and weekends.

| Day type | Records | Extra Trees MAE | Latest Available MAE | Two-Week Same-Hour MAE | Seasonal Average MAE |
|---|---:|---:|---:|---:|---:|
| Weekday | 12,176 | 68.91 | 162.66 | 73.12 | **62.67** |
| Weekend | 4,992 | **51.23** | 91.99 | 60.26 | 52.71 |

The Availability-Aware Seasonal Average achieved lower MAE than Extra Trees on weekdays.

Extra Trees achieved slightly lower MAE than the seasonal average on weekends.

The absolute error for both methods was higher on weekdays than on weekends in this test sample. These results describe the evaluated records and do not independently establish why the error differs between day types.

## 10. Demand-Level Performance

The evaluation grouped test observations into low, medium and high demand categories.

The groups were determined separately within each route using the actual passenger counts in the common test records:

- **Low:** Actual demand at or below the route-specific 33rd percentile.
- **Medium:** Actual demand greater than the route-specific 33rd percentile and less than or equal to the route-specific 67th percentile.
- **High:** Actual demand greater than the route-specific 67th percentile.

These are retrospective evaluation groups. They are not inputs to the forecasting model.

### 10.1 Extra Trees diagnostic metrics

| Demand level | Records | Extra Trees MAE | Extra Trees RMSE | Extra Trees WAPE |
|---|---:|---:|---:|---:|
| Low | 5,727 | 19.02 | 36.90 | 18.95% |
| Medium | 5,722 | 77.36 | 115.99 | 14.43% |
| High | 5,719 | 94.99 | 123.42 | 9.81% |

### 10.2 Baseline comparison by demand level

| Demand level | Extra Trees MAE | Latest Available MAE | Two-Week Same-Hour MAE | Seasonal Average MAE |
|---|---:|---:|---:|---:|
| Low | 19.02 | 67.63 | 20.89 | **17.92** |
| Medium | 77.36 | 157.59 | 80.57 | **71.11** |
| High | 94.99 | 201.20 | 106.75 | **90.35** |

The Availability-Aware Seasonal Average achieved lower MAE than Extra Trees in all three demand categories.

The WAPE percentage is higher in the low-demand category even though its absolute MAE is lower. This is because WAPE is calculated relative to the total actual passenger count in each group. Smaller actual totals can produce larger percentage errors.

The exact numerical thresholds used to assign the demand categories should be retained with the evaluation configuration so that the grouping can be reproduced independently.

## 11. Hourly Performance Analysis

The following table compares the MAE of all four evaluated methods by target hour.

| Hour | Extra Trees MAE | Latest Available MAE | Two-Week Same-Hour MAE | Seasonal Average MAE |
|---|---:|---:|---:|---:|
| 00:00 | 20.18 | 73.99 | 20.94 | **17.57** |
| 01:00 | **10.34** | 38.82 | 12.42 | 10.45 |
| 02:00 | **4.99** | 24.85 | 6.35 | 5.49 |
| 03:00 | 5.35 | 9.94 | 6.30 | **5.29** |
| 04:00 | 13.40 | 62.69 | 13.69 | **11.25** |
| 05:00 | 27.91 | 177.03 | 30.01 | **25.54** |
| 06:00 | 77.65 | 340.71 | 69.41 | **62.39** |
| 07:00 | 130.56 | 334.95 | 115.90 | **107.43** |
| 08:00 | 109.67 | 186.04 | 118.65 | **104.09** |
| 09:00 | 81.18 | 311.80 | 87.51 | **74.67** |
| 10:00 | 71.47 | 163.45 | 78.49 | **63.99** |
| 11:00 | **70.54** | 89.00 | 84.19 | 70.83 |
| 12:00 | **79.72** | 98.25 | 92.71 | 80.40 |
| 13:00 | 91.90 | 100.73 | 97.50 | **85.82** |
| 14:00 | 102.38 | 106.35 | 105.62 | **90.41** |
| 15:00 | 104.44 | 115.64 | 103.10 | **87.24** |
| 16:00 | 101.59 | 126.03 | 111.48 | **96.28** |
| 17:00 | 95.78 | 136.43 | 118.13 | **103.67** |
| 18:00 | 90.83 | 215.42 | 102.39 | **88.17** |
| 19:00 | **71.96** | 206.20 | 85.53 | 75.28 |
| 20:00 | **57.94** | 152.54 | 68.68 | 57.95 |
| 21:00 | **46.70** | 136.98 | 56.97 | 47.20 |
| 22:00 | 37.08 | 107.74 | 45.88 | **36.65** |
| 23:00 | 25.83 | 95.30 | 31.82 | **25.31** |

### 11.1 Hourly observations

Extra Trees achieved lower MAE than the Latest Available Baseline in all 24 hourly groups.

The Availability-Aware Seasonal Average achieved lower MAE than Extra Trees in 16 of the 24 hourly groups.

Extra Trees achieved lower MAE than the seasonal average in eight hourly groups:

- 01:00
- 02:00
- 11:00
- 12:00
- 17:00
- 19:00
- 20:00
- 21:00

The seasonal average performed better in the remaining 16 hourly groups.

The lowest Extra Trees hourly MAE was approximately 4.99 at 02:00.

The highest Extra Trees hourly MAE was approximately 130.56 at 07:00.

The results show that forecasting errors vary considerably by hour. Morning hours, particularly 07:00 and 08:00, deserve additional investigation. The higher errors do not, by themselves, establish a cause such as congestion, overcrowding or insufficient service.

## 12. Interpretation of Current Results

The current evaluation supports the following findings:

1. Extra Trees achieved a test MAE of 63.77, RMSE of 100.07 and WAPE of 11.93%.
2. Extra Trees achieved 55.13% lower MAE than the Latest Available Baseline.
3. Extra Trees achieved 8.09% lower MAE than the Two-Week Same-Hour Baseline.
4. The Availability-Aware Seasonal Average achieved the lowest overall MAE, RMSE and WAPE among the four evaluated methods.
5. The seasonal average achieved approximately 6.27% lower MAE than Extra Trees, using Extra Trees MAE as the reference.
6. All four evaluated methods achieved 100% prediction coverage on the 17,168 common test records.
7. The one-week same-hour candidate had zero eligible observations under the declared availability policy and was therefore excluded from performance comparison.
8. The seasonal average achieved lower MAE than Extra Trees on six of eight routes.
9. Extra Trees achieved lower MAE than the seasonal average on M15 and M15+.
10. The seasonal average achieved lower MAE on weekdays, while Extra Trees performed slightly better on weekends.
11. The seasonal average achieved lower MAE in all three demand-level groups.
12. The seasonal average achieved lower MAE in 16 of the 24 hourly groups.
13. The positive mean signed error indicates an average tendency to overpredict for Extra Trees.

These findings indicate that the availability-aware seasonal average is the strongest overall method in the current test comparison. Extra Trees remains a useful trained machine-learning model and performs better than the seasonal average in some route, hour and day-type groups.

The results support retaining both methods for further investigation rather than claiming that Extra Trees is universally superior.

## 13. GTFS Integration and Evidence Boundaries

The current forecasting model uses demand-derived and calendar features. The current model feature list does not include GTFS scheduled-service predictors.

A separate demandâ€“GTFS profile comparison was conducted using:

- `data/demand_forecasting_predictions_availability_v1.csv`
- `data/gtfs/processed/route_schedule_hourly_by_day_type.csv`

That analysis matched weekday and weekend route-hour profiles for the eight selected routes. However, the demand observations end on 1 September 2026, while the selected GTFS schedule profile begins on 12 October 2026.

Consequently, the profile comparison is not same-date operational validation. It does not prove that scheduled trips were operated, establish passenger capacity or establish service adequacy.

The separate alignment report is:

`reports/demand_schedule_alignment_analysis.md`

GTFS schedule inputs should only be added to a future forecasting model after a controlled comparison using identical eligible dates, partitions and test rows.

## 14. Limitations

The current experiment has the following limitations:

1. **Assumed publication delay:** The seven-day historical availability policy is an explicit assumption. Actual publication and ingestion timestamps have not been independently verified for every observation.

2. **Retrospective evaluation:** The results come from chronological historical testing. They do not establish live operational forecasting performance.

3. **Demand-only model:** GTFS schedule variables are not predictors in the current Extra Trees model.

4. **Passenger-count interpretation:** Hourly passenger boarding estimates do not measure unique passengers, simultaneous onboard occupancy or vehicle capacity.

5. **Route-level differences:** The seasonal average outperforms Extra Trees on six routes, while Extra Trees performs better on two routes. Neither method is uniformly best across all routes.

6. **Demand-level grouping:** The exact low, medium and high classification cutoffs should be documented alongside the evaluation configuration. The groups are based on actual test demand and are retrospective diagnostics, not information available when making a forecast.

7. **One-week baseline availability:** The exact seven-day same-hour historical observation is unavailable at the issue time under the current one-hour observation delay and seven-day publication-delay assumption. It is audited but cannot be evaluated as a baseline without changing the availability assumptions or forecast timing.

8. **Seasonal baseline scope:** The seasonal average uses the eligible 14-, 21- and 28-day same-route, same-hour observations. Its results are conditional on the declared availability assumptions and the prepared historical dataset.

9. **No live validation:** The model has not been evaluated against a verified live passenger-count feed.

10. **No causal interpretation:** Prediction errors and differences between demand and scheduled-service profiles do not establish why a route or time period performs differently.

## 15. Further Work

The following improvements are recommended:

1. Verify actual publication or ingestion timestamps where possible and distinguish verified availability from the assumed seven-day policy.
2. Retain the one-week same-hour availability audit and clearly document why it is not an eligible baseline under the current issue-time policy.
3. Continue comparing Extra Trees against the Latest Available, Two-Week Same-Hour and Availability-Aware Seasonal Average methods on identical test records.
4. Investigate route-specific differences, particularly M15 and M15+, where Extra Trees performs better than the seasonal average.
5. Investigate higher-error hours, particularly 06:00â€“08:00, and the differences between weekday and weekend performance.
6. Record the exact low, medium and high demand thresholds used by the evaluation pipeline.
7. Preserve chronological train, validation and test partitions for all future model comparisons.
8. If GTFS predictors are introduced, perform a controlled demand-only versus demand-plus-schedule experiment using identical dates, partitions and eligible rows.
9. Continue reporting MAE, RMSE, WAPE, coverage and route/time/day-type/demand-level breakdowns.
10. Preserve model artifacts, preprocessing rules, feature order, dataset fingerprints and evaluation outputs for reproducibility.

## 16. Output Files

### Model and prediction artifacts

| File | Purpose |
|---|---|
| `models/extra_trees_demand_model.joblib` | Trained Extra Trees model |
| `data/demand_forecasting_predictions_availability_v1.csv` | Availability-aware forecast predictions |

### Evaluation outputs

| File | Purpose |
|---|---|
| `data/evaluation_v2/overall_common_rows.csv` | Overall metrics on common test rows |
| `data/evaluation_v2/full_test_coverage.csv` | Test prediction and baseline coverage |
| `data/evaluation_v2/comparison_by_route.csv` | Route-wise comparison of all four evaluated methods |
| `data/evaluation_v2/comparison_by_hour.csv` | Hourly performance comparison |
| `data/evaluation_v2/comparison_by_day_type.csv` | Weekday and weekend comparison |
| `data/evaluation_v2/comparison_by_demand_level.csv` | Low, medium and high demand comparison |
| `data/evaluation_v2/seasonal_baseline_prediction_audit.csv` | Row-level historical lag availability and seasonal-average audit |

### Related analysis report

| File | Purpose |
|---|---|
| `reports/demand_schedule_alignment_analysis.md` | Separate demand and GTFS schedule profile comparison |

---

## Conclusion

The current availability-aware Extra Trees model achieved a test MAE of 63.77, RMSE of 100.07 and WAPE of 11.93% across 17,168 hourly test records.

It improved on the Latest Available and Two-Week Same-Hour baselines at the network level. However, the Availability-Aware Seasonal Average achieved the strongest overall test performance, with an MAE of 59.77, RMSE of 98.47 and WAPE of 11.18%.

The seasonal average achieved 100% coverage and used three eligible historical observations for every test record. The row-level audit confirmed that the historical observations were available at the forecast issue time under the declared seven-day publication-delay and one-hour observation-availability assumptions. The one-week same-hour observation was unavailable for all test records and was correctly excluded.

The results provide evidence of useful retrospective forecasting performance under the declared availability assumptions. They do not establish live forecasting capability, completed service performance or passenger occupancy.

Further work should verify historical publication timing, investigate route- and hour-specific differences, document demand-level thresholds and preserve the reproducibility of the baseline evaluation.

The strongest overall method in this experiment is the Availability-Aware Seasonal Average, while Extra Trees remains a competitive trained forecasting model with advantages in selected route and time-period groups.
