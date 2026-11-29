
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor, ExtraTreesRegressor
from sklearn.metrics import (
    mean_absolute_error,
    mean_squared_error,
    r2_score
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder


# ============================================================
# 1. CONFIGURATION
# ============================================================

INPUT_FILE = "data/demand_forecasting_features.csv"

VALIDATION_FILE = "data/model_validation_results_availability_v1.csv"
PREDICTIONS_FILE = "data/demand_forecasting_predictions_availability_v1.csv"
COMPARISON_FILE = "data/model_comparison_results_availability_v1.csv"
ROUTE_RESULTS_FILE = "data/model_performance_by_route_availability_v1.csv"

MODEL_DIR = Path("models")
MODEL_FILE = MODEL_DIR / "extra_trees_demand_model.joblib"
METADATA_FILE = MODEL_DIR / "demand_model_metadata.json"

PUBLICATION_DELAY_DAYS = 7

FEATURES = [
    "bus_route",
    "hour",
    "day_of_week",
    "day_of_month",
    "month",
    "is_weekend",
    "demand_latest_available",
    "historical_observation_age_hours"
]

CATEGORICAL_FEATURES = [
    "bus_route"
]

NUMERIC_FEATURES = [
    feature for feature in FEATURES
    if feature not in CATEGORICAL_FEATURES
]

TARGET = "total_passengers"


# ============================================================
# 2. METRIC FUNCTION
# ============================================================

def calculate_metrics(actual, predicted):

    actual = np.asarray(actual, dtype=float)
    predicted = np.asarray(predicted, dtype=float)

    mae = mean_absolute_error(actual, predicted)

    rmse = np.sqrt(
        mean_squared_error(actual, predicted)
    )

    total_actual = np.sum(np.abs(actual))

    if total_actual == 0:
        wape = np.nan
    else:
        wape = (
            np.sum(np.abs(actual - predicted))
            / total_actual
        ) * 100

    r2 = r2_score(actual, predicted)

    return {
        "mae": mae,
        "rmse": rmse,
        "wape_percent": wape,
        "r2": r2
    }


# ============================================================
# 3. PREPROCESSOR
# ============================================================

def create_preprocessor():

    return ColumnTransformer(
        transformers=[
            (
                "categorical",
                OneHotEncoder(handle_unknown="ignore"),
                CATEGORICAL_FEATURES
            ),
            (
                "numeric",
                "passthrough",
                NUMERIC_FEATURES
            )
        ]
    )


# ============================================================
# 4. MODEL DEFINITIONS
# ============================================================

def create_models():

    return {
        "Random Forest": RandomForestRegressor(
            n_estimators=100,
            max_depth=15,
            min_samples_split=5,
            random_state=42,
            n_jobs=-1
        ),

        "Extra Trees": ExtraTreesRegressor(
            n_estimators=100,
            max_depth=15,
            min_samples_split=5,
            random_state=42,
            n_jobs=-1
        )
    }


# ============================================================
# 5. LOAD DATA
# ============================================================

print("\nAVAILABILITY-AWARE PASSENGER-DEMAND MODEL EVALUATION")
print("=" * 70)

df = pd.read_csv(INPUT_FILE)

required_columns = list(set(
    FEATURES
    + [
        TARGET,
        "timestamp",
        "forecast_issue_time",
        "historical_observation_time",
        "observation_available_time"
    ]
))

missing_columns = [
    column for column in required_columns
    if column not in df.columns
]

if missing_columns:
    raise ValueError(
        f"Missing required columns: {missing_columns}"
    )

datetime_columns = [
    "timestamp",
    "forecast_issue_time",
    "historical_observation_time",
    "observation_available_time"
]

for column in datetime_columns:
    df[column] = pd.to_datetime(
        df[column],
        errors="coerce"
    )

if df[datetime_columns].isna().any().any():
    raise ValueError(
        "Missing or invalid timestamps detected."
    )

df = df.sort_values(
    ["timestamp", "bus_route"]
).reset_index(drop=True)


# ============================================================
# 6. AVAILABILITY POLICY VALIDATION
# ============================================================

print("\nAVAILABILITY POLICY VALIDATION")
print("-" * 70)

expected_availability = (
    df["historical_observation_time"]
    + pd.Timedelta(hours=1)
    + pd.Timedelta(days=PUBLICATION_DELAY_DAYS)
)

df["calculated_historical_age"] = (
    df["forecast_issue_time"]
    - df["historical_observation_time"]
).dt.total_seconds() / 3600

df["calculated_availability_age"] = (
    df["forecast_issue_time"]
    - df["observation_available_time"]
).dt.total_seconds() / 3600

if not (
    df["forecast_issue_time"] == df["timestamp"]
).all():
    raise ValueError(
        "Forecast issue time does not match target timestamp."
    )

if not (
    df["observation_available_time"] == expected_availability
).all():
    raise ValueError(
        "Historical observation availability timestamp mismatch."
    )

if not (
    df["observation_available_time"]
    <= df["forecast_issue_time"]
).all():
    raise ValueError(
        "Unavailable historical observations detected."
    )

if not (
    df["historical_observation_age_hours"]
    >= 169
).all():
    raise ValueError(
        "Historical observation age below 169 hours."
    )

if not np.allclose(
    df["historical_observation_age_hours"],
    df["calculated_historical_age"],
    atol=0.001
):
    raise ValueError(
        "Historical observation age calculation mismatch."
    )

duplicate_count = df.duplicated(
    subset=["timestamp", "bus_route"]
).sum()

if duplicate_count != 0:
    raise ValueError(
        f"Duplicate route-hour records: {duplicate_count}"
    )

unavailable_count = (
    df["observation_available_time"]
    > df["forecast_issue_time"]
).sum()

if unavailable_count != 0:
    raise ValueError(
        f"Unavailable observations: {unavailable_count}"
    )

if df[FEATURES + [TARGET]].isna().any().any():
    raise ValueError(
        "Missing values found in model features or target."
    )

print(
    "Publication delay assumption:",
    PUBLICATION_DELAY_DAYS,
    "days"
)

print(
    "Forecast issue time: Beginning of target hour"
)

print(
    "Minimum historical age:",
    df["historical_observation_age_hours"].min(),
    "hours"
)

print(
    "Maximum historical age:",
    df["historical_observation_age_hours"].max(),
    "hours"
)

print(
    "Unavailable historical observations:",
    unavailable_count
)

print(
    "Duplicate route-hour records:",
    duplicate_count
)

print("AVAILABILITY VALIDATION: PASSED")

print("\nRecords:", len(df))
print("Routes:", df["bus_route"].nunique())


# ============================================================
# 7. CHRONOLOGICAL TRAIN / VALIDATION / TEST SPLIT
# ============================================================

unique_timestamps = np.sort(
    df["timestamp"].unique()
)

number_of_timestamps = len(unique_timestamps)

train_end = int(number_of_timestamps * 0.70)

validation_end = (
    train_end
    + int(number_of_timestamps * 0.15)
)

train_timestamps = unique_timestamps[:train_end]

validation_timestamps = unique_timestamps[
    train_end:validation_end
]

test_timestamps = unique_timestamps[
    validation_end:
]

train = df[
    df["timestamp"].isin(train_timestamps)
].copy()

validation = df[
    df["timestamp"].isin(validation_timestamps)
].copy()

test = df[
    df["timestamp"].isin(test_timestamps)
].copy()

print("\nDATA SPLIT")
print("-" * 70)

for name, part in [
    ("Training", train),
    ("Validation", validation),
    ("Testing", test)
]:

    print(f"{name} records:", len(part))

    print(
        f"{name} dates:",
        part["timestamp"].min(),
        "to",
        part["timestamp"].max()
    )

print(
    "Unique timestamps:",
    number_of_timestamps
)

if (
    train["timestamp"].max()
    >= validation["timestamp"].min()
):
    raise ValueError("Training and validation periods overlap.")

if (
    validation["timestamp"].max()
    >= test["timestamp"].min()
):
    raise ValueError("Validation and test periods overlap.")


# ============================================================
# 8. PREPARE FEATURES AND TARGET
# ============================================================

X_train = train[FEATURES]
y_train = train[TARGET]

X_validation = validation[FEATURES]
y_validation = validation[TARGET]

X_combined = pd.concat(
    [X_train, X_validation],
    axis=0
)

y_combined = pd.concat(
    [y_train, y_validation],
    axis=0
)


# ============================================================
# 9. TRAIN AND COMPARE MODELS
# ============================================================

validation_results = []

models = create_models()

for model_name, estimator in models.items():

    print(f"\nTraining {model_name}...")

    model_pipeline = Pipeline([
        ("preprocessor", create_preprocessor()),
        ("model", estimator)
    ])

    model_pipeline.fit(
        X_train,
        y_train
    )

    validation_predictions = model_pipeline.predict(
        X_validation
    )

    metrics = calculate_metrics(
        y_validation,
        validation_predictions
    )

    validation_results.append({
        "model": model_name,
        **metrics
    })


validation_df = pd.DataFrame(
    validation_results
)

validation_df = validation_df.sort_values(
    "mae"
).reset_index(drop=True)

validation_df.to_csv(
    VALIDATION_FILE,
    index=False
)

print("\nVALIDATION RESULTS")
print("-" * 70)

print(
    validation_df.round(4).to_string(index=False)
)

best_model_name = validation_df.iloc[0]["model"]

print("\nSelected model:", best_model_name)
print("Selection criterion: Lowest validation MAE")


# ============================================================
# 10. RETRAIN SELECTED MODEL
# ============================================================

print("\nRETRAINING SELECTED MODEL")
print("-" * 70)

final_model = Pipeline([
    ("preprocessor", create_preprocessor()),
    ("model", create_models()[best_model_name])
])

final_model.fit(
    X_combined,
    y_combined
)


# ============================================================
# 10A. SAVE FINAL TRAINED MODEL
# ============================================================

MODEL_DIR.mkdir(
    parents=True,
    exist_ok=True
)

joblib.dump(
    final_model,
    MODEL_FILE
)

metadata = {
    "model_name": best_model_name,
    "model_file": str(MODEL_FILE),
    "target": TARGET,
    "features": FEATURES,
    "categorical_features": CATEGORICAL_FEATURES,
    "numeric_features": NUMERIC_FEATURES,
    "publication_delay_assumption_days": PUBLICATION_DELAY_DAYS,
    "forecast_issue_time_definition": "Beginning of target hour",
    "minimum_historical_observation_age_hours": 169,
    "training_records": int(len(train)),
    "validation_records": int(len(validation)),
    "retraining_records": int(len(X_combined)),
    "test_records": int(len(test)),
    "training_start": str(train["timestamp"].min()),
    "training_end": str(train["timestamp"].max()),
    "validation_start": str(validation["timestamp"].min()),
    "validation_end": str(validation["timestamp"].max()),
    "test_start": str(test["timestamp"].min()),
    "test_end": str(test["timestamp"].max()),
    "validation_selection_criterion": "Lowest validation MAE",
    "publication_delay_note": (
        "Seven-day delay is an experimental assumption, "
        "not a verified MTA publication guarantee."
    )
}

with open(
    METADATA_FILE,
    "w",
    encoding="utf-8"
) as metadata_file:

    json.dump(
        metadata,
        metadata_file,
        indent=4
    )

print("\nSAVED MODEL")
print("-" * 70)
print("Model:", MODEL_FILE)
print("Metadata:", METADATA_FILE)


# ============================================================
# 11. TEST EVALUATION
# ============================================================

X_test = test[FEATURES]
y_test = test[TARGET]

test_predictions = pd.Series(
    final_model.predict(X_test),
    index=test.index
)

baseline_predictions = test[
    "demand_latest_available"
]

model_metrics = calculate_metrics(
    y_test,
    test_predictions
)

baseline_metrics = calculate_metrics(
    y_test,
    baseline_predictions
)

comparison_df = pd.DataFrame([
    {
        "model": best_model_name,
        **model_metrics
    },
    {
        "model": "Latest Available Demand Baseline",
        **baseline_metrics
    }
])

comparison_df.to_csv(
    COMPARISON_FILE,
    index=False
)

improvement = (
    (
        baseline_metrics["mae"]
        - model_metrics["mae"]
    )
    / baseline_metrics["mae"]
) * 100

print("\nFINAL TEST RESULTS")
print("-" * 70)

print(
    comparison_df.round(4).to_string(index=False)
)

print(
    f"\nMAE improvement over baseline: {improvement:.2f} %"
)


# ============================================================
# 12. SAVE TEST PREDICTIONS AND PROVENANCE
# ============================================================

prediction_df = test[
    [
        "timestamp",
        "forecast_issue_time",
        "bus_route",
        "historical_observation_time",
        "observation_available_time",
        "historical_observation_age_hours"
    ]
].copy()

prediction_df["actual_passengers"] = y_test

prediction_df["baseline_predictions"] = (
    baseline_predictions
)

prediction_df["target_period_end"] = (
    prediction_df["timestamp"]
    + pd.Timedelta(hours=1)
)

prediction_df["selected_model"] = best_model_name

prediction_df["predicted_passengers"] = (
    test_predictions
)

prediction_df[
    "publication_delay_assumption_days"
] = PUBLICATION_DELAY_DAYS

prediction_df = prediction_df[
    [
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
        "publication_delay_assumption_days"
    ]
]

prediction_df.to_csv(
    PREDICTIONS_FILE,
    index=False
)


# ============================================================
# 13. ROUTE-WISE TEST EVALUATION
# ============================================================

route_results = []

for route, group in prediction_df.groupby("bus_route"):

    actual = group["actual_passengers"]

    predicted = group["predicted_passengers"]

    baseline = group["baseline_predictions"]

    model_route_metrics = calculate_metrics(
        actual,
        predicted
    )

    baseline_route_metrics = calculate_metrics(
        actual,
        baseline
    )

    route_results.append({

        "bus_route": route,

        "test_records": len(group),

        "selected_model": best_model_name,

        "model_mae": model_route_metrics["mae"],

        "model_rmse": model_route_metrics["rmse"],

        "model_wape_percent": model_route_metrics["wape_percent"],

        "model_r2": model_route_metrics["r2"],

        "baseline_mae": baseline_route_metrics["mae"],

        "baseline_rmse": baseline_route_metrics["rmse"],

        "baseline_wape_percent": baseline_route_metrics["wape_percent"]

    })


route_df = pd.DataFrame(route_results)

route_df = route_df.sort_values(
    "model_mae"
).reset_index(drop=True)

route_df.to_csv(
    ROUTE_RESULTS_FILE,
    index=False
)

print("\nROUTE-WISE TEST PERFORMANCE")
print("-" * 70)

print(
    route_df.round(4).to_string(index=False)
)


# ============================================================
# 14. OUTPUT SUMMARY
# ============================================================

print("\nOUTPUT FILES")
print("-" * 70)

print("Validation results:", VALIDATION_FILE)
print("Test predictions:", PREDICTIONS_FILE)
print("Model comparison:", COMPARISON_FILE)
print("Route-wise performance:", ROUTE_RESULTS_FILE)
print("Trained model:", MODEL_FILE)
print("Model metadata:", METADATA_FILE)

print("\nAvailability-aware model evaluation completed.")
