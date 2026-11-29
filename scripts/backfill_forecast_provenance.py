import csv
import getpass
from datetime import datetime
from pathlib import Path

import psycopg

BASE_DIR = Path(__file__).resolve().parent.parent
CSV_FILE = BASE_DIR / "data" / "demand_forecasting_predictions_availability_v1.csv"

DB_HOST = "127.0.0.1"
DB_NAME = "routeranker"
DB_USER = "postgres"


def parse_timestamp(value):
    return datetime.fromisoformat(value.strip())


def main():
    print("Loading forecast provenance from CSV...")

    records = {}
    with CSV_FILE.open("r", newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)

        required = {
            "timestamp",
            "forecast_issue_time",
            "bus_route",
            "historical_observation_time",
            "observation_available_time",
        }

        if not required.issubset(reader.fieldnames or []):
            raise ValueError("CSV is missing required columns.")

        for row in reader:
            route = row["bus_route"].strip()
            target_time = parse_timestamp(row["timestamp"])
            key = (route, target_time)

            if key in records:
                raise ValueError(f"Duplicate CSV forecast key: {key}")

            historical_time = parse_timestamp(
                row["historical_observation_time"]
            )
            available_time = parse_timestamp(
                row["observation_available_time"]
            )
            issued_time = parse_timestamp(row["forecast_issue_time"])

            if historical_time > available_time:
                raise ValueError(f"Invalid observation chronology: {key}")

            if available_time > issued_time:
                raise ValueError(f"Observation unavailable at issue time: {key}")

            records[key] = (historical_time, available_time)

    if len(records) != 17168:
        raise ValueError(
            f"Expected 17168 CSV records, found {len(records)}."
        )

    print(f"Validated CSV records: {len(records)}")

    password = getpass.getpass("PostgreSQL password: ")

    with psycopg.connect(
        host=DB_HOST,
        dbname=DB_NAME,
        user=DB_USER,
        password=password,
    ) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT route_id, target_time,
                       historical_observation_time,
                       observation_available_time
                FROM demand_forecasts
                ORDER BY route_id, target_time
            """)
            database_rows = cur.fetchall()

            if len(database_rows) != 17168:
                raise ValueError(
                    f"Expected 17168 database forecasts, found {len(database_rows)}."
                )

            database_keys = {
                (route, target_time)
                for route, target_time, _, _ in database_rows
            }

            if database_keys != set(records):
                raise ValueError(
                    "CSV and database forecast keys do not match exactly."
                )

            already_populated = [
                (route, target_time)
                for route, target_time, historical, available in database_rows
                if historical is not None or available is not None
            ]

            if already_populated:
                raise ValueError(
                    "Some provenance columns are already populated. "
                    "Stopping to avoid overwriting data."
                )

            updates = [
                (historical, available, route, target_time)
                for (route, target_time), (historical, available)
                in records.items()
            ]

            print("CSV/database key match: PASSED")
            print("Existing provenance check: PASSED")
            print("Updating forecast provenance...")

            cur.executemany("""
                UPDATE demand_forecasts
                SET historical_observation_time = %s,
                    observation_available_time = %s
                WHERE route_id = %s
                  AND target_time = %s
                  AND historical_observation_time IS NULL
                  AND observation_available_time IS NULL
            """, updates)

            if cur.rowcount != 17168:
                raise ValueError(
                    f"Expected 17168 updates, got {cur.rowcount}."
                )

            cur.execute("""
                SELECT
                    COUNT(*) AS total,
                    COUNT(historical_observation_time) AS historical_filled,
                    COUNT(observation_available_time) AS available_filled,
                    COUNT(*) FILTER (
                        WHERE historical_observation_time >
                              observation_available_time
                    ) AS invalid_observation_order,
                    COUNT(*) FILTER (
                        WHERE observation_available_time > forecast_issued_at
                    ) AS unavailable_at_issue
                FROM demand_forecasts
            """)

            total, historical_filled, available_filled, invalid_order, unavailable = cur.fetchone()

            if (
                total != 17168
                or historical_filled != 17168
                or available_filled != 17168
                or invalid_order != 0
                or unavailable != 0
            ):
                raise ValueError("Post-update provenance validation failed.")

    print("\nFORECAST PROVENANCE BACKFILL SUCCESSFUL")
    print(f"Forecasts checked: {total}")
    print(f"Historical timestamps populated: {historical_filled}")
    print(f"Availability timestamps populated: {available_filled}")
    print(f"Invalid timestamp order: {invalid_order}")
    print(f"Unavailable observations at issue time: {unavailable}")


if __name__ == "__main__":
    main()
