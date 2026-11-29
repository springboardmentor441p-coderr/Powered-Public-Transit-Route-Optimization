
import pandas as pd
from pathlib import Path

INPUT = Path("data/analysis/schedule_adjustment_scenario_10pct.csv")
OUTPUT = Path("data/analysis/schedule_adjustment_evaluation.csv")

df = pd.read_csv(INPUT)

# Evaluate each route and day type separately.
summary = []

for (route, day_type), group in df.groupby(
    ["bus_route", "day_type"]
):
    original = group["relative_alignment_gap"]
    adjusted = group["adjusted_alignment_gap"]

    summary.append({
        "bus_route": route,
        "day_type": day_type,
        "original_mean_absolute_gap": original.abs().mean(),
        "adjusted_mean_absolute_gap": adjusted.abs().mean(),
        "original_mean_positive_gap": original.clip(lower=0).mean(),
        "adjusted_mean_positive_gap": adjusted.clip(lower=0).mean(),
        "original_high_gap_hours": (original >= 40).sum(),
        "adjusted_high_gap_hours": (adjusted >= 40).sum()
    })

result = pd.DataFrame(summary)

numeric_columns = result.select_dtypes(
    include="number"
).columns

result[numeric_columns] = result[numeric_columns].round(2)

result.to_csv(OUTPUT, index=False)

print("SCHEDULE ADJUSTMENT EVALUATION")
print("--------------------------------")
print(f"Route/day-type groups: {len(result)}")

print("\nOverall comparison:")

print(
    f"Mean absolute gap before: "
    f"{df['relative_alignment_gap'].abs().mean():.2f}"
)

print(
    f"Mean absolute gap after: "
    f"{df['adjusted_alignment_gap'].abs().mean():.2f}"
)

print(
    f"Positive gap hours before: "
    f"{(df['relative_alignment_gap'] > 0).sum()}"
)

print(
    f"Positive gap hours after: "
    f"{(df['adjusted_alignment_gap'] > 0).sum()}"
)

print(
    f"High-gap hours before (>=40): "
    f"{(df['relative_alignment_gap'] >= 40).sum()}"
)

print(
    f"High-gap hours after (>=40): "
    f"{(df['adjusted_alignment_gap'] >= 40).sum()}"
)

print("\nRoute-level evaluation:")
print(result.to_string(index=False))

print(f"\nSaved: {OUTPUT}")

print(
    "\nLIMITATION: This evaluates normalized profile alignment, "
    "not actual passenger occupancy or operational performance."
)

