
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from backend.app.core.database import get_connection


router = APIRouter(prefix="/api", tags=["Route Ranking"])


@router.get("/routes/ranking")
def rank_routes(
    start_date: datetime = Query(...),
    end_date: datetime = Query(...),
    selected_routes: Optional[str] = Query(default=None),
    minimum_completeness: float = Query(
        default=0.0,
        ge=0.0,
        le=100.0,
    ),
    dataset_version_id: int = Query(default=1, ge=1),
    as_of_time: Optional[datetime] = Query(default=None),
):
    """
    Rank routes by average hourly estimated boardings.

    This measures observed passenger demand, not service productivity.

    When as_of_time is supplied, only observations considered available
    by that historical timestamp are included.

    The availability timestamp follows an experimental source-data
    policy, not a verified MTA publication guarantee.
    """

    if start_date.tzinfo is not None or end_date.tzinfo is not None:
        raise HTTPException(
            status_code=400,
            detail="Use timezone-naive NYC local timestamps.",
        )

    if as_of_time is not None and as_of_time.tzinfo is not None:
        raise HTTPException(
            status_code=400,
            detail="as_of_time must be a timezone-naive NYC local timestamp.",
        )

    if start_date > end_date:
        raise HTTPException(
            status_code=400,
            detail="start_date must be earlier than or equal to end_date.",
        )

    if start_date.minute != 0 or start_date.second != 0:
        raise HTTPException(
            status_code=400,
            detail="start_date must be aligned to the beginning of an hour.",
        )

    if end_date.minute != 0 or end_date.second != 0:
        raise HTTPException(
            status_code=400,
            detail="end_date must be aligned to the beginning of an hour.",
        )

    routes = None

    if selected_routes is not None:
        routes = [
            route.strip().upper()
            for route in selected_routes.split(",")
            if route.strip()
        ]

        if not routes:
            raise HTTPException(
                status_code=400,
                detail="At least one valid route ID must be supplied.",
            )

        if len(routes) != len(set(routes)):
            raise HTTPException(
                status_code=400,
                detail="Duplicate route IDs are not allowed.",
            )

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:

                cur.execute(
                    """
                    SELECT
                        dataset_version_id,
                        dataset_name,
                        timezone,
                        schema_version,
                        content_sha256,
                        notes
                    FROM dataset_versions
                    WHERE dataset_version_id = %s
                    """,
                    (dataset_version_id,),
                )

                dataset = cur.fetchone()

                if dataset is None:
                    raise HTTPException(
                        status_code=404,
                        detail="Requested dataset version was not found.",
                    )

                if routes is not None:
                    cur.execute(
                        """
                        SELECT DISTINCT route_id
                        FROM ridership_observations
                        WHERE dataset_version_id = %s
                          AND route_id = ANY(%s::text[])
                        """,
                        (dataset_version_id, routes),
                    )

                    existing_routes = {
                        row["route_id"] for row in cur.fetchall()
                    }

                    unknown_routes = [
                        route for route in routes
                        if route not in existing_routes
                    ]

                    if unknown_routes:
                        raise HTTPException(
                            status_code=404,
                            detail={
                                "message": (
                                    "Unknown route IDs were supplied "
                                    "for the requested dataset version."
                                ),
                                "unknown_routes": unknown_routes,
                                "dataset_version_id": dataset_version_id,
                            },
                        )

                cur.execute(
                    """
                    WITH expected AS (
                        SELECT generate_series(
                            %s::timestamp,
                            %s::timestamp,
                            INTERVAL '1 hour'
                        ) AS observation_time
                    ),

                    route_list AS (
                        SELECT DISTINCT route_id
                        FROM ridership_observations
                        WHERE dataset_version_id = %s
                          AND (
                              %s::text[] IS NULL
                              OR route_id = ANY(%s::text[])
                          )
                    ),

                    observed AS (
                        SELECT
                            route_id,
                            COUNT(*) AS observation_rows,
                            SUM(passenger_count) AS total_boardings,
                            AVG(passenger_count)
                                AS average_hourly_boardings,
                            MIN(observation_time) AS first_observation,
                            MAX(observation_time) AS last_observation,
                            COUNT(*) FILTER (
                                WHERE passenger_count = 0
                            ) AS zero_boarding_observations
                        FROM ridership_observations
                        WHERE dataset_version_id = %s
                          AND observation_time >= %s
                          AND observation_time <= %s
                          AND (
                              %s::text[] IS NULL
                              OR route_id = ANY(%s::text[])
                          )
                          AND (
                              %s::timestamp IS NULL
                              OR available_at <= %s::timestamp
                          )
                        GROUP BY route_id
                    )

                    SELECT
                        route_list.route_id,
                        COALESCE(observed.observation_rows, 0)
                            AS observation_rows,
                        expected.expected_rows,
                        COALESCE(observed.total_boardings, 0)
                            AS total_boardings,
                        ROUND(
                            observed.average_hourly_boardings::numeric,
                            2
                        ) AS average_hourly_boardings,
                        observed.first_observation,
                        observed.last_observation,
                        COALESCE(observed.zero_boarding_observations, 0)
                            AS zero_boarding_observations,
                        ROUND(
                            COALESCE(observed.observation_rows, 0)::numeric
                            / NULLIF(expected.expected_rows, 0) * 100,
                            2
                        ) AS completeness_percentage
                    FROM route_list
                    CROSS JOIN (
                        SELECT COUNT(*) AS expected_rows
                        FROM expected
                    ) AS expected
                    LEFT JOIN observed
                        ON route_list.route_id = observed.route_id
                    ORDER BY
                        average_hourly_boardings DESC NULLS LAST,
                        route_list.route_id
                    """,
                    (
                        start_date,
                        end_date,
                        dataset_version_id,
                        routes,
                        routes,
                        dataset_version_id,
                        start_date,
                        end_date,
                        routes,
                        routes,
                        as_of_time,
                        as_of_time,
                    ),
                )

                results = cur.fetchall()

        if not results:
            raise HTTPException(
                status_code=404,
                detail=(
                    "No routes were found in the requested dataset version."
                ),
            )

        eligible = [
            row for row in results
            if row["observation_rows"] > 0
            and row["completeness_percentage"] is not None
            and row["completeness_percentage"] >= minimum_completeness
        ]

        for position, row in enumerate(eligible, start=1):
            row["rank"] = position

        excluded = [
            {
                "route_id": row["route_id"],
                "observation_rows": row["observation_rows"],
                "completeness_percentage": row["completeness_percentage"],
            }
            for row in results
            if row not in eligible
        ]

        return {
            "status": "success",
            "ranking_metric": "average_hourly_estimated_boardings",
            "ranking_direction": "descending",
            "unit": "estimated boardings per payment-time hour",
            "comparison_basis": (
                "Average across available source-provided hourly timestamp "
                "records within the requested period"
            ),
            "completeness_basis": (
                "Expected hourly timestamps on the source timestamp grid. "
                "DST gaps and repeated clock hours are not independently "
                "reconstructed because the source does not preserve "
                "timezone offsets."
            ),
            "dataset": {
                "dataset_version_id": dataset["dataset_version_id"],
                "dataset_name": dataset["dataset_name"],
                "timezone": dataset["timezone"],
                "schema_version": dataset["schema_version"],
                "content_sha256": dataset["content_sha256"],
            },
            "availability_filter": {
                "as_of_time": as_of_time,
                "applied": as_of_time is not None,
                "policy_disclosure": (
                    "Availability uses an experimental assumed "
                    "seven-day-plus-one-hour delay. This is not a "
                    "verified MTA publication guarantee."
                ),
            },
            "start_date": start_date,
            "end_date": end_date,
            "expected_hourly_observations": results[0]["expected_rows"],
            "minimum_completeness_percentage": minimum_completeness,
            "eligible_route_count": len(eligible),
            "excluded_route_count": len(excluded),
            "ranking": eligible,
            "excluded_routes": excluded,
        }

    except HTTPException:
        raise

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not rank routes: {str(error)}",
        )
