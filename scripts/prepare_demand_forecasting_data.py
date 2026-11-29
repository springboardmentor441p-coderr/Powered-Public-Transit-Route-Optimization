
import pandas as pd

INPUT_FILE = "data/hourly_ridership_training_cleaned.csv"
OUTPUT_FILE = "data/demand_forecasting_features.csv"

# Experimental assumption, not a verified MTA publication guarantee.
PUBLICATION_DELAY_DAYS = 7

print("Preparing availability-aware passenger-demand dataset...")

# 1. Load cleaned hourly ridership data
df = pd.read_csv(INPUT_FILE)

df["timestamp"] = pd.to_datetime(
    df["timestamp"],
    errors="coerce"
)

df["total_passengers"] = pd.to_numeric(
    df["total_passengers"],
    errors="coerce"
)

df = df.dropna(
    subset=["timestamp", "bus_route", "total_passengers"]
).copy()

df = df.sort_values(
    ["bus_route", "timestamp"]
).reset_index(drop=True)

# Timestamps represent the beginning of each hourly bucket
# in NYC local time. Keep them timezone-naive.
df["hour"] = df["timestamp"].dt.hour
df["day_of_week"] = df["timestamp"].dt.dayofweek
df["day_of_month"] = df["timestamp"].dt.day
df["month"] = df["timestamp"].dt.month

df["is_weekend"] = (
    df["day_of_week"] >= 5
).astype(int)

# 2. Define forecast issue time.
# Forecasts are issued at the beginning of the target hour.
df["forecast_issue_time"] = df["timestamp"]

# 3. Calculate when each completed hourly observation
# is assumed to become available.
history = df[
    ["bus_route", "timestamp", "total_passengers"]
].copy()

history["observation_available_time"] = (
    history["timestamp"]
    + pd.Timedelta(hours=1)
    + pd.Timedelta(days=PUBLICATION_DELAY_DAYS)
)

history = history.rename(
    columns={
        "timestamp": "historical_observation_time",
        "total_passengers": "demand_latest_available"
    }
)

# 4. Find the most recent observation available
# at each forecast issue time, separately for each route.
left = df.sort_values(
    ["forecast_issue_time", "bus_route"]
).copy()

right = history.sort_values(
    ["observation_available_time", "bus_route"]
).copy()

df = pd.merge_asof(
    left,
    right,
    left_on="forecast_issue_time",
    right_on="observation_available_time",
    by="bus_route",
    direction="backward",
    allow_exact_matches=True
)

# 5. Remove targets without eligible historical demand.
before = len(df)

df = df.dropna(
    subset=[
        "historical_observation_time",
        "demand_latest_available"
    ]
).copy()

removed = before - len(df)

# 6. Record the age of the historical observation.
df["historical_observation_age_hours"] = (
    df["forecast_issue_time"]
    - df["historical_observation_time"]
).dt.total_seconds() / 3600

# 7. Integrity check: no observation may be used
# before the assumed publication delay has elapsed.
minimum_allowed_age = (
    PUBLICATION_DELAY_DAYS * 24 + 1
)

if (
    df["historical_observation_age_hours"]
    < minimum_allowed_age
).any():
    raise ValueError(
        "Availability validation failed: "
        "a historical observation is too recent."
    )

# 8. Save output
df = df.sort_values(
    ["timestamp", "bus_route"]
).reset_index(drop=True)

df.to_csv(
    OUTPUT_FILE,
    index=False
)

# 9. Display summary
print("\nAVAILABILITY-AWARE DATASET SUMMARY")
print("=" * 55)

print("Publication delay assumption (days):",
      PUBLICATION_DELAY_DAYS)

print("Original cleaned records:", before + removed)
print("Records removed without eligible history:", removed)
print("Final forecasting records:", len(df))

print("\nRoutes:")
print(sorted(df["bus_route"].unique()))

print("\nFeatures:")
print(df.columns.tolist())

print("\nHistorical observation age (hours):")
print(df["historical_observation_age_hours"].describe())

print("\nDate range:")
print("Start:", df["timestamp"].min())
print("End:", df["timestamp"].max())

print("\nOutput saved to:", OUTPUT_FILE)

print("\nAvailability validation: PASSED")
print("Dataset preparation completed.")
