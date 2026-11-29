
from pathlib import Path
from datetime import datetime, timedelta
import pandas as pd

BASE_DIR = Path("data/gtfs/processed/target_routes")
OUTPUT_DIR = Path("data/gtfs/processed")

FEEDS = ["gtfs_b", "gtfs_bx", "gtfs_m", "gtfs_q"]

WEEKDAYS = [
    "monday", "tuesday", "wednesday", "thursday",
    "friday", "saturday", "sunday"
]


def read_csv(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def get_active_services(current_date, calendar, exceptions):
    weekday = WEEKDAYS[current_date.weekday()]
    date_string = current_date.strftime("%Y%m%d")

    active = set()

    for _, row in calendar.iterrows():
        start = datetime.strptime(
            row["start_date"], "%Y%m%d"
        ).date()
        end = datetime.strptime(
            row["end_date"], "%Y%m%d"
        ).date()

        if start <= current_date <= end and row[weekday] == "1":
            active.add(row["service_id"])

    for _, row in exceptions.iterrows():
        if row["date"] == date_string:
            if row["exception_type"] == "1":
                active.add(row["service_id"])
            elif row["exception_type"] == "2":
                active.discard(row["service_id"])

    return active


def get_day_type(current_date, calendar, exceptions):
    if current_date.weekday() >= 5:
        return "Weekend"

    date_string = current_date.strftime("%Y%m%d")
    day_column = WEEKDAYS[current_date.weekday()]

    sunday_services = set(
        calendar.loc[
            (calendar["sunday"] == "1") &
            (calendar["start_date"] <= date_string) &
            (calendar["end_date"] >= date_string),
            "service_id"
        ]
    )

    weekday_services = set(
        calendar.loc[
            (calendar[day_column] == "1") &
            (calendar["start_date"] <= date_string) &
            (calendar["end_date"] >= date_string),
            "service_id"
        ]
    )

    day_exceptions = exceptions[
        exceptions["date"] == date_string
    ]

    removed = set(
        day_exceptions.loc[
            day_exceptions["exception_type"] == "2",
            "service_id"
        ]
    )

    added = set(
        day_exceptions.loc[
            day_exceptions["exception_type"] == "1",
            "service_id"
        ]
    )

    holiday_replacement = (
        bool(weekday_services.intersection(removed))
        and bool(sunday_services.intersection(added))
    )

    return "Holiday" if holiday_replacement else "Weekday"


def process_feed(feed_name):
    folder = BASE_DIR / feed_name

    print(f"\nProcessing {feed_name}")

    feed_info = read_csv(folder / "feed_info.txt")
    routes = read_csv(folder / "routes.txt")
    trips = read_csv(folder / "trips.txt")
    calendar = read_csv(folder / "calendar.txt")
    exceptions = read_csv(folder / "calendar_dates.txt")
    stop_times = read_csv(folder / "stop_times.txt")

    start = datetime.strptime(
        feed_info.iloc[0]["feed_start_date"], "%Y%m%d"
    ).date()

    end = datetime.strptime(
        feed_info.iloc[0]["feed_end_date"], "%Y%m%d"
    ).date()

    stop_times["stop_sequence"] = pd.to_numeric(
        stop_times["stop_sequence"]
    )

    first_stops = (
        stop_times.sort_values(["trip_id", "stop_sequence"])
        .drop_duplicates("trip_id", keep="first")
        [["trip_id", "departure_time"]]
    )

    first_stops = first_stops[
        first_stops["departure_time"] != ""
    ].copy()

    first_stops["service_hour"] = (
        first_stops["departure_time"]
        .str.split(":").str[0].astype(int)
    )

    trip_departures = trips.merge(
        first_stops,
        on="trip_id",
        how="inner"
    )

    if len(trip_departures) != len(trips):
        print(
            "WARNING: Some trips do not have a usable first-stop "
            "departure time."
        )

    route_ids = sorted(routes["route_id"].unique())
    daily_records = []

    current = start

    while current <= end:
        active_services = get_active_services(
            current, calendar, exceptions
        )

        active_trips = trip_departures[
            trip_departures["service_id"].isin(active_services)
        ]

        day_type = get_day_type(
            current, calendar, exceptions
        )

        counts = active_trips.groupby(
            "route_id"
        ).size().to_dict()

        for route_id in route_ids:
            daily_records.append({
                "date": current.isoformat(),
                "route_id": route_id,
                "day_type": day_type,
                "scheduled_trips": counts.get(route_id, 0)
            })

        current += timedelta(days=1)

    daily = pd.DataFrame(daily_records)

    print(f"Routes profiled: {len(route_ids)}")
    print(f"Daily records: {len(daily)}")

    return daily, trip_departures


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    all_daily = []
    all_hourly = []

    for feed_name in FEEDS:
        daily, trip_departures = process_feed(feed_name)
        all_daily.append(daily)

        folder = BASE_DIR / feed_name

        feed_info = read_csv(folder / "feed_info.txt")
        calendar = read_csv(folder / "calendar.txt")
        exceptions = read_csv(folder / "calendar_dates.txt")
        routes = read_csv(folder / "routes.txt")

        start = datetime.strptime(
            feed_info.iloc[0]["feed_start_date"], "%Y%m%d"
        ).date()

        end = datetime.strptime(
            feed_info.iloc[0]["feed_end_date"], "%Y%m%d"
        ).date()

        route_ids = sorted(routes["route_id"].unique())

        max_hour = int(
            trip_departures["service_hour"].max()
        )

        records = []
        current = start

        while current <= end:
            active_services = get_active_services(
                current, calendar, exceptions
            )

            day_type = get_day_type(
                current, calendar, exceptions
            )

            active_trips = trip_departures[
                trip_departures["service_id"].isin(active_services)
            ]

            counts = active_trips.groupby(
                ["route_id", "service_hour"]
            ).size().to_dict()

            for route_id in route_ids:
                for hour in range(max_hour + 1):
                    records.append({
                        "date": current.isoformat(),
                        "route_id": route_id,
                        "day_type": day_type,
                        "service_hour": hour,
                        "scheduled_trip_departures": counts.get(
                            (route_id, hour), 0
                        )
                    })

            current += timedelta(days=1)

        hourly = pd.DataFrame(records)

        profile = hourly.groupby(
            ["route_id", "day_type", "service_hour"]
        )["scheduled_trip_departures"].agg(
            ["mean", "median", "min", "max"]
        ).reset_index()

        profile.insert(0, "feed", feed_name)
        all_hourly.append(profile)

        print(
            f"{feed_name}: Holiday dates = "
            f"{daily.loc[daily['day_type'] == 'Holiday', 'date'].nunique()}"
        )

    daily_output = pd.concat(
        all_daily, ignore_index=True
    )

    hourly_output = pd.concat(
        all_hourly, ignore_index=True
    )

    daily_path = OUTPUT_DIR / "route_daily_trip_counts.csv"
    hourly_path = OUTPUT_DIR / "route_schedule_hourly_by_day_type.csv"

    daily_output.to_csv(daily_path, index=False)
    hourly_output.to_csv(hourly_path, index=False)

    print("\nSaved:")
    print(daily_path)
    print(hourly_path)

    print("\nDay-type distribution:")
    print(
        daily_output.groupby(
            ["date", "day_type"]
        ).size().reset_index(
            name="route_records"
        )["day_type"].value_counts()
    )

    print("\nGTFS route schedule profiling completed.")


if __name__ == "__main__":
    main()
