import csv
import getpass
import math
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import psycopg


# --------------------------------------------------
# Configuration
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent
CSV_FILE = BASE_DIR / "data" / "demand_forecasting_predictions_availability_v1.csv"

DATABASE = "routeranker"
DB_USER = "postgres"
DB_HOST = "127.0.0.1"

DATASET_VERSION_ID = 2
MODEL_ID = 1
MODEL_VERSION = "1.0.0"
MODEL_NAME = "Extra Trees"

EXPECTED_ROWS = 17168
EXPECTED_ROUTES = {
    "B6", "BX12+", "M101", "M15",
    "M15+", "Q27", "Q44+", "Q58"
}
EXPECTED_ROWS_PER_ROUTE = 2146
PUBLICATION_DELAY_DAYS = 7


# --------------------------------------------------
# CSV validation
# --------------------------------------------------

def parse_datetime(value, column, row_number):
    try:
        return datetime.fromisoformat(value.strip())
    except (ValueError, AttributeError):
        raise ValueError(
            f"Invalid datetime in {column}, CSV row {row_number}: {value!r}"
        )


def parse_nonnegative_number(value, column, row_number):
    try:
        number = float(value)
    except (ValueError, TypeError):
        raise ValueError(
            f"Invalid number in {column}, CSV row {row_number}: {value!r}"
        )

    if not math.isfinite(number) or number < 0:
        raise ValueError(
            f"Invalid negative or non-finite {column}, "
            f"CSV row {row_number}: {value!r}"
        )

    return number


def load_and_validate_csv():
    required_columns = {
        "timestamp",
        "forecast_issue_time",
        "bus_route",
        "actual_passengers",
        "historical_observation_time",
        "observation_available_time",
        "historical_observation_age_hours",
        "target_period_end",
        "selected_model",
        "predicted_passengers",
        "publication_delay_assumption_days",
    }

    records = []
    route_counts = Counter()
    keys = set()

    with CSV_FILE.open("r", newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)

        if not required_columns.issubset(reader.fieldnames or []):
            missing = required_columns - set(reader.fieldnames or [])
            raise ValueError(f"CSV is missing columns: {sorted(missing)}")

        for row_number, row in enumerate(reader, start=2):
            for column in required_columns:
                if row.get(column) is None or not row[column].strip():
                    raise ValueError(
                        f"Missing value in {column}, CSV row {row_number}"
                    )

            target_time = parse_datetime(
                row["timestamp"], "timestamp", row_number
            )
            issue_time = parse_datetime(
                row["forecast_issue_time"], "forecast_issue_time", row_number
            )
            observation_time = parse_datetime(
                row["historical_observation_time"],
                "historical_observation_time",
                row_number,
            )
            available_time = parse_datetime(
                row["observation_available_time"],
                "observation_available_time",
                row_number,
            )
            target_end = parse_datetime(
                row["target_period_end"], "target_period_end", row_number
            )

            route = row["bus_route"].strip()
            selected_model = row["selected_model"].strip()

            if route not in EXPECTED_ROUTES:
                raise ValueError(
                    f"Unexpected route {route!r} in CSV row {row_number}"
                )

            if selected_model != MODEL_NAME:
                raise ValueError(
                    f"Unexpected model {selected_model!r} "
                    f"in CSV row {row_number}"
                )

            if issue_time != target_time:
                raise ValueError(
                    f"Issue time does not match target time "
                    f"in CSV row {row_number}"
                )

            if target_end != target_time + timedelta(hours=1):
                raise ValueError(
                    f"Incorrect target period end in CSV row {row_number}"
                )

            if available_time > issue_time:
                raise ValueError(
                    f"Historical observation was not available by issue time "
                    f"in CSV row {row_number}"
                )

            if observation_time > available_time:
                raise ValueError(
                    f"Observation time is later than its availability time "
                    f"in CSV row {row_number}"
                )

            actual = parse_nonnegative_number(
                row["actual_passengers"], "actual_passengers", row_number
            )
            predicted = parse_nonnegative_number(
                row["predicted_passengers"], "predicted_passengers", row_number
            )
            age = parse_nonnegative_number(
                row["historical_observation_age_hours"],
                "historical_observation_age_hours",
                row_number,
            )

            try:
                delay_days = int(row["publication_delay_assumption_days"])
            except ValueError:
                raise ValueError(
                    f"Invalid publication delay in CSV row {row_number}"
                )

            if delay_days != PUBLICATION_DELAY_DAYS:
                raise ValueError(
                    f"Unexpected publication delay in CSV row {row_number}"
                )

            key = (route, target_time)

            if key in keys:
                raise ValueError(
                    f"Duplicate route and target time: {key}"
                )

            keys.add(key)
            route_counts[route] += 1

            records.append(
                (
                    MODEL_VERSION,
                    DATASET_VERSION_ID,
                    route,
                    target_time,
                    issue_time,
                    predicted,
                    MODEL_ID,
                )
            )

    if len(records) != EXPECTED_ROWS:
        raise ValueError(
            f"Expected {EXPECTED_ROWS} rows, found {len(records)}"
        )

    if set(route_counts) != EXPECTED_ROUTES:
        raise ValueError("The CSV does not contain exactly the expected routes")

    for route in sorted(EXPECTED_ROUTES):
        if route_counts[route] != EXPECTED_ROWS_PER_ROUTE:
            raise ValueError(
                f"Expected {EXPECTED_ROWS_PER_ROUTE} rows for {route}, "
                f"found {route_counts[route]}"
            )

    return records, route_counts


# --------------------------------------------------
# Database import
# --------------------------------------------------

def main():
    if not CSV_FILE.exists():
        raise FileNotFoundError(CSV_FILE)

    print("Loading and validating availability-aware predictions...")
    records, route_counts = load_and_validate_csv()

    print(f"Validated forecast rows: {len(records)}")
    print(f"Routes: {len(route_counts)}")
    print(f"Rows per route: {EXPECTED_ROWS_PER_ROUTE}")
    print("CSV validation: PASSED")

    password = getpass.getpass("PostgreSQL password: ")

    with psycopg.connect(
        host=DB_HOST,
        dbname=DATABASE,
        user=DB_USER,
        password=password,
    ) as conn:

        with conn.cursor() as cur:

            # Confirm the derived training dataset version.
            cur.execute(
                """
                SELECT dataset_version_id
                FROM dataset_versions
                WHERE dataset_version_id = %s
                  AND agency_key = 'NYC_MTA'
                """,
                (DATASET_VERSION_ID,),
            )

            if cur.fetchone() is None:
                raise RuntimeError(
                    "Expected NYC MTA dataset version was not found."
                )

            # Confirm the exact registered model.
            cur.execute(
                """
                SELECT model_name, model_version, training_dataset_version_id
                FROM model_registry
                WHERE model_id = %s
                """,
                (MODEL_ID,),
            )

            model = cur.fetchone()

            if model != (MODEL_NAME, MODEL_VERSION, DATASET_VERSION_ID):
                raise RuntimeError(
                    f"Model registry mismatch. Found: {model!r}"
                )

            # Prevent importing this batch more than once.
            cur.execute(
                """
                SELECT COUNT(*)
                FROM demand_forecasts
                WHERE dataset_version_id = %s
                  AND model_id = %s
                """,
                (DATASET_VERSION_ID, MODEL_ID),
            )

            existing_count = cur.fetchone()[0]

            if existing_count != 0:
                raise RuntimeError(
                    f"Found {existing_count} existing forecasts for "
                    f"dataset version {DATASET_VERSION_ID} and model {MODEL_ID}. "
                    "Import stopped to prevent duplicates."
                )

            print("Database dataset check: PASSED")
            print("Database model check: PASSED")
            print("Duplicate-import check: PASSED")
            print("Inserting forecasts...")

            cur.executemany(
                """
                INSERT INTO demand_forecasts (
                    model_version,
                    dataset_version_id,
                    route_id,
                    target_time,
                    forecast_issued_at,
                    predicted_passengers,
                    model_id
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                records,
            )

            # Verify the inserted batch before the transaction commits.
            cur.execute(
                """
                SELECT COUNT(*),
                       COUNT(DISTINCT route_id),
                       COUNT(DISTINCT target_time),
                       COUNT(*) FILTER (WHERE model_id = %s)
                FROM demand_forecasts
                WHERE dataset_version_id = %s
                  AND model_version = %s
                """,
                (MODEL_ID, DATASET_VERSION_ID, MODEL_VERSION),
            )

            total, routes, target_hours, linked = cur.fetchone()

            if (
                total != EXPECTED_ROWS
                or routes != len(EXPECTED_ROUTES)
                or target_hours != EXPECTED_ROWS_PER_ROUTE
                or linked != EXPECTED_ROWS
            ):
                raise RuntimeError(
                    "Post-insert verification failed: "
                    f"total={total}, routes={routes}, "
                    f"target_hours={target_hours}, linked={linked}"
                )

            cur.execute(
                """
                SELECT route_id, COUNT(*)
                FROM demand_forecasts
                WHERE dataset_version_id = %s
                  AND model_id = %s
                GROUP BY route_id
                ORDER BY route_id
                """,
                (DATASET_VERSION_ID, MODEL_ID),
            )

            database_route_counts = cur.fetchall()

            for route, count in database_route_counts:
                if count != EXPECTED_ROWS_PER_ROUTE:
                    raise RuntimeError(
                        f"Unexpected database count for {route}: {count}"
                    )

        # The transaction commits only after all checks succeed.

    print("\nFORECAST IMPORT SUCCESSFUL")
    print(f"Dataset version ID: {DATASET_VERSION_ID}")
    print(f"Model ID: {MODEL_ID}")
    print(f"Model version: {MODEL_VERSION}")
    print(f"Imported forecasts: {total}")
    print(f"Routes: {routes}")
    print(f"Distinct target hours: {target_hours}")
    print("\nForecasts per route:")

    for route, count in database_route_counts:
        print(f"{route}: {count}")


if __name__ == "__main__":
    main()
