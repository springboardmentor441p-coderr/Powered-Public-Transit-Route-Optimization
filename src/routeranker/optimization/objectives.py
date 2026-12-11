"""Explicit multi-objective definitions for predictive route optimization (Milestone 4.6)."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional

from routeranker.ingestion.schemas import DataMode, QualityFlag


class ObjectiveId(str, Enum):
    """Supported optimization objectives with distinct units and provenance."""

    PREDICTED_TRAVEL_TIME = "predicted_travel_time"
    ROUTE_DISTANCE = "route_distance"
    TRAFFIC_EXPOSURE = "traffic_exposure"
    OPERATIONAL_RISK = "operational_risk"
    PASSENGER_DEMAND_SUITABILITY = "passenger_demand_suitability"
    VEHICLE_OPERATIONAL_SUITABILITY = "vehicle_operational_suitability"


class OptimizationDirection(str, Enum):
    """Optimization sense for an objective."""

    MINIMIZE = "MINIMIZE"
    MAXIMIZE = "MAXIMIZE"


OBJECTIVE_DIRECTIONS: dict[ObjectiveId, OptimizationDirection] = {
    ObjectiveId.PREDICTED_TRAVEL_TIME: OptimizationDirection.MINIMIZE,
    ObjectiveId.ROUTE_DISTANCE: OptimizationDirection.MINIMIZE,
    ObjectiveId.TRAFFIC_EXPOSURE: OptimizationDirection.MINIMIZE,
    ObjectiveId.OPERATIONAL_RISK: OptimizationDirection.MINIMIZE,
    ObjectiveId.PASSENGER_DEMAND_SUITABILITY: OptimizationDirection.MAXIMIZE,
    ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY: OptimizationDirection.MAXIMIZE,
}

OBJECTIVE_UNITS: dict[ObjectiveId, str] = {
    ObjectiveId.PREDICTED_TRAVEL_TIME: "seconds",
    ObjectiveId.ROUTE_DISTANCE: "metres",
    ObjectiveId.TRAFFIC_EXPOSURE: "ratio_0_to_1",
    ObjectiveId.OPERATIONAL_RISK: "engineering_risk_score_0_to_1",
    ObjectiveId.PASSENGER_DEMAND_SUITABILITY: "boardings_per_bucket",
    ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY: "suitability_score_0_to_1",
}


@dataclass(frozen=True)
class ObjectiveValue:
    """Single evaluated objective metric with full provenance and availability metadata.

    Unavailable objectives retain `raw_value=None` and `available=False` and are never
    silently substituted with `0.0`.
    """

    objective_id: ObjectiveId
    raw_value: Optional[float]
    unit: str
    direction: OptimizationDirection
    data_source: str
    data_mode: DataMode
    quality_status: QualityFlag
    observed_at_utc: Optional[datetime]
    available: bool
    unavailable_reason: Optional[str] = None
    normalized_value: Optional[float] = None
    weight: Optional[float] = None
    weighted_contribution: Optional[float] = None

