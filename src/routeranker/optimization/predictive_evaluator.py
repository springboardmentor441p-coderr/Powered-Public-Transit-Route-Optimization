"""Predictive objective evaluation integrating Traffic, TravelTime, Demand, and Vehicle services."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from routeranker.ingestion.schemas import DataMode, PredictionStatus, QualityFlag
from routeranker.models.demand import DemandForecastService, DemandTarget
from routeranker.models.traffic import ModelValidationStatus, TrafficForecastService
from routeranker.models.travel_time import TravelTimePredictor
from routeranker.optimization.objectives import (
    OBJECTIVE_DIRECTIONS,
    OBJECTIVE_UNITS,
    ObjectiveId,
    ObjectiveValue,
)
from routeranker.optimization.risk import OperationalRiskAssessment, assess_operational_risk
from routeranker.traffic import TrafficService
from routeranker.vehicles import VehicleTrackingService


@dataclass(frozen=True)
class DirectedEdgeSpec:
    """Single directed edge along a candidate route."""

    u: int
    v: int
    key: int
    length_m: float
    bus_accessible: bool = True

    @property
    def segment_id(self) -> str:
        return f"{self.u}:{self.v}:{self.key}"


@dataclass(frozen=True)
class CandidateRouteInput:
    """Immutable candidate route representation preserving directed-edge identity."""

    candidate_id: str
    ordered_nodes: List[int]
    edges: List[DirectedEdgeSpec]
    distance_m: float
    detour_ratio: float = 1.0
    baseline_overlap: float = 1.0
    restriction_compliant: bool = True
    is_complete_topology: bool = True
    terminal_verified: bool = True
    shape_deviation_m: float = 0.0
    route_id: Optional[str] = None


@dataclass
class EvaluatedCandidateObjectives:
    """All computed objective values and risk details for one candidate route."""

    candidate: CandidateRouteInput
    objectives: Dict[ObjectiveId, ObjectiveValue]
    risk_assessment: OperationalRiskAssessment
    segments_with_predictions: int
    segments_missing_predictions: int
    forecast_horizon_minutes: int = 15
    missing_segment_ids: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


class PredictiveCandidateEvaluator:
    """Evaluates candidate routes against live/forecast traffic, demand, vehicle, and risk evidence."""

    def __init__(
        self,
        traffic_service: Optional[TrafficService] = None,
        forecast_service: Optional[TrafficForecastService] = None,
        travel_time_predictor: Optional[TravelTimePredictor] = None,
        demand_service: Optional[DemandForecastService] = None,
        vehicle_service: Optional[VehicleTrackingService] = None,
        allow_simulated_evidence: bool = False,
    ) -> None:
        self.traffic_service = traffic_service
        self.forecast_service = forecast_service
        self.travel_time_predictor = travel_time_predictor or TravelTimePredictor()
        self.demand_service = demand_service
        self.vehicle_service = vehicle_service
        self.allow_simulated_evidence = allow_simulated_evidence

    def evaluate_candidate(
        self,
        cand: CandidateRouteInput,
        horizon_minutes: int = 15,
        now_utc: Optional[datetime] = None,
    ) -> EvaluatedCandidateObjectives:
        now = now_utc or datetime.now(timezone.utc)
        warnings: List[str] = []

        # 1. Route Distance (always available from directed road graph)
        dist_obj = ObjectiveValue(
            objective_id=ObjectiveId.ROUTE_DISTANCE,
            raw_value=round(cand.distance_m, 2),
            unit=OBJECTIVE_UNITS[ObjectiveId.ROUTE_DISTANCE],
            direction=OBJECTIVE_DIRECTIONS[ObjectiveId.ROUTE_DISTANCE],
            data_source="osm_road_graph",
            data_mode=DataMode.HISTORICAL,
            quality_status=QualityFlag.VALID,
            observed_at_utc=now,
            available=True,
        )

        # 2. Segment-level Predicted Travel Time & Traffic Exposure
        seg_with_pred = 0
        seg_missing_pred = 0
        missing_seg_ids: List[str] = []
        total_pred_sec = 0.0
        congestion_samples: List[float] = []
        tt_source = "unavailable"
        tt_mode = DataMode.UNAVAILABLE
        tt_ts: Optional[datetime] = None

        forecast_capable = (
            self.forecast_service is not None
            and self.forecast_service.artifact is not None
            and self.forecast_service.artifact.validation_status != ModelValidationStatus.INSUFFICIENT_TRAINING_DATA
            and horizon_minutes in self.forecast_service.artifact.supported_horizons
        )

        for edge in cand.edges:
            seg_id = edge.segment_id
            seg_tt: Optional[float] = None

            # Check forecast service first
            if forecast_capable and self.forecast_service is not None:
                tt_pred = self.forecast_service.predict_travel_time(
                    segment_id=seg_id,
                    segment_length_m=edge.length_m,
                    horizon_minutes=horizon_minutes,
                    now_utc=now,
                )
                if tt_pred.prediction_status == PredictionStatus.OK and tt_pred.predicted_travel_time_sec:
                    seg_tt = tt_pred.predicted_travel_time_sec
                    tt_source = tt_pred.data_source
                    tt_mode = tt_pred.data_mode
                    tt_ts = tt_pred.prediction_timestamp_utc

            # Check fresh live traffic observation if forecast unavailable
            if seg_tt is None and self.traffic_service is not None:
                obs_list = self.traffic_service.get_segment_traffic(seg_id, now_utc=now)
                fresh = [
                    r.observation
                    for r in obs_list
                    if r.observation.quality_flag == QualityFlag.VALID
                    and r.observation.current_speed_kmh > 0.0
                    and (
                        self.allow_simulated_evidence
                        or r.observation.data_mode != DataMode.SIMULATED_NOT_LIVE
                    )
                ]
                if fresh:
                    obs = fresh[0]
                    seg_tt = edge.length_m / (obs.current_speed_kmh / 3.6)
                    tt_source = obs.source_provider
                    tt_mode = obs.data_mode
                    tt_ts = obs.observed_at_utc
                    if obs.congestion_ratio is not None:
                        congestion_samples.append(obs.congestion_ratio)

            if seg_tt is not None:
                seg_with_pred += 1
                total_pred_sec += seg_tt
            else:
                seg_missing_pred += 1
                missing_seg_ids.append(seg_id)

        total_edges = len(cand.edges)
        all_edges_predicted = total_edges > 0 and seg_missing_pred == 0
        if all_edges_predicted:
            tt_obj = ObjectiveValue(
                objective_id=ObjectiveId.PREDICTED_TRAVEL_TIME,
                raw_value=round(total_pred_sec, 2),
                unit=OBJECTIVE_UNITS[ObjectiveId.PREDICTED_TRAVEL_TIME],
                direction=OBJECTIVE_DIRECTIONS[ObjectiveId.PREDICTED_TRAVEL_TIME],
                data_source=tt_source,
                data_mode=tt_mode,
                quality_status=QualityFlag.VALID,
                observed_at_utc=tt_ts,
                available=True,
            )
        else:
            reason = (
                "Traffic predictions unavailable for all segments; static fallback active."
                if seg_with_pred == 0
                else f"Partial coverage: {seg_missing_pred}/{total_edges} segments lack eligible predictions."
            )
            warnings.append(reason)
            tt_obj = ObjectiveValue(
                objective_id=ObjectiveId.PREDICTED_TRAVEL_TIME,
                raw_value=None,
                unit=OBJECTIVE_UNITS[ObjectiveId.PREDICTED_TRAVEL_TIME],
                direction=OBJECTIVE_DIRECTIONS[ObjectiveId.PREDICTED_TRAVEL_TIME],
                data_source="unavailable",
                data_mode=DataMode.UNAVAILABLE,
                quality_status=QualityFlag.INCOMPLETE if seg_with_pred > 0 else QualityFlag.UNAVAILABLE,
                observed_at_utc=None,
                available=False,
                unavailable_reason=reason,
            )

        if congestion_samples and seg_missing_pred == 0:
            exp_val = round(sum(congestion_samples) / len(congestion_samples), 4)
            exp_obj = ObjectiveValue(
                objective_id=ObjectiveId.TRAFFIC_EXPOSURE,
                raw_value=exp_val,
                unit=OBJECTIVE_UNITS[ObjectiveId.TRAFFIC_EXPOSURE],
                direction=OBJECTIVE_DIRECTIONS[ObjectiveId.TRAFFIC_EXPOSURE],
                data_source=tt_source,
                data_mode=tt_mode,
                quality_status=QualityFlag.VALID,
                observed_at_utc=tt_ts,
                available=True,
            )
        else:
            exp_obj = ObjectiveValue(
                objective_id=ObjectiveId.TRAFFIC_EXPOSURE,
                raw_value=None,
                unit=OBJECTIVE_UNITS[ObjectiveId.TRAFFIC_EXPOSURE],
                direction=OBJECTIVE_DIRECTIONS[ObjectiveId.TRAFFIC_EXPOSURE],
                data_source="unavailable",
                data_mode=DataMode.UNAVAILABLE,
                quality_status=QualityFlag.INCOMPLETE if seg_with_pred > 0 else QualityFlag.UNAVAILABLE,
                observed_at_utc=None,
                available=False,
                unavailable_reason="Complete segment-level congestion observations unavailable.",
            )

        # 3. Engineering Operational Risk
        non_bus_count = sum(1 for e in cand.edges if not e.bus_accessible)
        non_bus_ratio = (non_bus_count / total_edges) if total_edges > 0 else 0.0
        missing_cov_ratio = (seg_missing_pred / total_edges) if total_edges > 0 else 1.0
        risk_assess = assess_operational_risk(
            non_bus_accessible_ratio=non_bus_ratio,
            detour_ratio=cand.detour_ratio,
            is_complete_topology=cand.is_complete_topology,
            terminal_verified=cand.terminal_verified,
            missing_traffic_coverage_ratio=missing_cov_ratio,
            shape_deviation_m=cand.shape_deviation_m,
        )
        risk_obj = ObjectiveValue(
            objective_id=ObjectiveId.OPERATIONAL_RISK,
            raw_value=risk_assess.total_risk_score,
            unit=OBJECTIVE_UNITS[ObjectiveId.OPERATIONAL_RISK],
            direction=OBJECTIVE_DIRECTIONS[ObjectiveId.OPERATIONAL_RISK],
            data_source="routeranker_engineering_risk",
            data_mode=DataMode.HISTORICAL,
            quality_status=QualityFlag.VALID,
            observed_at_utc=now,
            available=True,
        )

        # 4. Passenger-Demand Suitability (strictly gated on validated non-simulated forecast)
        demand_obj = self._evaluate_demand_objective(cand, horizon_minutes)

        # 5. Vehicle Operational Suitability (strictly gated on fresh AVL telemetry)
        veh_obj = self._evaluate_vehicle_objective(cand, now)

        objectives = {
            ObjectiveId.PREDICTED_TRAVEL_TIME: tt_obj,
            ObjectiveId.ROUTE_DISTANCE: dist_obj,
            ObjectiveId.TRAFFIC_EXPOSURE: exp_obj,
            ObjectiveId.OPERATIONAL_RISK: risk_obj,
            ObjectiveId.PASSENGER_DEMAND_SUITABILITY: demand_obj,
            ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY: veh_obj,
        }
        return EvaluatedCandidateObjectives(
            candidate=cand,
            objectives=objectives,
            risk_assessment=risk_assess,
            segments_with_predictions=seg_with_pred,
            segments_missing_predictions=seg_missing_pred,
            forecast_horizon_minutes=horizon_minutes,
            missing_segment_ids=missing_seg_ids,
            warnings=warnings,
        )

    def _evaluate_demand_objective(
        self, cand: CandidateRouteInput, horizon_minutes: int
    ) -> ObjectiveValue:
        if self.demand_service is None or not cand.route_id:
            return ObjectiveValue(
                objective_id=ObjectiveId.PASSENGER_DEMAND_SUITABILITY,
                raw_value=None,
                unit=OBJECTIVE_UNITS[ObjectiveId.PASSENGER_DEMAND_SUITABILITY],
                direction=OBJECTIVE_DIRECTIONS[ObjectiveId.PASSENGER_DEMAND_SUITABILITY],
                data_source="unavailable",
                data_mode=DataMode.UNAVAILABLE,
                quality_status=QualityFlag.UNAVAILABLE,
                observed_at_utc=None,
                available=False,
                unavailable_reason="Demand service unconfigured or route_id not specified.",
            )

        st = self.demand_service.get_model_status(target=DemandTarget.BOARDING_COUNT)
        if not st.get("forecast_capable") or st.get("validation_status") != ModelValidationStatus.VALIDATED.value:
            return ObjectiveValue(
                objective_id=ObjectiveId.PASSENGER_DEMAND_SUITABILITY,
                raw_value=None,
                unit=OBJECTIVE_UNITS[ObjectiveId.PASSENGER_DEMAND_SUITABILITY],
                direction=OBJECTIVE_DIRECTIONS[ObjectiveId.PASSENGER_DEMAND_SUITABILITY],
                data_source="unavailable",
                data_mode=DataMode.UNAVAILABLE,
                quality_status=QualityFlag.UNAVAILABLE,
                observed_at_utc=None,
                available=False,
                unavailable_reason="Validated passenger-demand model unavailable (INSUFFICIENT_TRAINING_DATA).",
            )

        # Exclude simulated-only datasets unless explicitly permitted in isolated tests
        if (
            not self.allow_simulated_evidence
            and any(r.data_mode == DataMode.SIMULATED_NOT_LIVE for r in self.demand_service.historical_records)
        ):
            return ObjectiveValue(
                objective_id=ObjectiveId.PASSENGER_DEMAND_SUITABILITY,
                raw_value=None,
                unit=OBJECTIVE_UNITS[ObjectiveId.PASSENGER_DEMAND_SUITABILITY],
                direction=OBJECTIVE_DIRECTIONS[ObjectiveId.PASSENGER_DEMAND_SUITABILITY],
                data_source="simulated_excluded",
                data_mode=DataMode.SIMULATED_NOT_LIVE,
                quality_status=QualityFlag.UNAVAILABLE,
                observed_at_utc=None,
                available=False,
                unavailable_reason="Simulated demand data is excluded from production optimization evidence.",
            )

        fc = self.demand_service.forecast(
            route_id=cand.route_id,
            target=DemandTarget.BOARDING_COUNT,
            horizon_minutes=horizon_minutes,
        )
        if fc.data_mode != DataMode.FORECAST or fc.predicted_value is None:
            return ObjectiveValue(
                objective_id=ObjectiveId.PASSENGER_DEMAND_SUITABILITY,
                raw_value=None,
                unit=OBJECTIVE_UNITS[ObjectiveId.PASSENGER_DEMAND_SUITABILITY],
                direction=OBJECTIVE_DIRECTIONS[ObjectiveId.PASSENGER_DEMAND_SUITABILITY],
                data_source=fc.data_source,
                data_mode=fc.data_mode,
                quality_status=fc.quality_flag,
                observed_at_utc=fc.prediction_timestamp_utc,
                available=False,
                unavailable_reason=fc.confidence_note,
            )

        return ObjectiveValue(
            objective_id=ObjectiveId.PASSENGER_DEMAND_SUITABILITY,
            raw_value=fc.predicted_value,
            unit=OBJECTIVE_UNITS[ObjectiveId.PASSENGER_DEMAND_SUITABILITY],
            direction=OBJECTIVE_DIRECTIONS[ObjectiveId.PASSENGER_DEMAND_SUITABILITY],
            data_source=fc.data_source,
            data_mode=fc.data_mode,
            quality_status=fc.quality_flag,
            observed_at_utc=fc.prediction_timestamp_utc,
            available=True,
        )

    def _evaluate_vehicle_objective(
        self, cand: CandidateRouteInput, now_utc: datetime
    ) -> ObjectiveValue:
        if self.vehicle_service is None or not cand.route_id:
            return ObjectiveValue(
                objective_id=ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY,
                raw_value=None,
                unit=OBJECTIVE_UNITS[ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY],
                direction=OBJECTIVE_DIRECTIONS[ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY],
                data_source="unavailable",
                data_mode=DataMode.UNAVAILABLE,
                quality_status=QualityFlag.UNAVAILABLE,
                observed_at_utc=None,
                available=False,
                unavailable_reason="Authorized BMTC AVL/GPS feed unavailable.",
            )

        latest = self.vehicle_service.store.list_latest(route_id=cand.route_id)
        fresh = [
            r
            for r in latest
            if (now_utc - r.position.observed_at_utc).total_seconds()
            <= self.vehicle_service.freshness_ttl_sec
            and (
                self.allow_simulated_evidence
                or r.position.data_mode != DataMode.SIMULATED_NOT_LIVE
            )
        ]
        if not fresh:
            return ObjectiveValue(
                objective_id=ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY,
                raw_value=None,
                unit=OBJECTIVE_UNITS[ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY],
                direction=OBJECTIVE_DIRECTIONS[ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY],
                data_source=self.vehicle_service.adapter.provider_name,
                data_mode=DataMode.UNAVAILABLE,
                quality_status=QualityFlag.UNAVAILABLE,
                observed_at_utc=None,
                available=False,
                unavailable_reason="No fresh authorized vehicle telemetry for this route.",
            )

        matched_ratio = sum(1 for r in fresh if r.road_match.segment_id is not None) / len(fresh)
        return ObjectiveValue(
            objective_id=ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY,
            raw_value=round(matched_ratio, 4),
            unit=OBJECTIVE_UNITS[ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY],
            direction=OBJECTIVE_DIRECTIONS[ObjectiveId.VEHICLE_OPERATIONAL_SUITABILITY],
            data_source=self.vehicle_service.adapter.provider_name,
            data_mode=DataMode.LIVE,
            quality_status=QualityFlag.VALID,
            observed_at_utc=fresh[0].position.observed_at_utc,
            available=True,
        )

