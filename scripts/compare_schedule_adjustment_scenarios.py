
import pandas as pd
from pathlib import Path

INPUT = Path("data/analysis/relative_demand_schedule_analysis.csv")
OUTPUT = Path("data/analysis/schedule_scenario_comparison.csv")

GAP_THRESHOLD = 40
RATES = [0.05, 0.10, 0.15]

df = pd.read_csv(INPUT)

results = []

for rate in RATES:
    scenario = df.copy()

    scenario["selected"] = (
        scenario["relative_alignment_gap"] >= GAP_THRESHOLD
    )

    scenario["adjusted_schedule"] = (
        scenario["average_scheduled_trip_starts"] *
        (1 + rate * scenario["selected"].astype(int))
    )

    scenario["adjusted_schedule_average"] = (
        scenario.groupby(["bus_route", "day_type"])[
            "adjusted_schedule"
        ].transform("mean")
    )

    scenario["adjusted_schedule_index"] = (
        scenario["adjusted_schedule"] /
        scenario["adjusted_schedule_average"] * 100
    )

    scenario["adjusted_gap"] = (
        scenario["demand_index"] -
        scenario["adjusted_schedule_index"]
    )

    results.append({
        "adjustment_rate_percent": rate * 100,
        "adjusted_hours": int(scenario["selected"].sum()),
        "mean_absolute_gap": scenario["adjusted_gap"].abs().mean(),
        "mean_positive_gap": scenario["adjusted_gap"].clip(lower=0).mean(),
        "positive_gap_hours": int((scenario["adjusted_gap"] > 0).sum()),
        "high_gap_hours": int((scenario["adjusted_gap"] >= GAP_THRESHOLD).sum())
    })

result = pd.DataFrame(results).round(2)

baseline = {
    "adjustment_rate_percent": 0,
    "adjusted_hours": 0,
    "mean_absolute_gap": df["relative_alignment_gap"].abs().mean(),
    "mean_positive_gap": df["relative_alignment_gap"].clip(lower=0).mean(),
    "positive_gap_hours": int((df["relative_alignment_gap"] > 0).sum()),
    "high_gap_hours": int((df["relative_alignment_gap"] >= GAP_THRESHOLD).sum())
}

result = pd.concat(
    [pd.DataFrame([baseline]), result],
    ignore_index=True
).round(2)

result.to_csv(OUTPUT, index=False)

print("SCHEDULE SCENARIO COMPARISON")
print("----------------------------")
print(result.to_string(index=False))
print(f"\nSaved: {OUTPUT}")

print(
    "\nLIMITATION: These are hypothetical normalized-profile "
    "scenarios, not validated operational service improvements."
)
