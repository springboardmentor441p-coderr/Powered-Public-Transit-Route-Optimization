"""Road-segment travel-time prediction with consistent SI/metric units (Milestone 4.3)."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from routeranker.ingestion.schemas import DataMode, PredictionStatus, QualityFlag


@dataclass(frozen=True)
class TravelTimePrediction:
    """Estimated road-segment traversal time (`Travel Time = Segment Length / Predicted Speed`)."""

    segment_id: str
    segment_length_m: Optional[float]
    predicted_speed_kmh: Optional[float]
    predicted_speed_mps: Optional[float]
    predicted_travel_time_sec: Optional[float]
    forecast_horizon_minutes: int
    prediction_timestamp_utc: datetime
    model_version: str
    data_source: str
    data_mode: DataMode
    training_period_utc: Optional[str]
    prediction_status: PredictionStatus
    confidence_note: str
    data_freshness_sec: Optional[int]
    quality_flag: QualityFlag
    reason: Optional[str] = None


class TravelTimePredictor:
    """Computes road-segment travel time in seconds from predicted speed in m/s."""

    def __init__(self, freshness_ttl_sec: int = 300) -> None:
        self.freshness_ttl_sec = freshness_ttl_sec

    def estimate(
        self,
        segment_id: str,
        segment_length_m: Optional[float],
        predicted_speed_kmh: Optional[float],
        forecast_horizon_minutes: int,
        model_version: str,
        data_source: str,
        observed_at_utc: Optional[datetime] = None,
        training_period_utc: Optional[str] = None,
        supported_horizons: tuple[int, ...] = (15, 30, 60),
        now_utc: Optional[datetime] = None,
    ) -> TravelTimePrediction:
        now = now_utc or datetime.now(timezone.utc)

        if forecast_horizon_minutes not in supported_horizons:
            return TravelTimePrediction(
                segment_id=segment_id,
                segment_length_m=segment_length_m,
                predicted_speed_kmh=None,
                predicted_speed_mps=None,
                predicted_travel_time_sec=None,
                forecast_horizon_minutes=forecast_horizon_minutes,
                prediction_timestamp_utc=now,
                model_version=model_version,
                data_source=data_source,
                data_mode=DataMode.UNAVAILABLE,
                training_period_utc=training_period_utc,
                prediction_status=PredictionStatus.UNAVAILABLE,
                confidence_note="Uncertainty estimation unavailable.",
                data_freshness_sec=None,
                quality_flag=QualityFlag.UNAVAILABLE,
                reason=f"Unsupported forecast horizon: {forecast_horizon_minutes} min.",
            )

        if segment_length_m is None or segment_length_m <= 0.0:
            return TravelTimePrediction(
                segment_id=segment_id,
                segment_length_m=segment_length_m,
                predicted_speed_kmh=None,
                predicted_speed_mps=None,
                predicted_travel_time_sec=None,
                forecast_horizon_minutes=forecast_horizon_minutes,
                prediction_timestamp_utc=now,
                model_version=model_version,
                data_source=data_source,
                data_mode=DataMode.UNAVAILABLE,
                training_period_utc=training_period_utc,
                prediction_status=PredictionStatus.UNAVAILABLE,
                confidence_note="Uncertainty estimation unavailable.",
                data_freshness_sec=None,
                quality_flag=QualityFlag.INVALID,
                reason="Invalid or missing segment_length_m (> 0 required).",
            )

        if predicted_speed_kmh is None or predicted_speed_kmh <= 0.0:
            return TravelTimePrediction(
                segment_id=segment_id,
                segment_length_m=segment_length_m,
                predicted_speed_kmh=predicted_speed_kmh,
                predicted_speed_mps=None,
                predicted_travel_time_sec=None,
                forecast_horizon_minutes=forecast_horizon_minutes,
                prediction_timestamp_utc=now,
                model_version=model_version,
                data_source=data_source,
                data_mode=DataMode.UNAVAILABLE,
                training_period_utc=training_period_utc,
                prediction_status=PredictionStatus.UNAVAILABLE,
                confidence_note="Uncertainty estimation unavailable.",
                data_freshness_sec=None,
                quality_flag=QualityFlag.UNAVAILABLE,
                reason="Missing or non-positive predicted speed; travel time cannot be computed.",
            )

        freshness_sec: Optional[int] = None
        quality = QualityFlag.VALID
        pred_status = PredictionStatus.OK
        if observed_at_utc is not None:
            freshness_sec = max(0, int((now - observed_at_utc).total_seconds()))
            if freshness_sec > self.freshness_ttl_sec:
                quality = QualityFlag.STALE
                pred_status = PredictionStatus.DEGRADED_FALLBACK

        speed_mps = predicted_speed_kmh / 3.6
        travel_time_sec = segment_length_m / speed_mps

        return TravelTimePrediction(
            segment_id=segment_id,
            segment_length_m=round(segment_length_m, 2),
            predicted_speed_kmh=round(predicted_speed_kmh, 4),
            predicted_speed_mps=round(speed_mps, 4),
            predicted_travel_time_sec=round(travel_time_sec, 2),
            forecast_horizon_minutes=forecast_horizon_minutes,
            prediction_timestamp_utc=now,
            model_version=model_version,
            data_source=data_source,
            data_mode=DataMode.FORECAST,
            training_period_utc=training_period_utc,
            prediction_status=pred_status,
            confidence_note="Point estimate only; calibrated prediction intervals require historical validation.",
            data_freshness_sec=freshness_sec,
            quality_flag=quality,
        )

