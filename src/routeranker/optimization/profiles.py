"""Configurable optimization profiles for RouteRanker (Milestone 4.6)."""

from dataclasses import dataclass
from enum import Enum
from typing import Dict, List

from routeranker.optimization.objectives import ObjectiveId


class OptimizationProfile(str, Enum):
    """Named decision-support profiles with transparent default weights."""

    BALANCED = "BALANCED"
    FASTEST = "FASTEST"
    SHORTEST = "SHORTEST"
    LOW_RISK = "LOW_RISK"
    TRAFFIC_RESILIENT = "TRAFFIC_RESILIENT"
    DEMAND_AWARE = "DEMAND_AWARE"


@dataclass(frozen=True)
class ProfileDefinition:
    """Documentation and weight configuration for one optimization profile."""

    profile: OptimizationProfile
    intended_use: str
    included_objectives: List[ObjectiveId]
    default_weights: Dict[ObjectiveId, float]
    required_evidence: List[str]
    missing_data_behavior: str


OPTIMIZATION_PROFILES: Dict[OptimizationProfile, ProfileDefinition] = {
    OptimizationProfile.BALANCED: ProfileDefinition(
        profile=OptimizationProfile.BALANCED,
        intended_use="Balanced trade-off across predicted travel time, distance, and engineering risk.",
        included_objectives=[
            ObjectiveId.PREDICTED_TRAVEL_TIME,
            ObjectiveId.ROUTE_DISTANCE,
            ObjectiveId.OPERATIONAL_RISK,
        ],
        default_weights={
            ObjectiveId.PREDICTED_TRAVEL_TIME: 0.45,
            ObjectiveId.ROUTE_DISTANCE: 0.30,
            ObjectiveId.OPERATIONAL_RISK: 0.25,
        },
        required_evidence=["road_graph"],
        missing_data_behavior="Excludes unavailable travel-time predictions and renormalizes over distance + risk.",
    ),
    OptimizationProfile.FASTEST: ProfileDefinition(
        profile=OptimizationProfile.FASTEST,
        intended_use="Prioritize lowest predicted travel time when traffic forecasts are available.",
        included_objectives=[
            ObjectiveId.PREDICTED_TRAVEL_TIME,
            ObjectiveId.TRAFFIC_EXPOSURE,
            ObjectiveId.ROUTE_DISTANCE,
        ],
        default_weights={
            ObjectiveId.PREDICTED_TRAVEL_TIME: 0.65,
            ObjectiveId.TRAFFIC_EXPOSURE: 0.20,
            ObjectiveId.ROUTE_DISTANCE: 0.15,
        },
        required_evidence=["traffic_predictions"],
        missing_data_behavior="Falls back to static distance evaluation with explicit STATIC_FALLBACK labeling.",
    ),
    OptimizationProfile.SHORTEST: ProfileDefinition(
        profile=OptimizationProfile.SHORTEST,
        intended_use="Prioritize physical road-network distance while preserving operational risk visibility.",
        included_objectives=[
            ObjectiveId.ROUTE_DISTANCE,
            ObjectiveId.OPERATIONAL_RISK,
        ],
        default_weights={
            ObjectiveId.ROUTE_DISTANCE: 0.80,
            ObjectiveId.OPERATIONAL_RISK: 0.20,
        },
        required_evidence=["road_graph"],
        missing_data_behavior="Always available using deterministic road-graph distances.",
    ),
    OptimizationProfile.LOW_RISK: ProfileDefinition(
        profile=OptimizationProfile.LOW_RISK,
        intended_use="Prioritize bus-accessible corridors with lowest engineering & topology risk.",
        included_objectives=[
            ObjectiveId.OPERATIONAL_RISK,
            ObjectiveId.ROUTE_DISTANCE,
        ],
        default_weights={
            ObjectiveId.OPERATIONAL_RISK: 0.70,
            ObjectiveId.ROUTE_DISTANCE: 0.30,
        },
        required_evidence=["road_graph"],
        missing_data_behavior="Evaluates static graph access, detour, and evidence-coverage uncertainty.",
    ),
    OptimizationProfile.TRAFFIC_RESILIENT: ProfileDefinition(
        profile=OptimizationProfile.TRAFFIC_RESILIENT,
        intended_use="Avoid heavily congested segments and corridors lacking reliable traffic coverage.",
        included_objectives=[
            ObjectiveId.TRAFFIC_EXPOSURE,
            ObjectiveId.OPERATIONAL_RISK,
            ObjectiveId.PREDICTED_TRAVEL_TIME,
            ObjectiveId.ROUTE_DISTANCE,
        ],
        default_weights={
            ObjectiveId.TRAFFIC_EXPOSURE: 0.45,
            ObjectiveId.OPERATIONAL_RISK: 0.25,
            ObjectiveId.PREDICTED_TRAVEL_TIME: 0.20,
            ObjectiveId.ROUTE_DISTANCE: 0.10,
        },
        required_evidence=["traffic_observations_or_predictions"],
        missing_data_behavior="Excludes unavailable traffic objectives and records evidence-coverage uncertainty.",
    ),
    OptimizationProfile.DEMAND_AWARE: ProfileDefinition(
        profile=OptimizationProfile.DEMAND_AWARE,
        intended_use="Incorporate validated passenger-demand forecasts alongside travel time and distance.",
        included_objectives=[
            ObjectiveId.PASSENGER_DEMAND_SUITABILITY,
            ObjectiveId.PREDICTED_TRAVEL_TIME,
            ObjectiveId.ROUTE_DISTANCE,
            ObjectiveId.OPERATIONAL_RISK,
        ],
        default_weights={
            ObjectiveId.PASSENGER_DEMAND_SUITABILITY: 0.35,
            ObjectiveId.PREDICTED_TRAVEL_TIME: 0.30,
            ObjectiveId.ROUTE_DISTANCE: 0.20,
            ObjectiveId.OPERATIONAL_RISK: 0.15,
        },
        required_evidence=["validated_demand_forecast"],
        missing_data_behavior="Excludes demand objective when ridership model is unavailable or unvalidated.",
    ),
}

