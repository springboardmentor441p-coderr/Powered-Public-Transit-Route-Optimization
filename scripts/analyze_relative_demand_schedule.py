
import pandas as pd
from pathlib import Path

INPUT = Path("data/analysis/demand_schedule_comparison.csv")
OUTPUT = Path("data/analysis/relative_demand_schedule_analysis.csv")

df = pd.read_csv(INPUT)

group = df.groupby(["bus_route", "day_type"])

df["route_average_demand"] = group[
    "average_actual_passengers"
].transform("mean")

df["route_average_schedule"] = group[
    "average_scheduled_trip_starts"
].transform("mean")

df["demand_index"] = (
    df["average_actual_passengers"] /
    df["route_average_demand"] * 100
)

df["schedule_index"] = (
    df["average_scheduled_trip_starts"] /
    df["route_average_schedule"] * 100
)

df["relative_alignment_gap"] = (
    df["demand_index"] - df["schedule_index"]
)

df["demand_index"] = df["demand_index"].round(2)
df["schedule_index"] = df["schedule_index"].round(2)
df["relative_alignment_gap"] = df[
    "relative_alignment_gap"
].round(2)

df.to_csv(OUTPUT, index=False)

print("RELATIVE DEMAND-SCHEDULE ANALYSIS")
print("---------------------------------")
print(f"Records: {len(df)}")
print(f"Routes: {df['bus_route'].nunique()}")
print(f"Output: {OUTPUT}")

print("\nLargest positive alignment gaps:")
print(
    df.sort_values("relative_alignment_gap", ascending=False)
    [[
        "bus_route",
        "day_type",
        "service_hour",
        "demand_index",
        "schedule_index",
        "relative_alignment_gap"
    ]]
    .head(15)
    .to_string(index=False)
)

print(
    "\nLIMITATION: Demand and GTFS schedule profiles cover "
    "different date periods. These indices compare relative "
    "hourly patterns, not contemporaneous service adequacy."
)
