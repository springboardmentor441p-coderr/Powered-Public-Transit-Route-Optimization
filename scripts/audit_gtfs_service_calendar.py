
from pathlib import Path
from datetime import datetime, timedelta
import pandas as pd

BASE_DIR = Path("data/gtfs/processed/target_routes")

FEEDS = ["gtfs_b", "gtfs_bx", "gtfs_m", "gtfs_q"]

WEEKDAYS = [
    "monday", "tuesday", "wednesday", "thursday",
    "friday", "saturday", "sunday"
]


def read_csv(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def audit_feed(feed_name):
    folder = BASE_DIR / feed_name

    print(f"\n{feed_name}")
    print("-" * 45)

    feed_info = read_csv(folder / "feed_info.txt")
    calendar = read_csv(folder / "calendar.txt")
    exceptions = read_csv(folder / "calendar_dates.txt")
    trips = read_csv(folder / "trips.txt")

    start = datetime.strptime(
        feed_info.iloc[0]["feed_start_date"], "%Y%m%d"
    ).date()

    end = datetime.strptime(
        feed_info.iloc[0]["feed_end_date"], "%Y%m%d"
    ).date()

    # Base weekly service definitions.
    weekly_services = {}

    for _, row in calendar.iterrows():
        weekly_services[row["service_id"]] = {
            "start": datetime.strptime(
                row["start_date"], "%Y%m%d"
            ).date(),
            "end": datetime.strptime(
                row["end_date"], "%Y%m%d"
            ).date(),
            "weekdays": {
                day for day in WEEKDAYS if row[day] == "1"
            },
        }

    # Date-specific additions and removals.
    date_exceptions = {}

    for _, row in exceptions.iterrows():
        service_date = datetime.strptime(
            row["date"], "%Y%m%d"
        ).date()

        date_exceptions.setdefault(service_date, []).append(
            (row["service_id"], row["exception_type"])
        )

    trips_by_service = trips.groupby("service_id").size().to_dict()

    daily_trip_counts = []
    active_service_ids = set()
    zero_trip_dates = []

    current = start

    while current <= end:
        weekday = WEEKDAYS[current.weekday()]

        active = {
            service_id
            for service_id, details in weekly_services.items()
            if details["start"] <= current <= details["end"]
            and weekday in details["weekdays"]
        }

        # Apply GTFS date exceptions after the weekly calendar.
        for service_id, exception_type in date_exceptions.get(
            current, []
        ):
            if exception_type == "1":
                active.add(service_id)
            elif exception_type == "2":
                active.discard(service_id)

        active_service_ids.update(active)

        trip_count = sum(
            trips_by_service.get(service_id, 0)
            for service_id in active
        )

        daily_trip_counts.append(trip_count)

        if trip_count == 0:
            zero_trip_dates.append(current.isoformat())

        current += timedelta(days=1)

    print(f"Feed validity: {start} to {end}")
    print(f"Calendar services: {len(weekly_services)}")
    print(f"Exception service dates: {len(date_exceptions)}")
    print(f"Services active at least once: {len(active_service_ids)}")
    print(f"Trips in GTFS: {len(trips)}")
    print(f"Dates checked: {len(daily_trip_counts)}")
    print(f"Minimum daily trips: {min(daily_trip_counts)}")
    print(f"Maximum daily trips: {max(daily_trip_counts)}")
    print(f"Dates with zero active trips: {len(zero_trip_dates)}")

    if zero_trip_dates:
        print("Zero-trip dates:", ", ".join(zero_trip_dates[:10]))


def main():
    for feed in FEEDS:
        audit_feed(feed)

    print("\nService calendar audit completed.")


if __name__ == "__main__":
    main()
