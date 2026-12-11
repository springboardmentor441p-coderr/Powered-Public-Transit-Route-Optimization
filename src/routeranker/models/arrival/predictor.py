"""Arrival-time (ETA) prediction and chronological AVL evaluation (Milestone 4.5)."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
import math
from statistics import median
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from routeranker.features.temporal import extract_temporal_features
from routeranker.ingestion.schemas import DataMode, PredictionStatus, QualityFlag
from routeranker.models.traffic.models import ModelValidationStatus
from routeranker.road_graph import geodesic_distance_m
from routeranker.traffic.service import TrafficService
from routeranker.vehicles.storage import StoredVehicleRecord


class ETAMethod(str, Enum):
    """Explicitly distinguishes measured/traffic-derived/static-assumption/historical ETAs."""

    TRAFFIC_AWARE = "TRAFFIC_AWARE"
    STATIC_ASSUMPTION_BASELINE = "STATIC_ASSUMPTION_BASELINE"
    HISTORICAL_AVL_MODEL = "HISTORICAL_AVL_MODEL"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class StopETA:
    """Estimated arrival time at one upcoming stop for a tracked vehicle."""

    vehicle_id: str
    route_id: Optional[str]
    trip_id: Optional[str]
    stop_id: str
    stop_name: Optional[str]
    predicted_arrival_utc: Optional[datetime]
    remaining_travel_time_sec: Optional[float]
    prediction_timestamp_utc: datetime
    forecast_horizon_minutes: int
    data_source: str
    data_mode: DataMode
    quality_flag: QualityFlag
    prediction_status: PredictionStatus
    eta_method: ETAMethod
    confidence_note: str
    reason: Optional[str] = None


@dataclass(frozen=True)
class ETAEvaluationSample:
    """Historical AVL prediction vs actual arrival pair for chronological evaluation."""

    route_id: str
    stop_id: str
    predicted_arrival_utc: datetime
    actual_arrival_utc: datetime
    prediction_timestamp_utc: datetime
    forecast_horizon_minutes: int


@dataclass(frozen=True)
class ETAEvaluationMetrics:
    """ETA error metrics in seconds."""

    mae_sec: float
    rmse_sec: float
    median_ae_sec: float
    p90_ae_sec: float
    sample_count: int


@dataclass(frozen=True)
class ETAEvaluationReport:
    """Chronological evaluation summary for future historical AVL datasets."""

    validation_status: ModelValidationStatus
    overall_metrics: Optional[ETAEvaluationMetrics]
    metrics_by_horizon: Dict[int, ETAEvaluationMetrics] = field(default_factory=dict)
    metrics_by_route: Dict[str, ETAEvaluationMetrics] = field(default_factory=dict)
    metrics_by_period: Dict[str, ETAEvaluationMetrics] = field(default_factory=dict)
    message: Optional[str] = None


def _compute_eta_metrics(samples: Sequence[ETAEvaluationSample]) -> ETAEvaluationMetrics:
    errs = [abs((s.predicted_arrival_utc - s.actual_arrival_utc).total_seconds()) for s in samples]
    n = len(errs)
    mae = sum(errs) / n
    rmse = math.sqrt(sum(e * e for e in errs) / n)
    med = float(median(errs))
    sorted_errs = sorted(errs)
    p90_idx = min(n - 1, max(0, int(math.ceil(0.90 * n) - 1)))
    p90 = sorted_errs[p90_idx]
    return ETAEvaluationMetrics(
        mae_sec=round(mae, 2),
        rmse_sec=round(rmse, 2),
        median_ae_sec=round(med, 2),
        p90_ae_sec=round(p90, 2),
        sample_count=n,
    )


def evaluate_eta_predictions(
    samples: Sequence[ETAEvaluationSample],
    min_samples: int = 20,
) -> ETAEvaluationReport:
    """Chronologically evaluate ETA predictions; returns INSUFFICIENT_TRAINING_DATA if too few."""
    valid = [s for s in samples if s.prediction_timestamp_utc <= s.actual_arrival_utc]
    if len(valid) < min_samples:
        return ETAEvaluationReport(
            validation_status=ModelValidationStatus.INSUFFICIENT_TRAINING_DATA,
            overall_metrics=None,
            message=(
                f"INSUFFICIENT_TRAINING_DATA: {len(valid)} valid historical AVL samples "
                f"(minimum {min_samples} required)."
            ),
        )

    valid.sort(key=lambda s: s.prediction_timestamp_utc)
    split_idx = max(1, int(len(valid) * 0.70))
    test_samples = valid[split_idx:]
    if not test_samples:
        return ETAEvaluationReport(
            validation_status=ModelValidationStatus.INSUFFICIENT_TRAINING_DATA,
            overall_metrics=None,
            message="INSUFFICIENT_TRAINING_DATA: Empty chronological test partition.",
        )

    by_h: Dict[int, List[ETAEvaluationSample]] = defaultdict(list)
    by_r: Dict[str, List[ETAEvaluationSample]] = defaultdict(list)
    by_p: Dict[str, List[ETAEvaluationSample]] = defaultdict(list)
    for s in test_samples:
        by_h[s.forecast_horizon_minutes].append(s)
        by_r[s.route_id].append(s)
        tf = extract_temporal_features(s.prediction_timestamp_utc)
        by_p["peak" if tf.is_peak_period else "off_peak"].append(s)

    return ETAEvaluationReport(
        validation_status=ModelValidationStatus.VALIDATED,
        overall_metrics=_compute_eta_metrics(test_samples),
        metrics_by_horizon={k: _compute_eta_metrics(v) for k, v in by_h.items()},
        metrics_by_route={k: _compute_eta_metrics(v) for k, v in by_r.items()},
        metrics_by_period={k: _compute_eta_metrics(v) for k, v in by_p.items()},
        message="Chronological ETA evaluation completed.",
    )


class ArrivalTimePredictor:
    """Multi-stop ETA predictor supporting traffic-aware and explicitly labeled static baselines."""

    def __init__(
        self,
        stops_by_id: Optional[Mapping[str, Dict[str, Any]]] = None,
        assumed_static_speed_kmh: float = 18.0,
        freshness_ttl_sec: int = 120,
    ) -> None:
        self.stops_by_id = stops_by_id or {}
        self.assumed_static_speed_kmh = assumed_static_speed_kmh
        self.freshness_ttl_sec = freshness_ttl_sec

    def predict_upcoming_stops(
        self,
        vehicle_record: StoredVehicleRecord,
        traffic_service: Optional[TrafficService] = None,
        max_stops: int = 5,
        now_utc: Optional[datetime] = None,
    ) -> List[StopETA]:
        now = now_utc or datetime.now(timezone.utc)
        pos = vehicle_record.position
        nxt = vehicle_record.next_stop
        assoc = vehicle_record.route_association

        # Gate on fresh telemetry and valid stop progression
        age_sec = (now - pos.observed_at_utc).total_seconds()
        if age_sec > self.freshness_ttl_sec or pos.quality_flag == QualityFlag.STALE:
            return [
                StopETA(
                    vehicle_id=pos.vehicle_id,
                    route_id=assoc.route_id,
                    trip_id=assoc.trip_id,
                    stop_id=nxt.next_stop_id or "UNKNOWN",
                    stop_name=nxt.next_stop_name,
                    predicted_arrival_utc=None,
                    remaining_travel_time_sec=None,
                    prediction_timestamp_utc=now,
                    forecast_horizon_minutes=0,
                    data_source="vehicle_telemetry",
                    data_mode=DataMode.UNAVAILABLE,
                    quality_flag=QualityFlag.STALE,
                    prediction_status=PredictionStatus.UNAVAILABLE,
                    eta_method=ETAMethod.UNAVAILABLE,
                    confidence_note="Uncertainty intervals unavailable.",
                    reason="Vehicle telemetry is stale; ETA cannot be computed reliably.",
                )
            ]

        if not nxt.available or not nxt.upcoming_stop_ids:
            return [
                StopETA(
                    vehicle_id=pos.vehicle_id,
                    route_id=assoc.route_id,
                    trip_id=assoc.trip_id,
                    stop_id="UNKNOWN",
                    stop_name=None,
                    predicted_arrival_utc=None,
                    remaining_travel_time_sec=None,
                    prediction_timestamp_utc=now,
                    forecast_horizon_minutes=0,
                    data_source="gtfs_progression",
                    data_mode=DataMode.UNAVAILABLE,
                    quality_flag=QualityFlag.UNAVAILABLE,
                    prediction_status=PredictionStatus.UNAVAILABLE,
                    eta_method=ETAMethod.UNAVAILABLE,
                    confidence_note="Uncertainty intervals unavailable.",
                    reason=nxt.unavailable_reason or "Route/stop progression unavailable.",
                )
            ]

        # Check fresh traffic observation on matched road segment
        speed_mps = self.assumed_static_speed_kmh / 3.6
        eta_method = ETAMethod.STATIC_ASSUMPTION_BASELINE
        data_source = f"static_assumed_speed_{self.assumed_static_speed_kmh}kmh"
        data_mode = DataMode.FORECAST
        pred_status = PredictionStatus.DEGRADED_FALLBACK
        quality = QualityFlag.VALID

        if traffic_service is not None and vehicle_record.road_match.segment_id:
            seg_obs = traffic_service.get_segment_traffic(
                vehicle_record.road_match.segment_id, now_utc=now
            )
            fresh_obs = [
                r
                for r in seg_obs
                if r.observation.quality_flag == QualityFlag.VALID
                and r.observation.current_speed_kmh > 0.0
            ]
            if fresh_obs:
                speed_mps = fresh_obs[0].observation.current_speed_kmh / 3.6
                eta_method = ETAMethod.TRAFFIC_AWARE
                data_source = fresh_obs[0].observation.source_provider
                pred_status = PredictionStatus.OK

        # Accumulate distance sequentially from vehicle -> stop_1 -> stop_2 -> ...
        etas: List[StopETA] = []
        prev_lat, prev_lon = pos.latitude, pos.longitude
        cum_dist_m = 0.0

        for sid in nxt.upcoming_stop_ids[:max_stops]:
            st = self.stops_by_id.get(sid)
            if st is None:
                continue
            s_lat, s_lon = float(st["lat"]), float(st["lon"])
            cum_dist_m += geodesic_distance_m(prev_lat, prev_lon, s_lat, s_lon)
            prev_lat, prev_lon = s_lat, s_lon

            rem_sec = round(cum_dist_m / max(0.5, speed_mps), 2)
            eta_ts = now + timedelta(seconds=rem_sec)
            horizon_min = max(1, int(math.ceil(rem_sec / 60.0)))

            etas.append(
                StopETA(
                    vehicle_id=pos.vehicle_id,
                    route_id=assoc.route_id,
                    trip_id=assoc.trip_id,
                    stop_id=sid,
                    stop_name=st.get("stop_name"),
                    predicted_arrival_utc=eta_ts,
                    remaining_travel_time_sec=rem_sec,
                    prediction_timestamp_utc=now,
                    forecast_horizon_minutes=horizon_min,
                    data_source=data_source,
                    data_mode=data_mode,
                    quality_flag=quality,
                    prediction_status=pred_status,
                    eta_method=eta_method,
                    confidence_note=(
                        "Traffic-derived point estimate; uncertainty intervals unavailable."
                        if eta_method == ETAMethod.TRAFFIC_AWARE
                        else f"Static speed assumption ({self.assumed_static_speed_kmh} km/h); not a learned or measured ETA."
                    ),
                )
            )

        return etas

