
from pathlib import Path
import pandas as pd

BASE_DIR = Path("data/gtfs/processed/target_routes")

FEEDS = ["gtfs_b", "gtfs_bx", "gtfs_m", "gtfs_q"]


def read_csv(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def validate_feed(feed_name):
    folder = BASE_DIR / feed_name

    routes = read_csv(folder / "routes.txt")
    trips = read_csv(folder / "trips.txt")
    stops = read_csv(folder / "stops.txt")
    stop_times = read_csv(folder / "stop_times.txt")
    shapes = read_csv(folder / "shapes.txt")
    calendar = read_csv(folder / "calendar.txt")
    calendar_dates = read_csv(folder / "calendar_dates.txt")

    route_ids = set(routes["route_id"])
    trip_ids = set(trips["trip_id"])
    stop_ids = set(stops["stop_id"])
    shape_ids = set(shapes["shape_id"])
    service_ids = (
        set(calendar["service_id"])
        | set(calendar_dates["service_id"])
    )

    checks = {
        "Trips with unknown routes": len(
            set(trips["route_id"]) - route_ids
        ),
        "Stop times with unknown trips": len(
            set(stop_times["trip_id"]) - trip_ids
        ),
        "Stop times with unknown stops": len(
            set(stop_times["stop_id"]) - stop_ids
        ),
        "Trips with missing shapes": len(
            (set(trips["shape_id"]) - {""}) - shape_ids
        ),
        "Trips with unknown services": len(
            set(trips["service_id"]) - service_ids
        ),
    }

    print(f"\n{feed_name}")
    print("-" * 40)
    print(f"Routes: {len(routes)}")
    print(f"Trips: {len(trips)}")
    print(f"Stops: {len(stops)}")
    print(f"Stop-time records: {len(stop_times)}")
    print(f"Shape points: {len(shapes)}")

    for description, errors in checks.items():
        status = "PASS" if errors == 0 else "CHECK"
        print(f"{status}: {description}: {errors}")

    return checks


def main():
    all_passed = True

    for feed in FEEDS:
        checks = validate_feed(feed)

        if any(errors != 0 for errors in checks.values()):
            all_passed = False

    print("\n" + "=" * 40)

    if all_passed:
        print("All GTFS reference checks passed.")
    else:
        print("Some GTFS reference checks need investigation.")


if __name__ == "__main__":
    main()
