
import pandas as pd

HISTORY_FILE = "data/hourly_ridership_training_cleaned.csv"
FEATURE_FILE = "data/demand_forecasting_features.csv"

history = pd.read_csv(HISTORY_FILE)
features = pd.read_csv(FEATURE_FILE)

history["timestamp"] = pd.to_datetime(history["timestamp"])
features["timestamp"] = pd.to_datetime(features["timestamp"])

historical_values = history.set_index(
    ["bus_route", "timestamp"]
)["total_passengers"]

checks = [
    (1, "demand_previous_hour"),
    (24, "demand_previous_day"),
    (168, "demand_previous_week")
]

print("FEATURE INTEGRITY VALIDATION")
print("=" * 55)

all_ok = True

for lag, column in checks:
    keys = pd.MultiIndex.from_arrays(
        [
            features["bus_route"],
            features["timestamp"] - pd.Timedelta(hours=lag)
        ],
        names=["bus_route", "timestamp"]
    )

    expected = historical_values.reindex(keys).to_numpy()
    actual = features[column].to_numpy()

    mismatches = (actual != expected).sum()
    unavailable = pd.isna(expected).sum()

    passed = mismatches == 0 and unavailable == 0

    print(
        f"{column}: {'PASS' if passed else 'FAIL'}"
        f" | Mismatches: {mismatches}"
        f" | Unavailable: {unavailable}"
    )

    all_ok = all_ok and passed

print("\nFINAL RESULT")
print("=" * 55)

if all_ok:
    print("ALL LAG FEATURES VERIFIED")
else:
    print("FEATURE ISSUES FOUND")
