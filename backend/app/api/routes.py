
from datetime import datetime

from fastapi import APIRouter, HTTPException, Query

from backend.app.core.database import get_connection


router = APIRouter(prefix="/api", tags=["Routes"])


def validate_timestamp(value, field_name):
    if value is not None and value.tzinfo is not None:
        raise HTTPException(
            status_code=400,
            detail=f"{field_name} must be a timezone-naive NYC local timestamp.",
        )


def validate_date_range(start_date, end_date):
    validate_timestamp(start_date, "start_date")
    validate_timestamp(end_date, "end_date")

    if start_date is not None and end_date is not None:
        if start_date > end_date:
            raise HTTPException(
                status_code=400,
                detail="start_date must be earlier than or equal to end_date.",
            )


def get_unknown_routes(cur, selected_routes, dataset_version_id):
    cur.execute(
        """
        SELECT DISTINCT route_id
        FROM ridership_observations
        WHERE dataset_version_id = %s
          AND route_id = ANY(%s::text[])
        """,
        (dataset_version_id, selected_routes),
    )

    existing_routes = {row["route_id"] for row in cur.fetchall()}

    return [
        route
        for route in selected_routes
        if route not in existing_routes
    ]


@router.get("/routes")
def get_routes(
    dataset_version_id: int = Query(default=1, ge=1),
    as_of_time: datetime | None = Query(
        default=None,
        description="Only include observations available at or before this NYC local time.",
    ),
):
    """
    Return route-level ridership coverage and summary statistics.
    """

    validate_timestamp(as_of_time, "as_of_time")

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT
                        route_id,
                        COUNT(*) AS observation_rows,
                        COUNT(DISTINCT borough) AS borough_count,
                        ARRAY_AGG(DISTINCT borough ORDER BY borough)
                            FILTER (WHERE borough IS NOT NULL) AS boroughs,
                        MIN(observation_time) AS first_observation,
                        MAX(observation_time) AS last_observation,
                        SUM(passenger_count) AS total_boardings,
                        ROUND(AVG(passenger_count)::numeric, 2)
                            AS average_hourly_boardings,
                        COUNT(*) FILTER (
                            WHERE passenger_count = 0
                        ) AS zero_boarding_observations
                    FROM ridership_observations
                    WHERE dataset_version_id = %s
                      AND (
                          %s::timestamp IS NULL
                          OR available_at <= %s::timestamp
                      )
                    GROUP BY route_id
                    ORDER BY route_id
                    """,
                    (dataset_version_id, as_of_time, as_of_time),
                )

                routes = cur.fetchall()

        return {
            "status": "success",
            "dataset_version_id": dataset_version_id,
            "as_of_time": as_of_time,
            "availability_filter_applied": as_of_time is not None,
            "route_count": len(routes),
            "routes": routes,
        }

    except HTTPException:
        raise

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not retrieve route information: {str(error)}",
        )


@router.get("/routes/compare")
def compare_routes(
    routes: str = Query(
        ...,
        description="Comma-separated route IDs. Example: B6,M15",
    ),
    start_date: datetime = Query(...),
    end_date: datetime = Query(...),
    dataset_version_id: int = Query(default=1, ge=1),
    as_of_time: datetime | None = Query(
        default=None,
        description="Only include observations available at or before this NYC local time.",
    ),
):
    """
    Compare selected routes over the same date range.

    Statistics are calculated only for timestamps with observations
    for every selected route after applying the requested filters.
    """

    selected_routes = [
        route.strip().upper()
        for route in routes.split(",")
        if route.strip()
    ]

    if len(selected_routes) < 2:
        raise HTTPException(
            status_code=400,
            detail="Select at least two routes for comparison.",
        )

    if len(selected_routes) != len(set(selected_routes)):
        raise HTTPException(
            status_code=400,
            detail="Duplicate route IDs are not allowed.",
        )

    validate_date_range(start_date, end_date)
    validate_timestamp(as_of_time, "as_of_time")

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                unknown_routes = get_unknown_routes(
                    cur,
                    selected_routes,
                    dataset_version_id,
                )

                if unknown_routes:
                    raise HTTPException(
                        status_code=404,
                        detail={
                            "message": "Unknown route IDs were supplied for this dataset version.",
                            "unknown_routes": unknown_routes,
                            "dataset_version_id": dataset_version_id,
                        },
                    )

                cur.execute(
                    """
                    WITH filtered AS (
                        SELECT
                            route_id,
                            observation_time,
                            passenger_count
                        FROM ridership_observations
                        WHERE route_id = ANY(%s::text[])
                          AND dataset_version_id = %s
                          AND observation_time >= %s::timestamp
                          AND observation_time <= %s::timestamp
                          AND (
                              %s::timestamp IS NULL
                              OR available_at <= %s::timestamp
                          )
                    ),

                    common_times AS (
                        SELECT observation_time
                        FROM filtered
                        GROUP BY observation_time
                        HAVING COUNT(DISTINCT route_id) =
                            cardinality(%s::text[])
                    ),

                    matched AS (
                        SELECT
                            filtered.route_id,
                            filtered.observation_time,
                            filtered.passenger_count
                        FROM filtered
                        INNER JOIN common_times
                            ON filtered.observation_time =
                               common_times.observation_time
                    )

                    SELECT
                        route_id,
                        COUNT(*) AS observation_rows,
                        MIN(observation_time) AS first_observation,
                        MAX(observation_time) AS last_observation,
                        SUM(passenger_count) AS total_boardings,
                        ROUND(
                            AVG(passenger_count)::numeric,
                            2
                        ) AS average_hourly_boardings,
                        MIN(passenger_count) AS minimum_hourly_boardings,
                        MAX(passenger_count) AS maximum_hourly_boardings,
                        COUNT(*) FILTER (
                            WHERE passenger_count = 0
                        ) AS zero_boarding_observations,
                        (
                            SELECT COUNT(*)
                            FROM common_times
                        ) AS common_timestamp_count
                    FROM matched
                    GROUP BY route_id
                    ORDER BY route_id
                    """,
                    (
                        selected_routes,
                        dataset_version_id,
                        start_date,
                        end_date,
                        as_of_time,
                        as_of_time,
                        selected_routes,
                    ),
                )

                comparison = cur.fetchall()

        if not comparison:
            raise HTTPException(
                status_code=404,
                detail=(
                    "No common hourly observations were found for all "
                    "selected routes after applying the date, dataset, "
                    "and availability filters."
                ),
            )

        common_timestamp_count = comparison[0]["common_timestamp_count"]

        return {
            "status": "success",
            "selected_routes": selected_routes,
            "dataset_version_id": dataset_version_id,
            "start_date": start_date,
            "end_date": end_date,
            "as_of_time": as_of_time,
            "availability_filter_applied": as_of_time is not None,
            "comparison_basis": (
                "Common timestamps available for every selected route"
            ),
            "common_timestamp_count": common_timestamp_count,
            "unit": "estimated boardings per payment-time hour",
            "comparison": comparison,
        }

    except HTTPException:
        raise

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not compare routes: {str(error)}",
        )


@router.get("/routes/{route}/history")
def get_route_history(
    route: str,
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    dataset_version_id: int = Query(default=1, ge=1),
    as_of_time: datetime | None = Query(
        default=None,
        description="Only include observations available at or before this NYC local time.",
    ),
):
    """
    Return hourly boarding observations for one route.

    Dates represent NYC local payment-time timestamps.
    Historical availability is controlled by as_of_time.
    """

    route = route.strip().upper()

    if not route:
        raise HTTPException(
            status_code=400,
            detail="A route ID must be supplied.",
        )

    validate_date_range(start_date, end_date)
    validate_timestamp(as_of_time, "as_of_time")

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                unknown_routes = get_unknown_routes(
                    cur,
                    [route],
                    dataset_version_id,
                )

                if unknown_routes:
                    raise HTTPException(
                        status_code=404,
                        detail={
                            "message": "Unknown route ID for this dataset version.",
                            "unknown_routes": unknown_routes,
                            "dataset_version_id": dataset_version_id,
                        },
                    )

                cur.execute(
                    """
                    SELECT
                        route_id,
                        observation_time,
                        passenger_count AS hourly_boardings,
                        borough,
                        day_of_week,
                        dataset_version_id,
                        available_at
                    FROM ridership_observations
                    WHERE route_id = %s
                      AND dataset_version_id = %s
                      AND (
                          %s::timestamp IS NULL
                          OR observation_time >= %s::timestamp
                      )
                      AND (
                          %s::timestamp IS NULL
                          OR observation_time <= %s::timestamp
                      )
                      AND (
                          %s::timestamp IS NULL
                          OR available_at <= %s::timestamp
                      )
                    ORDER BY observation_time
                    """,
                    (
                        route,
                        dataset_version_id,
                        start_date,
                        start_date,
                        end_date,
                        end_date,
                        as_of_time,
                        as_of_time,
                    ),
                )

                history = cur.fetchall()

        if not history:
            raise HTTPException(
                status_code=404,
                detail=(
                    f"No ridership history found for route {route} "
                    "after applying the requested filters."
                ),
            )

        return {
            "status": "success",
            "route_id": route,
            "dataset_version_id": dataset_version_id,
            "record_count": len(history),
            "start_date": start_date,
            "end_date": end_date,
            "as_of_time": as_of_time,
            "availability_filter_applied": as_of_time is not None,
            "unit": "estimated boardings per payment-time hour",
            "history": history,
        }

    except HTTPException:
        raise

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not retrieve route history: {str(error)}",
        )
