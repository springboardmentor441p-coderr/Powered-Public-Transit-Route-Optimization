
from pathlib import Path
import pandas as pd

BASE_DIR = Path("data/gtfs")
EXTRACTED_DIR = BASE_DIR / "extracted"
OUTPUT_DIR = BASE_DIR / "processed" / "target_routes"

TARGET_ROUTES = {
    "gtfs_b": ["B6"],
    "gtfs_bx": ["BX12+"],
    "gtfs_m": ["M101", "M15", "M15+"],
    "gtfs_q": ["Q27", "Q44+", "Q58"],
}

CHUNK_SIZE = 250_000


def read_csv(path):
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def extract_feed(feed_name, target_route_ids):
    print(f"\nProcessing {feed_name}")

    source = EXTRACTED_DIR / feed_name
    destination = OUTPUT_DIR / feed_name
    destination.mkdir(parents=True, exist_ok=True)

    # 1. Route definitions
    routes = read_csv(source / "routes.txt")
    routes = routes[routes["route_id"].isin(target_route_ids)]

    if set(routes["route_id"]) != set(target_route_ids):
        missing = set(target_route_ids) - set(routes["route_id"])
        raise ValueError(f"Missing route definitions: {missing}")

    routes.to_csv(destination / "routes.txt", index=False)

    # 2. Scheduled trips
    trips = read_csv(source / "trips.txt")
    trips = trips[trips["route_id"].isin(target_route_ids)].copy()

    if trips.empty:
        raise ValueError(f"No trips found for {feed_name}")

    trips.to_csv(destination / "trips.txt", index=False)

    trip_ids = set(trips["trip_id"])
    service_ids = set(trips["service_id"])
    shape_ids = set(trips["shape_id"]) - {""}

    # 3. Filter large stop_times file in chunks
    stop_times_path = source / "stop_times.txt"
    output_stop_times = destination / "stop_times.txt"

    stop_ids = set()
    first_chunk = True
    matched_rows = 0

    for chunk in pd.read_csv(
        stop_times_path,
        dtype=str,
        keep_default_na=False,
        chunksize=CHUNK_SIZE,
    ):
        selected = chunk[chunk["trip_id"].isin(trip_ids)]

        if not selected.empty:
            selected.to_csv(
                output_stop_times,
                mode="w" if first_chunk else "a",
                header=first_chunk,
                index=False,
            )

            first_chunk = False
            matched_rows += len(selected)
            stop_ids.update(selected["stop_id"])

    if first_chunk:
        raise ValueError(f"No stop times found for {feed_name}")

    # 4. Relevant stops
    stops = read_csv(source / "stops.txt")
    stops = stops[stops["stop_id"].isin(stop_ids)]
    stops.to_csv(destination / "stops.txt", index=False)

    # 5. Relevant route shapes
    shapes = read_csv(source / "shapes.txt")
    shapes = shapes[shapes["shape_id"].isin(shape_ids)]
    shapes.to_csv(destination / "shapes.txt", index=False)

    # 6. Relevant service calendars
    calendar = read_csv(source / "calendar.txt")
    calendar = calendar[calendar["service_id"].isin(service_ids)]
    calendar.to_csv(destination / "calendar.txt", index=False)

    calendar_dates = read_csv(source / "calendar_dates.txt")
    calendar_dates = calendar_dates[
        calendar_dates["service_id"].isin(service_ids)
    ]
    calendar_dates.to_csv(
        destination / "calendar_dates.txt",
        index=False,
    )

    # 7. Feed metadata
    for filename in ["agency.txt", "feed_info.txt"]:
        read_csv(source / filename).to_csv(
            destination / filename,
            index=False,
        )

    print(f"Routes: {len(routes)}")
    print(f"Trips: {len(trips)}")
    print(f"Stop-time records: {matched_rows}")
    print(f"Unique stops: {len(stop_ids)}")
    print(f"Shape IDs: {len(shape_ids)}")
    print(f"Shape points: {len(shapes)}")
    print(f"Calendar records: {len(calendar)}")
    print(f"Calendar exceptions: {len(calendar_dates)}")


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    for feed_name, route_ids in TARGET_ROUTES.items():
        extract_feed(feed_name, route_ids)

    print("\nGTFS target-route extraction completed.")


if __name__ == "__main__":
    main()
