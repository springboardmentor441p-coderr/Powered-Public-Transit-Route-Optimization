
import pandas as pd
from pathlib import Path

INPUT = Path("data/analysis/relative_demand_schedule_analysis.csv")
OUTPUT = Path("data/analysis/schedule_adjustment_scenario_10pct.csv")

INCREASE_RATE = 0.10
GAP_THRESHOLD = 40

df = pd.read_csv(INPUT)

# Identify hours selected for adjustment.
df["adjustment_applied"] = (
    df["relative_alignment_gap"] >= GAP_THRESHOLD
)

# Apply a hypothetical 10% increase to selected hours.
df["adjusted_scheduled_trip_starts"] = (
    df["average_scheduled_trip_starts"] *
    (1 + INCREASE_RATE * df["adjustment_applied"].astype(int))
)

# Recalculate the route-level schedule average.
group_columns = ["bus_route", "day_type"]

df["adjusted_route_average_schedule"] = (
    df.groupby(group_columns)["adjusted_scheduled_trip_starts"]
    .transform("mean")
)

# Recalculate schedule index and alignment gap.
df["adjusted_schedule_index"] = (
    df["adjusted_scheduled_trip_starts"] /
    df["adjusted_route_average_schedule"] * 100
)

df["adjusted_alignment_gap"] = (
    df["demand_index"] - df["adjusted_schedule_index"]
)

# Measure change relative to original gap.
df["alignment_gap_reduction"] = (
    df["relative_alignment_gap"] -
    df["adjusted_alignment_gap"]
)

# Round calculated values.
columns_to_round = [
    "adjusted_scheduled_trip_starts",
    "adjusted_route_average_schedule",
    "adjusted_schedule_index",
    "adjusted_alignment_gap",
    "alignment_gap_reduction"
]

df[columns_to_round] = df[columns_to_round].round(2)

df.to_csv(OUTPUT, index=False)

print("SCHEDULE ADJUSTMENT SCENARIO")
print("----------------------------")
print(f"Total records: {len(df)}")
print(f"Routes: {df['bus_route'].nunique()}")
print(f"Adjustment rate: {INCREASE_RATE * 100:.0f}%")
print(f"Gap threshold: {GAP_THRESHOLD}")
print(f"Adjusted hours: {df['adjustment_applied'].sum()}")

print("\nLargest positive gaps after adjustment:")

print(
    df.sort_values("adjusted_alignment_gap", ascending=False)
    [[
        "bus_route",
        "day_type",
        "service_hour",
        "relative_alignment_gap",
        "adjusted_alignment_gap",
        "alignment_gap_reduction"
    ]]
    .head(15)
    .to_string(index=False)
)

print(f"\nSaved: {OUTPUT}")

print(
    "\nLIMITATION: This is a hypothetical profile-level scenario. "
    "It does not establish actual bus capacity, passenger occupancy, "
    "operational feasibility, or real-world service improvement."
)
