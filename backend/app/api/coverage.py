from fastapi import APIRouter, HTTPException

from backend.app.core.database import get_connection


router = APIRouter(prefix="/api/data", tags=["Data Coverage"])


@router.get("/coverage")
def get_data_coverage():
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:

                cur.execute("""
                    SELECT
                        dataset_version_id,
                        dataset_name,
                        source_url,
                        source_dataset_id,
                        artifact_type,
                        agency_key,
                        timezone,
                        schema_version,
                        observation_start,
                        observation_end,
                        captured_at,
                        created_at
                    FROM dataset_versions
                    ORDER BY dataset_version_id
                """)
                datasets = cur.fetchall()

                cur.execute("""
                    SELECT
                        COUNT(*) AS observation_rows,
                        COUNT(DISTINCT route_id) AS route_count,
                        MIN(observation_time) AS first_observation,
                        MAX(observation_time) AS last_observation,
                        COUNT(*) FILTER (
                            WHERE available_at IS NULL
                        ) AS missing_availability
                    FROM ridership_observations
                """)
                ridership = cur.fetchone()

                cur.execute("""
                    SELECT
                        COUNT(*) AS forecast_rows,
                        COUNT(DISTINCT route_id) AS route_count,
                        MIN(target_time) AS first_target,
                        MAX(target_time) AS last_target,
                        COUNT(DISTINCT model_id) AS model_count
                    FROM demand_forecasts
                """)
                forecasts = cur.fetchone()

                cur.execute("""
                    SELECT
                        model_id,
                        model_name,
                        model_version,
                        algorithm,
                        training_dataset_version_id,
                        trained_at,
                        created_at
                    FROM model_registry
                    ORDER BY model_id
                """)
                models = cur.fetchall()

        return {
            "status": "success",
            "datasets": datasets,
            "ridership": ridership,
            "forecasts": forecasts,
            "models": models,
            "schedule_data": {
                "database_persistence": False,
                "note": "GTFS schedule profiles are currently stored as project files, not PostgreSQL records."
            }
        }

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Could not retrieve data coverage: {str(error)}"
        )
