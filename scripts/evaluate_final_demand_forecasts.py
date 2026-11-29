from pathlib import Path

import numpy as np
import pandas as pd


# ============================================================
# CONFIGURATION
# ============================================================

INPUT_FILE = Path("data/demand_forecasting_predictions_availability_v1.csv")
OUTPUT_DIR = Path("data/evaluation")

EXPECTED_MODEL = "Extra Trees"
EXPECTED_ROUTES = {
    "B6", "BX12+", "M101", "M15", "M15+", "Q27", "Q44+", "Q58"
}

REQUIRED_COLUMNS = [
    "timestamp",
    "forecast_issue_time",
    "bus_route",
    "actual_passengers",
    "historical_observation_time",
    "observation_available_time",
    "historical_observation_age_hours",
    "baseline_predictions",
    "target_period_end",
    "selected_model",
    "predicted_passengers",
    "publication_delay_assumption_days",
]


# ============================================================
# LOAD AND VALIDATE
# ============================================================

print("Loading final forecast predictions...")

if not INPUT_FILE.exists():
    raise FileNotFoundError(f"Input file not found: {INPUT_FILE}")

df = pd.read_csv(INPUT_FILE)

missing_columns = sorted(set(REQUIRED_COLUMNS) - set(df.columns))
if missing_columns:
    raise ValueError(f"Missing required columns: {missing_columns}")

if df.empty:
    raise ValueError("Prediction file is empty.")

if df[REQUIRED_COLUMNS].isna().any().any():
    raise ValueError("Missing values found in required columns.")

time_columns = [
    "timestamp",
    "forecast_issue_time",
    "historical_observation_time",
    "observation_available_time",
    "target_period_end",
]

for column in time_columns:
    df[column] = pd.to_datetime(df[column], errors="raise")

numeric_columns = [
    "actual_passengers",
    "baseline_predictions",
    "predicted_passengers",
    "historical_observation_age_hours",
    "publication_delay_assumption_days",
]

for column in numeric_columns:
    df[column] = pd.to_numeric(df[column], errors="raise")

if not np.isfinite(df[numeric_columns].to_numpy(dtype=float)).all():
    raise ValueError("Non-finite numeric values found.")

if (df[["actual_passengers", "baseline_predictions",
        "predicted_passengers"]] < 0).any().any():
    raise ValueError("Negative actuals or predictions found.")

if set(df["selected_model"].unique()) != {EXPECTED_MODEL}:
    raise ValueError(
        f"Unexpected model labels: {df['selected_model'].unique().tolist()}"
    )

if set(df["bus_route"].unique()) != EXPECTED_ROUTES:
    raise ValueError(
        f"Unexpected route set: {sorted(df['bus_route'].unique())}"
    )

if df.duplicated(["bus_route", "timestamp"]).any():
    raise ValueError("Duplicate route-hour forecast records found.")

if not (df["timestamp"] == df["forecast_issue_time"]).all():
    raise ValueError("Forecast issue time does not match target timestamp.")

if not (
    df["target_period_end"] == df["timestamp"] + pd.Timedelta(hours=1)
).all():
    raise ValueError("Invalid target period end.")

if not (
    df["observation_available_time"] <= df["forecast_issue_time"]
).all():
    raise ValueError("Historical observation was unavailable at issue time.")

if not (
    df["historical_observation_time"]
    <= df["observation_available_time"]
).all():
    raise ValueError("Historical observation chronology is invalid.")

if not (
    df["publication_delay_assumption_days"] == 7
).all():
    raise ValueError("Unexpected publication delay assumption.")

if not (
    df["historical_observation_age_hours"] >= 0
).all():
    raise ValueError("Negative historical observation age found.")

print(f"Validated records: {len(df):,}")
print(f"Routes: {df['bus_route'].nunique()}")
print(f"Model: {EXPECTED_MODEL}")


# ============================================================
# ERROR COLUMNS
# ============================================================

df["model_error"] = (
    df["predicted_passengers"] - df["actual_passengers"]
)
df["model_absolute_error"] = df["model_error"].abs()

df["baseline_error"] = (
    df["baseline_predictions"] - df["actual_passengers"]
)
df["baseline_absolute_error"] = df["baseline_error"].abs()

df["hour"] = df["timestamp"].dt.hour
df["day_type"] = np.where(
    df["timestamp"].dt.dayofweek >= 5, "Weekend", "Weekday"
)


# ============================================================
# METRIC FUNCTION
# ============================================================

def calculate_metrics(group):
    actual = group["actual_passengers"].to_numpy(dtype=float)
    predicted = group["predicted_passengers"].to_numpy(dtype=float)
    baseline = group["baseline_predictions"].to_numpy(dtype=float)

    model_error = predicted - actual
    baseline_error = baseline - actual

    actual_total = actual.sum()

    model_wape = (
        np.abs(model_error).sum() / actual_total * 100
        if actual_total > 0 else np.nan
    )

    baseline_wape = (
        np.abs(baseline_error).sum() / actual_total * 100
        if actual_total > 0 else np.nan
    )

    eligible = len(group)
    model_covered = int(np.isfinite(predicted).sum())
    baseline_covered = int(np.isfinite(baseline).sum())

    model_mae = np.mean(np.abs(model_error))
    baseline_mae = np.mean(np.abs(baseline_error))

    improvement = (
        (baseline_mae - model_mae) / baseline_mae * 100
        if baseline_mae > 0 else np.nan
    )

    return {
        "records": eligible,
        "model_prediction_count": model_covered,
        "model_coverage_percent": model_covered / eligible * 100,
        "baseline_prediction_count": baseline_covered,
        "baseline_coverage_percent": baseline_covered / eligible * 100,
        "model_mae": model_mae,
        "model_rmse": np.sqrt(np.mean(model_error ** 2)),
        "model_wape_percent": model_wape,
        "model_mean_error": np.mean(model_error),
        "baseline_mae": baseline_mae,
        "baseline_rmse": np.sqrt(np.mean(baseline_error ** 2)),
        "baseline_wape_percent": baseline_wape,
        "mae_improvement_percent": improvement,
    }


def grouped_metrics(data, group_column):
    rows = []

    for group_value, group in data.groupby(group_column, sort=True):
        row = {group_column: group_value}
        row.update(calculate_metrics(group))
        rows.append(row)

    return pd.DataFrame(rows)


# ============================================================
# OVERALL EVALUATION
# ============================================================

overall = pd.DataFrame([calculate_metrics(df)])


# ============================================================
# ROUTE-WISE EVALUATION
# ============================================================

by_route = grouped_metrics(df, "bus_route")


# ============================================================
# HOURLY EVALUATION
# ============================================================

by_hour = grouped_metrics(df, "hour")


# ============================================================
# WEEKDAY / WEEKEND EVALUATION
# ============================================================

by_day_type = grouped_metrics(df, "day_type")


# ============================================================
# ROUTE-RELATIVE DEMAND LEVEL EVALUATION
# ============================================================

# Demand categories are descriptive groups based on actual test
# demand within each route. They are not model input features.

df["demand_level"] = "Medium"

for route in sorted(df["bus_route"].unique()):
    route_mask = df["bus_route"] == route
    route_actual = df.loc[route_mask, "actual_passengers"]

    lower_threshold = route_actual.quantile(1 / 3)
    upper_threshold = route_actual.quantile(2 / 3)

    df.loc[
        route_mask & (df["actual_passengers"] <= lower_threshold),
        "demand_level"
    ] = "Low"

    df.loc[
        route_mask & (df["actual_passengers"] > upper_threshold),
        "demand_level"
    ] = "High"

by_demand_level = grouped_metrics(df, "demand_level")


# ============================================================
# LARGEST FORECAST ERRORS
# ============================================================

largest_errors = df.nlargest(
    50, "model_absolute_error"
)[[
    "timestamp",
    "bus_route",
    "actual_passengers",
    "predicted_passengers",
    "model_error",
    "model_absolute_error",
    "baseline_predictions",
    "baseline_absolute_error",
    "demand_level",
    "day_type",
]]


# ============================================================
# SAVE OUTPUTS
# ============================================================

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

outputs = {
    "overall_metrics.csv": overall,
    "metrics_by_route.csv": by_route,
    "metrics_by_hour.csv": by_hour,
    "metrics_by_day_type.csv": by_day_type,
    "metrics_by_demand_level.csv": by_demand_level,
    "largest_prediction_errors.csv": largest_errors,
}

for filename, result in outputs.items():
    result.to_csv(OUTPUT_DIR / filename, index=False)


# ============================================================
# DISPLAY RESULTS
# ============================================================

pd.set_option("display.max_columns", None)
pd.set_option("display.width", 220)

print("\nOVERALL EVALUATION")
print("=" * 100)
print(overall.round(3).to_string(index=False))

print("\nROUTE-WISE EVALUATION")
print("=" * 100)
print(by_route.round(3).to_string(index=False))

print("\nHOURLY EVALUATION")
print("=" * 100)
print(by_hour.round(3).to_string(index=False))

print("\nWEEKDAY / WEEKEND EVALUATION")
print("=" * 100)
print(by_day_type.round(3).to_string(index=False))

print("\nDEMAND-LEVEL EVALUATION")
print("=" * 100)
print(by_demand_level.round(3).to_string(index=False))

print("\nTOP 10 LARGEST ERRORS")
print("=" * 100)
print(largest_errors.head(10).round(3).to_string(index=False))

print("\nEVALUATION FILES")
for filename in outputs:
    print(OUTPUT_DIR / filename)

print("\nEvaluation completed.")
