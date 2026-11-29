from pathlib import Path
import pandas as pd

INPUT_FILE = Path("data/hourly_ridership_training_cleaned.csv")
OUTPUT_DIR = Path("data/analysis")
OUTPUT_FILE = OUTPUT_DIR / "daily_route_profiles.csv"

def main():
    df = pd.read_csv(INPUT_FILE, parse_dates=["timestamp"])

    required = {"timestamp", "bus_route", "total_passengers"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns: {sorted(missing)}")

    if df[list(required)].isnull().any().any():
        raise ValueError("Missing values found in required columns.")

    if (df["total_passengers"] < 0).any():
        raise ValueError("Negative passenger counts found.")

    if df.duplicated(["bus_route", "timestamp"]).any():
        raise ValueError("Duplicate route-hour records found.")

    df["date"] = df["timestamp"].dt.normalize()
    df["weekday"] = df["timestamp"].dt.day_name()
    df["hour"] = df["timestamp"].dt.hour

    daily = (
        df.groupby(["bus_route", "date", "weekday"], as_index=False)
        .agg(
            daily_boardings=("total_passengers", "sum"),
            average_hourly_boardings=("total_passengers", "mean"),
            peak_hourly_boardings=("total_passengers", "max"),
            zero_hours=("total_passengers", lambda x: (x == 0).sum()),
            hourly_records=("total_passengers", "size"),
        )
    )

    peak = (
        df.sort_values(
            ["bus_route", "date", "total_passengers", "hour"],
            ascending=[True, True, False, True],
        )
        .drop_duplicates(["bus_route", "date"])
        [["bus_route", "date", "hour"]]
        .rename(columns={"hour": "peak_hour"})
    )

    daily = daily.merge(
        peak,
        on=["bus_route", "date"],
        how="left",
        validate="one_to_one",
    )

    incomplete = daily[daily["hourly_records"] != 24]
    if not incomplete.empty:
        raise ValueError(
            f"Found {len(incomplete)} route-days without exactly 24 records."
        )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    daily = daily.sort_values(["bus_route", "date"])
    daily.to_csv(OUTPUT_FILE, index=False)

    print("Daily route profiles created successfully.")
    print(f"Output: {OUTPUT_FILE}")
    print(f"Rows: {len(daily)}")
    print(f"Routes: {daily['bus_route'].nunique()}")
    print(f"Dates per route: {daily.groupby('bus_route')['date'].nunique().to_dict()}")
    print("\nSample:")
    print(daily.head(12).to_string(index=False))

if __name__ == "__main__":
    main()
