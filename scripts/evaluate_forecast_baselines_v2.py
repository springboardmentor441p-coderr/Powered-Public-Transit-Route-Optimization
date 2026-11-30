
from pathlib import Path

import numpy as np
import pandas as pd


# ============================================================
# CONFIGURATION
# ============================================================

PREDICTIONS_FILE = Path(
    "data/demand_forecasting_predictions_availability_v1.csv"
)

FEATURES_FILE = Path(
    "data/demand_forecasting_features.csv"
)

OUTPUT_DIR = Path("data/evaluation_v2")

EXPECTED_ROUTES = {
    "B6", "BX12+", "M101", "M15",
    "M15+", "Q27", "Q44+", "Q58"
}

PUBLICATION_DELAY_DAYS = 7
OBSERVATION_AVAILABILITY_HOURS = 1

# Historical same-route, same-clock-hour lookups.
CANDIDATE_SEASONAL_LAGS_DAYS = [7, 14, 21, 28]

# The seven-day observation is not available at issue time.
# The 14-, 21- and 28-day observations are checked individually.
ELIGIBLE_SEASONAL_LAGS_DAYS = [14, 21, 28]

MINIMUM_SEASONAL_OBSERVATIONS = 2

TWO_WEEK_LAG_DAYS = 14

KEYS = ["timestamp", "bus_route"]


# ============================================================
# LOAD INPUTS
# ============================================================

print("\nAVAILABILITY-AWARE BASELINE EVALUATION")
print("=" * 85)

for path in [PREDICTIONS_FILE, FEATURES_FILE]:
    if not path.exists():
        raise FileNotFoundError(
            f"Required input not found: {path}"
        )

predictions = pd.read_csv(PREDICTIONS_FILE)
features = pd.read_csv(FEATURES_FILE)

prediction_columns = [
    "timestamp",
    "forecast_issue_time",
    "bus_route",
    "actual_passengers",
    "baseline_predictions",
    "predicted_passengers",
    "selected_model",
    "publication_delay_assumption_days",
]

feature_columns = [
    "timestamp",
    "bus_route",
    "total_passengers",
]

for name, data, required in [
    ("Predictions", predictions, prediction_columns),
    ("Features", features, feature_columns),
]:
    missing = sorted(set(required) - set(data.columns))

    if missing:
        raise ValueError(
            f"{name} missing columns: {missing}"
        )


# ============================================================
# VALIDATE AND NORMALIZE
# ============================================================

predictions["timestamp"] = pd.to_datetime(
    predictions["timestamp"],
    errors="raise"
)

predictions["forecast_issue_time"] = pd.to_datetime(
    predictions["forecast_issue_time"],
    errors="raise"
)

features["timestamp"] = pd.to_datetime(
    features["timestamp"],
    errors="raise"
)

numeric_columns = [
    "actual_passengers",
    "baseline_predictions",
    "predicted_passengers",
    "publication_delay_assumption_days",
]

for column in numeric_columns:
    predictions[column] = pd.to_numeric(
        predictions[column],
        errors="raise"
    )

features["total_passengers"] = pd.to_numeric(
    features["total_passengers"],
    errors="raise"
)

if predictions.empty or features.empty:
    raise ValueError("An input dataset is empty.")

if predictions[KEYS].isna().any().any():
    raise ValueError(
        "Missing prediction route/timestamp keys."
    )

if features[
    KEYS + ["total_passengers"]
].isna().any().any():
    raise ValueError(
        "Missing feature route/timestamp/target values."
    )

if predictions.duplicated(KEYS).any():
    raise ValueError(
        "Duplicate prediction route-hour records."
    )

if features.duplicated(KEYS).any():
    raise ValueError(
        "Duplicate feature route-hour records."
    )

if set(predictions["bus_route"].unique()) != EXPECTED_ROUTES:
    raise ValueError(
        "Prediction route set does not match expected routes."
    )

if not (
    predictions["timestamp"]
    == predictions["forecast_issue_time"]
).all():
    raise ValueError(
        "Forecast issue time must equal target-hour timestamp."
    )

if not (
    predictions["publication_delay_assumption_days"]
    == PUBLICATION_DELAY_DAYS
).all():
    raise ValueError(
        "Unexpected publication-delay assumption."
    )

for column in [
    "actual_passengers",
    "baseline_predictions",
    "predicted_passengers",
]:
    values = predictions[column].to_numpy(dtype=float)

    if not np.isfinite(values).all():
        raise ValueError(
            f"Non-finite values in {column}."
        )

    if (values < 0).any():
        raise ValueError(
            f"Negative values in {column}."
        )

historical_values = features[
    "total_passengers"
].to_numpy(dtype=float)

if not np.isfinite(historical_values).all():
    raise ValueError(
        "Non-finite historical target values."
    )

if (historical_values < 0).any():
    raise ValueError(
        "Negative historical passenger counts detected."
    )

print("Prediction records:", len(predictions))
print("Historical feature records:", len(features))
print("Routes:", predictions["bus_route"].nunique())
print(
    "Publication-delay assumption:",
    PUBLICATION_DELAY_DAYS,
    "days"
)


# ============================================================
# BUILD EXACT HISTORICAL SAME-HOUR LOOKUPS
# ============================================================

print("\nBUILDING AVAILABILITY-AWARE SEASONAL BASELINES")
print("-" * 85)

historical = features[
    ["timestamp", "bus_route", "total_passengers"]
].copy()

evaluated = predictions.copy()

# For every target timestamp T, retrieve the same route and
# exact clock hour at T - 7, 14, 21 and 28 calendar days.
#
# Availability rule:
#
# Historical observation timestamp
# + 1 hour
# + 7-day publication delay
# must be <= forecast issue time.
#
# A seven-day-old observation therefore becomes available
# one hour AFTER the beginning of the target hour.
#
# The 14-, 21- and 28-day observations are checked separately.


for lag_days in CANDIDATE_SEASONAL_LAGS_DAYS:

    value_column = f"lag_{lag_days}d_same_hour"
    source_column = f"lag_{lag_days}d_source_timestamp"
    available_at_column = f"lag_{lag_days}d_available_at"
    available_column = f"lag_{lag_days}d_available"

    lookup = historical.rename(
        columns={
            "timestamp": source_column,
            "total_passengers": value_column,
        }
    )

    evaluated[source_column] = (
        evaluated["timestamp"]
        - pd.Timedelta(days=lag_days)
    )

    evaluated = evaluated.merge(
        lookup,
        on=[source_column, "bus_route"],
        how="left",
        validate="one_to_one",
    )

    evaluated[available_at_column] = (
        evaluated[source_column]
        + pd.Timedelta(
            hours=OBSERVATION_AVAILABILITY_HOURS
        )
        + pd.Timedelta(
            days=PUBLICATION_DELAY_DAYS
        )
    )

    evaluated[available_column] = (
        evaluated[value_column].notna()
        & (
            evaluated[available_at_column]
            <= evaluated["forecast_issue_time"]
        )
    )

    # Withhold historical values that were not available
    # at the forecast issue time.

    evaluated.loc[
        ~evaluated[available_column],
        value_column
    ] = np.nan

    print(
        f"{lag_days}-day same-hour lookup:",
        int(evaluated[available_column].sum()),
        "available observations"
    )


# ============================================================
# TWO-WEEK SAME-HOUR BASELINE
# ============================================================

print("\nTWO-WEEK SAME-HOUR BASELINE")
print("-" * 85)

evaluated["two_week_same_hour_baseline"] = (
    evaluated["lag_14d_same_hour"]
)

evaluated["two_week_same_hour_available"] = (
    evaluated["lag_14d_available"]
)

two_week_count = int(
    evaluated["two_week_same_hour_available"].sum()
)

two_week_coverage = (
    two_week_count / len(evaluated) * 100
)

print("Seasonal lag:", TWO_WEEK_LAG_DAYS, "days")
print("Available predictions:", two_week_count)
print(f"Coverage: {two_week_coverage:.2f}%")


# ============================================================
# ONE-WEEK SAME-HOUR AVAILABILITY AUDIT
# ============================================================

print("\nONE-WEEK SAME-HOUR AVAILABILITY AUDIT")
print("-" * 85)

# This is deliberately an availability audit, not an evaluated
# baseline. Under the current issue-time and publication-delay
# assumptions, the seven-day observation is not yet available.

evaluated["one_week_same_hour_baseline"] = (
    evaluated["lag_7d_same_hour"]
)

one_week_count = int(
    evaluated["lag_7d_available"].sum()
)

one_week_coverage = (
    one_week_count / len(evaluated) * 100
)

print("Available predictions:", one_week_count)
print(f"Coverage: {one_week_coverage:.2f}%")

if one_week_count == 0:
    print(
        "The one-week baseline is withheld because its "
        "historical observation becomes available after "
        "the forecast issue time."
    )


# ============================================================
# AVAILABILITY-AWARE SEASONAL AVERAGE
# ============================================================

print("\nAVAILABILITY-AWARE SEASONAL AVERAGE")
print("-" * 85)

# Calculate the mean of eligible historical same-route,
# same-clock-hour observations at 14, 21 and 28 days.
#
# The seven-day observation is excluded because it is not
# available at issue time.
#
# Require at least two eligible historical observations.
# Do not replace missing observations with zero.

eligible_lag_columns = [
    f"lag_{lag_days}d_same_hour"
    for lag_days in ELIGIBLE_SEASONAL_LAGS_DAYS
]

evaluated["seasonal_history_count"] = (
    evaluated[eligible_lag_columns]
    .notna()
    .sum(axis=1)
)

evaluated["availability_aware_seasonal_average"] = (
    evaluated[eligible_lag_columns]
    .mean(axis=1)
)

evaluated.loc[
    evaluated["seasonal_history_count"]
    < MINIMUM_SEASONAL_OBSERVATIONS,
    "availability_aware_seasonal_average"
] = np.nan

evaluated["seasonal_average_available"] = (
    evaluated["availability_aware_seasonal_average"].notna()
)

seasonal_average_count = int(
    evaluated["seasonal_average_available"].sum()
)

seasonal_average_coverage = (
    seasonal_average_count / len(evaluated) * 100
)

print(
    "Eligible historical lags:",
    ELIGIBLE_SEASONAL_LAGS_DAYS
)

print(
    "Minimum historical observations:",
    MINIMUM_SEASONAL_OBSERVATIONS
)

print(
    "Seasonal-average predictions:",
    seasonal_average_count
)

print(
    f"Seasonal-average coverage: "
    f"{seasonal_average_coverage:.2f}%"
)

if seasonal_average_count == 0:
    raise ValueError(
        "No eligible availability-aware seasonal-average "
        "predictions found."
    )


# ============================================================
# COMMON ELIGIBLE ROWS
# ============================================================

# All evaluated methods must use the exact same records.
#
# Methods:
# 1. Extra Trees
# 2. Latest Available Baseline
# 3. Two-Week Same-Hour Baseline
# 4. Availability-Aware Seasonal Average
#
# The one-week baseline is not included because it has no
# eligible observations under the current issue-time policy.

common = evaluated.dropna(
    subset=[
        "predicted_passengers",
        "baseline_predictions",
        "two_week_same_hour_baseline",
        "availability_aware_seasonal_average",
    ]
).copy()

if common.empty:
    raise ValueError(
        "No common eligible rows for baseline comparison."
    )

print("\nCOMMON-ROW COMPARISON")
print("-" * 85)

print("Full test records:", len(evaluated))
print("Common eligible records:", len(common))

print(
    "Common-row coverage:",
    f"{len(common) / len(evaluated) * 100:.2f}%"
)


# ============================================================
# METRIC CALCULATION
# ============================================================

def calculate_metrics(actual, predicted):

    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)

    if len(actual) == 0:
        raise ValueError(
            "Cannot calculate metrics on empty data."
        )

    errors = predicted - actual
    absolute_errors = np.abs(errors)

    total_actual = np.abs(actual).sum()

    wape = (
        absolute_errors.sum() / total_actual * 100
        if total_actual > 0
        else np.nan
    )

    return {
        "prediction_count": len(actual),
        "mae": absolute_errors.mean(),
        "rmse": np.sqrt(np.mean(errors ** 2)),
        "wape_percent": wape,
        "mean_error": errors.mean(),
    }


def comparison_metrics(data):

    actual = data[
        "actual_passengers"
    ].to_numpy(dtype=float)

    methods = {
        "Extra Trees": "predicted_passengers",
        "Latest Available Baseline": "baseline_predictions",
        "Two-Week Same-Hour Baseline":
            "two_week_same_hour_baseline",
        "Availability-Aware Seasonal Average":
            "availability_aware_seasonal_average",
    }

    rows = []

    for method, column in methods.items():

        metrics = calculate_metrics(
            actual,
            data[column].to_numpy(dtype=float)
        )

        rows.append({
            "method": method,
            **metrics,
        })

    result = pd.DataFrame(rows)

    model_mae = result.loc[
        result["method"] == "Extra Trees",
        "mae"
    ].iloc[0]

    # Positive values mean Extra Trees has lower MAE
    # than the corresponding comparison method.

    result["mae_improvement_vs_extra_trees_percent"] = (
        (result["mae"] - model_mae)
        / result["mae"]
        * 100
    )

    result.loc[
        result["method"] == "Extra Trees",
        "mae_improvement_vs_extra_trees_percent"
    ] = 0.0

    return result


# ============================================================
# FULL TEST-SET COVERAGE
# ============================================================

full_test_coverage = pd.DataFrame([{

    "full_test_records": len(evaluated),

    "extra_trees_prediction_count":
        int(evaluated["predicted_passengers"].notna().sum()),

    "latest_available_baseline_count":
        int(evaluated["baseline_predictions"].notna().sum()),

    "one_week_same_hour_baseline_count":
        one_week_count,

    "two_week_same_hour_baseline_count":
        two_week_count,

    "availability_aware_seasonal_average_count":
        seasonal_average_count,

    "extra_trees_coverage_percent":
        evaluated["predicted_passengers"].notna().mean() * 100,

    "latest_available_coverage_percent":
        evaluated["baseline_predictions"].notna().mean() * 100,

    "one_week_same_hour_coverage_percent":
        one_week_coverage,

    "two_week_same_hour_coverage_percent":
        two_week_coverage,

    "availability_aware_seasonal_average_coverage_percent":
        seasonal_average_coverage,

    "common_comparison_records": len(common),

    "common_comparison_coverage_percent":
        len(common) / len(evaluated) * 100,

}])


# ============================================================
# OVERALL COMMON-ROW COMPARISON
# ============================================================

overall = comparison_metrics(common)


# ============================================================
# GROUPED COMPARISONS
# ============================================================

common["hour"] = common["timestamp"].dt.hour

common["day_type"] = np.where(
    common["timestamp"].dt.dayofweek >= 5,
    "Weekend",
    "Weekday",
)

# Descriptive demand groups calculated separately within
# each route.
#
# These are evaluation groups, not forecasting model inputs.
#
# Low: actual demand <= route-specific 33rd percentile.
# Medium: between the route-specific 33rd and 67th percentiles.
# High: actual demand > route-specific 67th percentile.

common["demand_level"] = "Medium"

for route in sorted(common["bus_route"].unique()):

    route_mask = common["bus_route"] == route

    route_actual = common.loc[
        route_mask,
        "actual_passengers"
    ]

    lower = route_actual.quantile(1 / 3)
    upper = route_actual.quantile(2 / 3)

    common.loc[
        route_mask
        & (common["actual_passengers"] <= lower),
        "demand_level"
    ] = "Low"

    common.loc[
        route_mask
        & (common["actual_passengers"] > upper),
        "demand_level"
    ] = "High"


def grouped_comparison(data, column):

    rows = []

    for group_value, group in data.groupby(
        column,
        sort=True
    ):

        result = comparison_metrics(group)

        result.insert(0, column, group_value)

        rows.append(result)

    if not rows:
        return pd.DataFrame()

    return pd.concat(
        rows,
        ignore_index=True
    )


by_route = grouped_comparison(
    common,
    "bus_route"
)

by_hour = grouped_comparison(
    common,
    "hour"
)

by_day_type = grouped_comparison(
    common,
    "day_type"
)

by_demand_level = grouped_comparison(
    common,
    "demand_level"
)


# ============================================================
# SAVE PREDICTION-LEVEL AUDIT
# ============================================================

audit_columns = [
    "timestamp",
    "forecast_issue_time",
    "bus_route",
    "actual_passengers",
    "predicted_passengers",
    "baseline_predictions",

    "lag_7d_source_timestamp",
    "lag_7d_available_at",
    "lag_7d_same_hour",
    "lag_7d_available",

    "lag_14d_source_timestamp",
    "lag_14d_available_at",
    "lag_14d_same_hour",
    "lag_14d_available",

    "lag_21d_source_timestamp",
    "lag_21d_available_at",
    "lag_21d_same_hour",
    "lag_21d_available",

    "lag_28d_source_timestamp",
    "lag_28d_available_at",
    "lag_28d_same_hour",
    "lag_28d_available",

    "two_week_same_hour_baseline",
    "two_week_same_hour_available",

    "seasonal_history_count",
    "availability_aware_seasonal_average",
    "seasonal_average_available",
]

prediction_audit = evaluated[
    audit_columns
].copy()


# ============================================================
# SAVE OUTPUTS
# ============================================================

OUTPUT_DIR.mkdir(
    parents=True,
    exist_ok=True
)

outputs = {

    "full_test_coverage.csv":
        full_test_coverage,

    "overall_common_rows.csv":
        overall,

    "comparison_by_route.csv":
        by_route,

    "comparison_by_hour.csv":
        by_hour,

    "comparison_by_day_type.csv":
        by_day_type,

    "comparison_by_demand_level.csv":
        by_demand_level,

    "seasonal_baseline_prediction_audit.csv":
        prediction_audit,

}

for filename, result in outputs.items():

    result.to_csv(
        OUTPUT_DIR / filename,
        index=False
    )


# ============================================================
# DISPLAY RESULTS
# ============================================================

pd.set_option(
    "display.max_columns",
    None
)

pd.set_option(
    "display.width",
    240
)

print("\nFULL TEST-SET COVERAGE")
print("=" * 110)

print(
    full_test_coverage.round(3).to_string(
        index=False
    )
)

print("\nOVERALL COMMON-ROW COMPARISON")
print("=" * 110)

print(
    overall.round(3).to_string(
        index=False
    )
)

print("\nROUTE-WISE COMPARISON")
print("=" * 110)

print(
    by_route.round(3).to_string(
        index=False
    )
)

print("\nHOURLY COMPARISON")
print("=" * 110)

print(
    by_hour.round(3).to_string(
        index=False
    )
)

print("\nWEEKDAY / WEEKEND COMPARISON")
print("=" * 110)

print(
    by_day_type.round(3).to_string(
        index=False
    )
)

print("\nDEMAND-LEVEL COMPARISON")
print("=" * 110)

print(
    by_demand_level.round(3).to_string(
        index=False
    )
)

print("\nOUTPUT FILES")

for filename in outputs:
    print(OUTPUT_DIR / filename)

print("\nBaseline evaluation completed.")
