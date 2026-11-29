
import pandas as pd
from pathlib import Path

PREDICTIONS_FILE = Path("data/demand_forecasting_predictions_v2.csv")
SCHEDULE_FILE = Path(
    "data/gtfs/processed/route_schedule_hourly_by_day_type.csv"
)

OUTPUT_DIR = Path("data/analysis")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# 1. Load data
demand = pd.read_csv(PREDICTIONS_FILE)
schedule = pd.read_csv(SCHEDULE_FILE)

# 2. Prepare demand timestamps and features
demand["timestamp"] = pd.to_datetime(demand["timestamp"])
demand["service_hour"] = demand["timestamp"].dt.hour
demand["date"] = demand["timestamp"].dt.date
demand["weekday"] = demand["timestamp"].dt.dayofweek

# Weekday = Monday-Friday; Weekend = Saturday-Sunday
demand["day_type"] = demand["weekday"].apply(
    lambda day: "Weekend" if day >= 5 else "Weekday"
)

# 3. Average actual passenger demand by route, hour and day type
demand_profile = (
    demand.groupby(
        ["bus_route", "service_hour", "day_type"],
        as_index=False
    )
    .agg(
        average_actual_passengers=("actual_passengers", "mean"),
        median_actual_passengers=("actual_passengers", "median"),
        average_predicted_passengers=("predicted_passengers", "mean"),
        observation_count=("actual_passengers", "count"),
        unique_dates=("date", "nunique")
    )
)

# 4. Keep ordinary clock hours and overnight service hours separate
schedule["service_hour"] = schedule["service_hour"].astype(int)

regular_schedule = schedule[
    schedule["service_hour"].between(0, 23)
].copy()

overnight_schedule = schedule[
    schedule["service_hour"] > 23
].copy()

# 5. Combine demand and schedule profiles
comparison = demand_profile.merge(
    regular_schedule[
        [
            "route_id",
            "service_hour",
            "day_type",
            "mean",
            "median",
            "min",
            "max"
        ]
    ],
    left_on=["bus_route", "service_hour", "day_type"],
    right_on=["route_id", "service_hour", "day_type"],
    how="inner",
    validate="one_to_one"
)

comparison = comparison.rename(
    columns={
        "mean": "average_scheduled_trip_starts",
        "median": "median_scheduled_trip_starts",
        "min": "minimum_scheduled_trip_starts",
        "max": "maximum_scheduled_trip_starts"
    }
)

comparison = comparison.drop(columns=["route_id"])

# 6. Save outputs
comparison_file = OUTPUT_DIR / "demand_schedule_comparison.csv"
overnight_file = OUTPUT_DIR / "overnight_schedule_profile.csv"

comparison.to_csv(comparison_file, index=False)
overnight_schedule.to_csv(overnight_file, index=False)

# 7. Print validation summary
print("DEMAND-SCHEDULE COMPARISON")
print("--------------------------")
print(f"Demand records: {len(demand):,}")
print(f"Demand profile rows: {len(demand_profile):,}")
print(f"Matched comparison rows: {len(comparison):,}")
print(f"Routes matched: {comparison['bus_route'].nunique()}")
print(f"Day types: {sorted(comparison['day_type'].unique())}")
print(
    "Hours covered:",
    comparison["service_hour"].min(),
    "to",
    comparison["service_hour"].max()
)

print("\nRows by day type:")
print(comparison.groupby("day_type").size())

print("\nRows by route:")
print(comparison.groupby("bus_route").size())

print("\nOvernight schedule records:", len(overnight_schedule))

print("\nSaved:")
print(comparison_file)
print(overnight_file)

# 8. Explicit temporal limitation
print(
    "\nLIMITATION: Demand observations are from June-September 2026, "
    "while GTFS schedules are from October 2026-January 2027. "
    "This is a profile comparison, not a same-date operational analysis."
)
