from pathlib import Path
import pandas as pd

INPUT = Path("data/analysis/daily_route_profiles.csv")
OUTPUT = Path("data/analysis/route_demand_day_type_summary.csv")

df = pd.read_csv(INPUT, parse_dates=["date"])

df["day_type"] = df["weekday"].map(
    lambda day: "Weekday" if day not in ["Saturday", "Sunday"] else day
)

summary = (
    df.groupby(["bus_route", "day_type"])
    .agg(
        observation_days=("date", "nunique"),
        average_daily_boardings=("daily_boardings", "mean"),
        median_daily_boardings=("daily_boardings", "median"),
        daily_boardings_std=("daily_boardings", "std"),
        average_peak_hourly_boardings=("peak_hourly_boardings", "mean"),
        average_zero_hours=("zero_hours", "mean"),
    )
    .reset_index()
)

summary.to_csv(OUTPUT, index=False)

print("Route demand summary created.")
print(f"Output: {OUTPUT}")
print(f"Rows: {len(summary)}")
print(summary.round(2).to_string(index=False))
