
from pathlib import Path
from datetime import datetime

import json
import joblib
import pandas as pd

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from backend.app.api.ranking import router as ranking_router
from backend.app.api.coverage import router as coverage_router
from backend.app.api.routes import router as routes_router

PROJECT_ROOT = Path(__file__).resolve().parents[2]

MODEL_PATH = PROJECT_ROOT / "models" / "extra_trees_demand_model.joblib"
METADATA_PATH = PROJECT_ROOT / "models" / "demand_model_metadata.json"
FEATURES_PATH = PROJECT_ROOT / "data" / "demand_forecasting_features.csv"

PUBLICATION_DELAY_DAYS = 7
MINIMUM_HISTORY_AGE_HOURS = 169


app = FastAPI(
    title="RouteRanker API",
    description="NYC Bus Passenger Demand Forecasting Backend",
    version="1.0.0",
)


# Register API routers
app.include_router(ranking_router)
app.include_router(coverage_router)
app.include_router(routes_router)

model = None
metadata = None
feature_data = None


class PredictionRequest(BaseModel):
    bus_route: str
    timestamp: datetime


@app.on_event("startup")
def load_resources():
    global model, metadata, feature_data

    try:
        model = joblib.load(MODEL_PATH)

        with open(METADATA_PATH, "r", encoding="utf-8") as file:
            metadata = json.load(file)

        feature_data = pd.read_csv(
            FEATURES_PATH,
            parse_dates=[
                "timestamp",
                "forecast_issue_time",
                "historical_observation_time",
                "observation_available_time",
            ],
        )

    except Exception as error:
        raise RuntimeError(
            f"Could not load backend resources: {error}"
        )


@app.get("/")
def root():
    return {
        "message": "RouteRanker API is running",
        "project": "NYC Bus Route Optimization",
    }


@app.get("/health")
def health_check():
    if model is None or metadata is None or feature_data is None:
        raise HTTPException(
            status_code=503,
            detail="Backend resources are not loaded",
        )

    return {
        "status": "healthy",
        "model_loaded": True,
        "model_name": metadata.get("model_name"),
        "feature_dataset_loaded": True,
    }


@app.post("/predict")
def predict_demand(request: PredictionRequest):
    if model is None or metadata is None or feature_data is None:
        raise HTTPException(
            status_code=503,
            detail="Forecasting resources are not loaded",
        )

    if request.timestamp.tzinfo is not None:
        raise HTTPException(
            status_code=400,
            detail="Use a timezone-naive timestamp representing NYC local time.",
        )

    target_time = request.timestamp

    matching_rows = feature_data[
        (feature_data["bus_route"] == request.bus_route)
        & (feature_data["timestamp"] == target_time)
    ]

    if matching_rows.empty:
        raise HTTPException(
            status_code=404,
            detail="No prepared feature record exists for this route and timestamp.",
        )

    if len(matching_rows) > 1:
        raise HTTPException(
            status_code=409,
            detail="Duplicate route and timestamp records were found.",
        )

    row = matching_rows.iloc[0]

    issue_time = row["forecast_issue_time"]
    available_time = row["observation_available_time"]
    history_age = float(row["historical_observation_age_hours"])

    if issue_time != target_time:
        raise HTTPException(
            status_code=409,
            detail="Forecast issue time does not match the requested timestamp.",
        )

    if available_time > issue_time:
        raise HTTPException(
            status_code=409,
            detail="Historical observation was not available at forecast issue time.",
        )

    if history_age < MINIMUM_HISTORY_AGE_HOURS:
        raise HTTPException(
            status_code=409,
            detail="Historical observation does not satisfy the minimum age policy.",
        )

    features = metadata["features"]

    model_input = pd.DataFrame(
        [{feature: row[feature] for feature in features}],
        columns=features,
    )

    prediction = float(model.predict(model_input)[0])

    return {
        "bus_route": request.bus_route,
        "forecast_timestamp": target_time.isoformat(),
        "forecast_issue_time": issue_time.isoformat(),
        "predicted_passengers": round(max(0.0, prediction), 2),
        "model_name": metadata.get("model_name"),
        "historical_observation_time": row[
            "historical_observation_time"
        ].isoformat(),
        "observation_available_time": available_time.isoformat(),
        "historical_observation_age_hours": history_age,
        "publication_delay_assumption_days": PUBLICATION_DELAY_DAYS,
        "availability_check": "passed",
    }
