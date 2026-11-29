
import csv
import hashlib
import getpass
from datetime import datetime, timedelta
from pathlib import Path

import psycopg


# --------------------------------------------------
# Configuration
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent
CSV_FILE = BASE_DIR / "data" / "hourly_ridership_training.csv"

DATABASE = "routeranker"
DB_USER = "postgres"
DB_HOST = "127.0.0.1"

DATASET_NAME = "NYC MTA Hourly Bus Ridership"
SOURCE_URL = "https://data.ny.gov/resource/gxb3-akrn.json"
SOURCE_DATASET_ID = "gxb3-akrn"

AGENCY_KEY = "NYC_MTA"
TIMEZONE = "America/New_York"
SCHEMA_VERSION = "nyc-mta-hourly-ridership-v1"

PUBLICATION_DELAY_DAYS = 7
EXPECTED_ROWS = 116928


def calculate_sha256(path):
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def load_and_validate_csv():
    records = []

    with CSV_FILE.open("r", newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)

        required = {"timestamp", "bus_route", "total_passengers"}

        if not required.issubset(reader.fieldnames or []):
            raise ValueError("CSV is missing required columns.")

        for row in reader:
            observation_time = datetime.fromisoformat(
                row["timestamp"].strip()
            )

            route = row["bus_route"].strip()
            passenger_count = int(row["total_passengers"])

            if not route:
                raise ValueError("Empty route ID found.")

            if passenger_count < 0:
                raise ValueError("Negative passenger count found.")

            available_at = (
                observation_time
                + timedelta(days=PUBLICATION_DELAY_DAYS, hours=1)
            )

            records.append(
                (
                    route,
                    observation_time,
                    passenger_count,
                    available_at,
                )
            )

    if len(records) != EXPECTED_ROWS:
        raise ValueError(
            f"Expected {EXPECTED_ROWS} rows, found {len(records)}."
        )

    keys = [(r[0], r[1]) for r in records]

    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate route-hour records found.")

    return records


def main():
    if not CSV_FILE.exists():
        raise FileNotFoundError(CSV_FILE)

    print("Calculating CSV SHA-256...")
    file_hash = calculate_sha256(CSV_FILE)

    print("Loading and validating observations...")
    records = load_and_validate_csv()

    observation_times = [r[1] for r in records]
    start_time = min(observation_times)
    end_time = max(observation_times)

    print(f"Validated rows: {len(records)}")
    print(f"Routes: {len(set(r[0] for r in records))}")
    print(f"Observation start: {start_time}")
    print(f"Observation end: {end_time}")
    print(f"SHA-256: {file_hash}")

    password = getpass.getpass("PostgreSQL password: ")

    with psycopg.connect(
        host=DB_HOST,
        dbname=DATABASE,
        user=DB_USER,
        password=password,
    ) as conn:

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT dataset_version_id
                FROM dataset_versions
                WHERE content_sha256 = %s
                  AND agency_key = %s
                  AND dataset_name = %s
                """,
                (file_hash, AGENCY_KEY, DATASET_NAME),
            )

            existing = cur.fetchone()

            if existing:
                dataset_version_id = existing[0]

                cur.execute(
                    """
                    SELECT COUNT(*)
                    FROM ridership_observations
                    WHERE dataset_version_id = %s
                    """,
                    (dataset_version_id,),
                )

                existing_count = cur.fetchone()[0]

                if existing_count == len(records):
                    print(
                        "This exact dataset version is already imported."
                    )
                    print(f"Dataset version ID: {dataset_version_id}")
                    return

                if existing_count != 0:
                    raise RuntimeError(
                        "An incomplete dataset version already exists. "
                        "No new observations were imported."
                    )

            else:
                cur.execute(
                    """
                    INSERT INTO dataset_versions (
                        dataset_name,
                        source_url,
                        source_dataset_id,
                        artifact_type,
                        file_path,
                        agency_key,
                        timezone,
                        schema_version,
                        captured_at,
                        content_sha256,
                        observation_start,
                        observation_end,
                        notes
                    )
                    VALUES (
                        %s, %s, %s, 'processed', %s, %s, %s, %s,
                        NULL, %s, %s, %s, %s
                    )
                    RETURNING dataset_version_id
                    """,
                    (
                        DATASET_NAME,
                        SOURCE_URL,
                        SOURCE_DATASET_ID,
                        "data/hourly_ridership_training.csv",
                        AGENCY_KEY,
                        TIMEZONE,
                        SCHEMA_VERSION,
                        file_hash,
                        start_time,
                        end_time,
                        (
                            "Hourly passenger boarding totals aggregated "
                            "by route and hour from the MTA source. "
                            "Availability uses an experimental assumed "
                            "policy: observation hour end plus 7 days; "
                            "not a verified MTA publication guarantee. "
                            "Six suspected reporting-anomaly dates are "
                            "retained in this source dataset and documented "
                            "in the separate audit CSV; they are excluded "
                            "from the cleaned model-training dataset. "
                            "Source timestamps are preserved as New York "
                            "local wall-clock time because the source does "
                            "not provide unambiguous UTC offsets."
                        ),
                    ),
                )

                dataset_version_id = cur.fetchone()[0]

            cur.executemany(
                """
                INSERT INTO ridership_observations (
                    dataset_version_id,
                    route_id,
                    observation_time,
                    passenger_count,
                    available_at
                )
                VALUES (%s, %s, %s, %s, %s)
                """,
                [
                    (
                        dataset_version_id,
                        route,
                        observation_time,
                        passenger_count,
                        available_at,
                    )
                    for route, observation_time, passenger_count, available_at
                    in records
                ],
            )

            cur.execute(
                """
                SELECT COUNT(*)
                FROM ridership_observations
                WHERE dataset_version_id = %s
                """,
                (dataset_version_id,),
            )

            imported_count = cur.fetchone()[0]

            if imported_count != len(records):
                raise RuntimeError(
                    f"Expected {len(records)} imported rows, "
                    f"found {imported_count}."
                )

        # The transaction commits automatically if everything succeeds.

    print("\nIMPORT SUCCESSFUL")
    print(f"Dataset version ID: {dataset_version_id}")
    print(f"Imported observations: {imported_count}")


if __name__ == "__main__":
    main()
