
from pathlib import Path

import numpy as np
import pandas as pd


# ------------------------------------------------------------
# CONFIGURATION
# ------------------------------------------------------------

DEMAND_FILE = Path(
    "data/demand_forecasting_predictions_availability_v1.csv"
)

SCHEDULE_FILE = Path(
    "data/gtfs/processed/route_schedule_hourly_by_day_type.csv"
)

OUTPUT_DIR = Path("data/analysis_v2")

VALID_DAY_TYPES = {"Weekday", "Weekend"}
REGULAR_HOURS = range(24)


# ------------------------------------------------------------
# VALIDATION AND PREPARATION
# ------------------------------------------------------------

def require_columns(data, required, filename):
    missing = sorted(set(required) - set(data.columns))

    if missing:
        raise ValueError(
            f"{filename} is missing required columns: {missing}"
        )


def load_demand():
    if not DEMAND_FILE.exists():
        raise FileNotFoundError(
            f"Demand file not found: {DEMAND_FILE}"
        )

    demand = pd.read_csv(DEMAND_FILE)

    required = [
        "timestamp",
        "bus_route",
        "actual_passengers",
    ]

    require_columns(demand, required, DEMAND_FILE)

    demand["timestamp"] = pd.to_datetime(
        demand["timestamp"],
        errors="coerce"
    )

    demand["actual_passengers"] = pd.to_numeric(
        demand["actual_passengers"],
        errors="coerce"
    )

    if demand["timestamp"].isna().any():
        raise ValueError(
            "Demand file contains invalid timestamps."
        )

    if demand["bus_route"].isna().any():
        raise ValueError(
            "Demand file contains missing route identifiers."
        )

    if demand["actual_passengers"].isna().any():
        raise ValueError(
            "Demand file contains invalid passenger values."
        )

    if not np.isfinite(
        demand["actual_passengers"].to_numpy(dtype=float)
    ).all():
        raise ValueError(
            "Demand file contains non-finite passenger values."
        )

    if (demand["actual_passengers"] < 0).any():
        raise ValueError(
            "Demand file contains negative passenger values."
        )

    if demand.duplicated(
        ["bus_route", "timestamp"]
    ).any():
        raise ValueError(
            "Demand file contains duplicate route-timestamp records."
        )

    demand["service_hour"] = demand["timestamp"].dt.hour
    demand["date"] = demand["timestamp"].dt.date
    demand["weekday_number"] = demand["timestamp"].dt.dayofweek

    demand["day_type"] = np.where(
        demand["weekday_number"] >= 5,
        "Weekend",
        "Weekday"
    )

    return demand


def load_schedule():
    if not SCHEDULE_FILE.exists():
        raise FileNotFoundError(
            f"Schedule file not found: {SCHEDULE_FILE}"
        )

    schedule = pd.read_csv(SCHEDULE_FILE)

    required = [
        "feed",
        "route_id",
        "day_type",
        "service_hour",
        "mean",
        "median",
        "min",
        "max",
    ]

    require_columns(schedule, required, SCHEDULE_FILE)

    schedule["service_hour"] = pd.to_numeric(
        schedule["service_hour"],
        errors="coerce"
    )

    for column in ["mean", "median", "min", "max"]:
        schedule[column] = pd.to_numeric(
            schedule[column],
            errors="coerce"
        )

    if schedule["service_hour"].isna().any():
        raise ValueError(
            "Schedule profile contains invalid service hours."
        )

    if schedule[
        ["feed", "route_id", "day_type"]
    ].isna().any().any():
        raise ValueError(
            "Schedule profile contains missing route/feed/day-type values."
        )

    if schedule[
        ["mean", "median", "min", "max"]
    ].isna().any().any():
        raise ValueError(
            "Schedule profile contains invalid schedule statistics."
        )

    if not np.isfinite(
        schedule[
            ["mean", "median", "min", "max"]
        ].to_numpy(dtype=float)
    ).all():
        raise ValueError(
            "Schedule profile contains non-finite values."
        )

    if (schedule[
        ["mean", "median", "min", "max"]
    ] < 0).any().any():
        raise ValueError(
            "Schedule profile contains negative trip counts."
        )

    keys = [
        "feed",
        "route_id",
        "day_type",
        "service_hour",
    ]

    if schedule.duplicated(keys).any():
        raise ValueError(
            "Duplicate feed-route-day-type-hour schedule keys found."
        )

    # A route should belong to exactly one target feed.
    feed_counts = schedule.groupby(
        "route_id"
    )["feed"].nunique()

    if (feed_counts > 1).any():
        conflicting = feed_counts[
            feed_counts > 1
        ].index.tolist()

        raise ValueError(
            "Routes appear in multiple feeds: "
            f"{conflicting}"
        )

    return schedule


# ------------------------------------------------------------
# DEMAND PROFILE
# ------------------------------------------------------------

def build_demand_profile(demand):
    profile = (
        demand.groupby(
            [
                "bus_route",
                "service_hour",
                "day_type",
            ],
            as_index=False
        )
        .agg(
            average_actual_passengers=(
                "actual_passengers",
                "mean"
            ),
            median_actual_passengers=(
                "actual_passengers",
                "median"
            ),
            observation_count=(
                "actual_passengers",
                "count"
            ),
            unique_dates=(
                "date",
                "nunique"
            ),
        )
    )

    return profile


# ------------------------------------------------------------
# SCHEDULE PROFILE PREPARATION
# ------------------------------------------------------------

def prepare_schedule_profile(schedule):
    ordinary = schedule[
        schedule["day_type"].isin(VALID_DAY_TYPES)
        & schedule["service_hour"].isin(REGULAR_HOURS)
    ].copy()

    excluded = schedule[
        ~(
            schedule["day_type"].isin(VALID_DAY_TYPES)
            & schedule["service_hour"].isin(REGULAR_HOURS)
        )
    ].copy()

    ordinary = ordinary.rename(
        columns={
            "route_id": "bus_route",
            "mean": "average_scheduled_trip_starts",
            "median": "median_scheduled_trip_starts",
            "min": "minimum_scheduled_trip_starts",
            "max": "maximum_scheduled_trip_starts",
        }
    )

    return ordinary, excluded


# ------------------------------------------------------------
# DEMAND-SCHEDULE COMPARISON
# ------------------------------------------------------------

def compare_profiles(demand_profile, schedule_profile):
    comparison = demand_profile.merge(
        schedule_profile[
            [
                "feed",
                "bus_route",
                "service_hour",
                "day_type",
                "average_scheduled_trip_starts",
                "median_scheduled_trip_starts",
                "minimum_scheduled_trip_starts",
                "maximum_scheduled_trip_starts",
            ]
        ],
        on=[
            "bus_route",
            "service_hour",
            "day_type",
        ],
        how="outer",
        validate="one_to_one",
        indicator=True,
    )

    comparison["match_status"] = comparison["_merge"].map(
        {
            "both": "Matched",
            "left_only": "Demand profile only",
            "right_only": "Schedule profile only",
        }
    )

    comparison = comparison.drop(
        columns=["_merge"]
    )

    comparison["relative_demand_index"] = np.nan
    comparison["relative_schedule_index"] = np.nan
    comparison["relative_alignment_gap"] = np.nan

    matched = comparison[
        comparison["match_status"] == "Matched"
    ].copy()

    # Calculate indices within each route and day type.
    demand_reference = matched.groupby(
        ["bus_route", "day_type"]
    )["average_actual_passengers"].transform("mean")

    schedule_reference = matched.groupby(
        ["bus_route", "day_type"]
    )["average_scheduled_trip_starts"].transform("mean")

    valid_reference = (
        demand_reference.gt(0)
        & schedule_reference.gt(0)
    )

    matched.loc[
        valid_reference,
        "relative_demand_index"
    ] = (
        matched.loc[
            valid_reference,
            "average_actual_passengers"
        ]
        / demand_reference[valid_reference]
        * 100
    )

    matched.loc[
        valid_reference,
        "relative_schedule_index"
    ] = (
        matched.loc[
            valid_reference,
            "average_scheduled_trip_starts"
        ]
        / schedule_reference[valid_reference]
        * 100
    )

    matched["relative_alignment_gap"] = (
        matched["relative_demand_index"]
        - matched["relative_schedule_index"]
    )

    index_columns = [
        "relative_demand_index",
        "relative_schedule_index",
        "relative_alignment_gap",
    ]

    comparison = comparison.drop(
        columns=index_columns
    )

    comparison = comparison.merge(
        matched[
            [
                "bus_route",
                "service_hour",
                "day_type",
                *index_columns,
            ]
        ],
        on=[
            "bus_route",
            "service_hour",
            "day_type",
        ],
        how="left",
        validate="one_to_one",
    )

    comparison[index_columns] = comparison[
        index_columns
    ].round(2)

    return comparison


# ------------------------------------------------------------
# SUMMARY
# ------------------------------------------------------------

def build_summary(
    demand,
    demand_profile,
    schedule,
    schedule_profile,
    excluded_schedule,
    comparison,
):
    matched = comparison[
        comparison["match_status"] == "Matched"
    ]

    demand_only = comparison[
        comparison["match_status"] == "Demand profile only"
    ]

    schedule_only = comparison[
        comparison["match_status"] == "Schedule profile only"
    ]

    summary = [
        ("Demand records", len(demand)),
        ("Demand profile rows", len(demand_profile)),
        ("Demand routes", demand["bus_route"].nunique()),
        (
            "Demand start date",
            str(demand["timestamp"].min())
        ),
        (
            "Demand end date",
            str(demand["timestamp"].max())
        ),
        ("GTFS schedule profile rows", len(schedule)),
        ("GTFS schedule routes", schedule["route_id"].nunique()),
        ("GTFS feeds", schedule["feed"].nunique()),
        ("GTFS schedule profile date start", "2026-10-12"),
        ("GTFS schedule profile date end", "2027-01-02"),
        ("Ordinary schedule profile rows", len(schedule_profile)),
        ("Excluded schedule profile rows", len(excluded_schedule)),
        ("Matched route-hour-day profiles", len(matched)),
        ("Demand-only profiles", len(demand_only)),
        ("Schedule-only profiles", len(schedule_only)),
        ("Matched routes", matched["bus_route"].nunique()),
        ("Matched weekday/weekend profiles", matched["day_type"].nunique()),
    ]

    return pd.DataFrame(
        summary,
        columns=["metric", "value"]
    )


# ------------------------------------------------------------
# MAIN
# ------------------------------------------------------------

def main():
    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    print("=" * 75)
    print("DEMAND AND GTFS SCHEDULE PROFILE COMPARISON V2")
    print("=" * 75)

    demand = load_demand()
    schedule = load_schedule()

    print("\nINPUT VALIDATION")
    print("-" * 75)
    print(f"Demand records: {len(demand):,}")
    print(f"Demand routes: {demand['bus_route'].nunique()}")
    print(
        "Demand date range:",
        demand["timestamp"].min(),
        "to",
        demand["timestamp"].max()
    )
    print(f"GTFS schedule records: {len(schedule):,}")
    print(f"GTFS routes: {schedule['route_id'].nunique()}")
    print(f"GTFS feeds: {schedule['feed'].nunique()}")

    demand_profile = build_demand_profile(demand)

    schedule_profile, excluded_schedule = (
        prepare_schedule_profile(schedule)
    )

    comparison = compare_profiles(
        demand_profile,
        schedule_profile
    )

    summary = build_summary(
        demand,
        demand_profile,
        schedule,
        schedule_profile,
        excluded_schedule,
        comparison,
    )

    matched = comparison[
        comparison["match_status"] == "Matched"
    ].copy()

    demand_only = comparison[
        comparison["match_status"] == "Demand profile only"
    ].copy()

    schedule_only = comparison[
        comparison["match_status"] == "Schedule profile only"
    ].copy()

    # Sort for easier inspection.
    sort_columns = [
        "bus_route",
        "day_type",
        "service_hour",
    ]

    comparison = comparison.sort_values(
        sort_columns
    )

    matched = matched.sort_values(
        sort_columns
    )

    demand_only = demand_only.sort_values(
        sort_columns
    )

    schedule_only = schedule_only.sort_values(
        sort_columns
    )

    # --------------------------------------------------------
    # SAVE OUTPUTS
    # --------------------------------------------------------

    outputs = {
        "demand_schedule_comparison_v2.csv": comparison,
        "matched_demand_schedule_profiles.csv": matched,
        "unmatched_demand_profiles.csv": demand_only,
        "unmatched_schedule_profiles.csv": schedule_only,
        "excluded_schedule_profiles.csv": excluded_schedule,
        "demand_schedule_comparison_summary.csv": summary,
    }

    for filename, dataframe in outputs.items():
        output_path = OUTPUT_DIR / filename
        dataframe.to_csv(
            output_path,
            index=False
        )

    # --------------------------------------------------------
    # REPORT
    # --------------------------------------------------------

    print("\nMATCHING RESULTS")
    print("=" * 75)
    print(f"Demand profiles: {len(demand_profile):,}")
    print(f"Ordinary schedule profiles: {len(schedule_profile):,}")
    print(f"Matched profiles: {len(matched):,}")
    print(f"Demand-only profiles: {len(demand_only):,}")
    print(f"Schedule-only profiles: {len(schedule_only):,}")
    print(f"Excluded schedule profiles: {len(excluded_schedule):,}")

    print("\nMATCHED ROUTES")
    print("-" * 75)

    if not matched.empty:
        print(
            sorted(
                matched["bus_route"].dropna().unique()
            )
        )
    else:
        print("No matched profiles.")

    print("\nMATCHED PROFILES BY DAY TYPE")
    print("-" * 75)

    if not matched.empty:
        print(
            matched.groupby("day_type")
            .size()
            .to_string()
        )

    print("\nUNMATCHED DEMAND PROFILES")
    print("-" * 75)

    if demand_only.empty:
        print("None")
    else:
        print(
            demand_only[
                [
                    "bus_route",
                    "day_type",
                    "service_hour",
                ]
            ].to_string(index=False)
        )

    print("\nUNMATCHED SCHEDULE PROFILES")
    print("-" * 75)

    if schedule_only.empty:
        print("None")
    else:
        print(
            schedule_only[
                [
                    "feed",
                    "bus_route",
                    "day_type",
                    "service_hour",
                ]
            ].to_string(index=False)
        )

    print("\nIMPORTANT INTERPRETATION")
    print("-" * 75)
    print(
        "Demand observations and GTFS schedules cover different "
        "date periods."
    )
    print(
        "This is an aggregate weekday/weekend profile comparison, "
        "not same-date historical operational validation."
    )
    print(
        "GTFS values represent scheduled first-stop trip departures, "
        "not completed trips, actual vehicle movements, passenger "
        "capacity, or observed service frequency."
    )
    print(
        "Relative alignment gaps describe differences in normalized "
        "hourly profiles. They do not establish service adequacy."
    )

    print("\nOUTPUT FILES")
    print("-" * 75)

    for filename in outputs:
        print(OUTPUT_DIR / filename)

    print("\nComparison completed successfully.")


if __name__ == "__main__":
    main()
