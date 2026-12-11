"""Normalized Pydantic v2 data schemas for RouteRanker ingestion & predictions (Milestone 4.1)."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class DataMode(str, Enum):
    """Explicit provenance mode distinguishing live, historical, forecast, simulated, and unavailable data."""

    LIVE = "LIVE"
    HISTORICAL = "HISTORICAL"
    FORECAST = "FORECAST"
    SIMULATED_NOT_LIVE = "SIMULATED_NOT_LIVE"
    UNAVAILABLE = "UNAVAILABLE"


class QualityFlag(str, Enum):
    """Record-level data quality classification."""

    VALID = "VALID"
    INCOMPLETE = "INCOMPLETE"
    STALE = "STALE"
    INVALID = "INVALID"
    UNAVAILABLE = "UNAVAILABLE"


class ProviderStatus(str, Enum):
    """Adapter execution outcome status."""

    OK = "OK"
    DISABLED = "DISABLED"
    UNAVAILABLE = "UNAVAILABLE"
    ERROR = "ERROR"


class PredictionStatus(str, Enum):
    """Reliability status for model prediction envelopes."""

    OK = "OK"
    DEGRADED_FALLBACK = "DEGRADED_FALLBACK"
    UNAVAILABLE = "UNAVAILABLE"


def ensure_utc_datetime(value: datetime) -> datetime:
    """Validate that a datetime is timezone-aware and normalize it to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Timestamp must be timezone-aware (include UTC offset or 'Z').")
    return value.astimezone(timezone.utc)


class BaseObservation(BaseModel):
    """Common provenance and validation contract for all ingested observations."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    observed_at_utc: datetime
    received_at_utc: Optional[datetime] = None
    source_provider: str = Field(..., min_length=1, max_length=128)
    data_mode: DataMode
    quality_flag: QualityFlag = QualityFlag.VALID
    source_record_id: Optional[str] = Field(default=None, min_length=1, max_length=128)

    @field_validator("observed_at_utc")
    @classmethod
    def _validate_observed_at_utc(cls, v: datetime) -> datetime:
        return ensure_utc_datetime(v)

    @field_validator("received_at_utc")
    @classmethod
    def _validate_received_at_utc(cls, v: Optional[datetime]) -> Optional[datetime]:
        return ensure_utc_datetime(v) if v is not None else None


class TrafficObservation(BaseObservation):
    """Point-referenced traffic speed and congestion observation (WGS84, km/h, seconds)."""

    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    current_speed_kmh: float = Field(..., ge=0.0, le=200.0)
    free_flow_speed_kmh: Optional[float] = Field(default=None, gt=0.0, le=200.0)
    current_travel_time_sec: Optional[float] = Field(default=None, gt=0.0)
    free_flow_travel_time_sec: Optional[float] = Field(default=None, gt=0.0)
    congestion_ratio: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    confidence_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    road_closure: Optional[bool] = None
    segment_coordinates: Optional[List[List[float]]] = None


class RoadSegmentObservation(BaseObservation):
    """Directed road-segment traffic observation (metres, km/h, seconds)."""

    osm_way_id: int = Field(..., gt=0)
    from_node_id: Optional[int] = Field(default=None, gt=0)
    to_node_id: Optional[int] = Field(default=None, gt=0)
    segment_length_m: float = Field(..., gt=0.0)
    current_speed_kmh: float = Field(..., ge=0.0, le=200.0)
    free_flow_speed_kmh: Optional[float] = Field(default=None, gt=0.0, le=200.0)
    travel_time_sec: Optional[float] = Field(default=None, gt=0.0)


class VehiclePosition(BaseObservation):
    """Transit vehicle GPS position observation (WGS84, metres/second, degrees)."""

    vehicle_id: str = Field(..., min_length=1, max_length=64)
    route_id: Optional[str] = Field(default=None, min_length=1, max_length=64)
    trip_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    direction_id: Optional[int] = Field(default=None, ge=0, le=1)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    bearing_deg: Optional[float] = Field(default=None, ge=0.0, le=360.0)
    speed_mps: Optional[float] = Field(default=None, ge=0.0, le=55.0)
    occupancy_status: Optional[str] = Field(default=None, min_length=1, max_length=64)
    gps_accuracy_m: Optional[float] = Field(default=None, ge=0.0)
    provider_timestamp_utc: Optional[datetime] = None

    @field_validator("provider_timestamp_utc")
    @classmethod
    def _validate_provider_ts(cls, v: Optional[datetime]) -> Optional[datetime]:
        return ensure_utc_datetime(v) if v is not None else None


class VehicleTelemetry(BaseObservation):
    """Extended transit vehicle telemetry (WGS84, km/h, km)."""

    vehicle_id: str = Field(..., min_length=1, max_length=64)
    route_id: Optional[str] = Field(default=None, min_length=1, max_length=64)
    trip_id: Optional[str] = Field(default=None, min_length=1, max_length=128)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    speed_kmh: Optional[float] = Field(default=None, ge=0.0, le=200.0)
    odometer_km: Optional[float] = Field(default=None, ge=0.0)
    occupancy_status: Optional[str] = Field(default=None, min_length=1, max_length=64)


class PassengerDemandObservation(BaseObservation):
    """Stop- or route-level passenger boarding/alighting observation (counts)."""

    route_id: str = Field(..., min_length=1, max_length=64)
    stop_id: str = Field(..., min_length=1, max_length=64)
    time_bucket_minutes: int = Field(..., ge=1, le=1440)
    boarding_count: int = Field(..., ge=0)
    alighting_count: int = Field(..., ge=0)
    onboard_load: Optional[int] = Field(default=None, ge=0)


class WeatherObservation(BaseObservation):
    """Normalized weather observation (WGS84, Celsius, millimetres, km/h, %)."""

    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    temperature_celsius: float = Field(..., ge=-50.0, le=65.0)
    precipitation_mm: float = Field(..., ge=0.0, le=1000.0)
    wind_speed_kmh: Optional[float] = Field(default=None, ge=0.0, le=400.0)
    relative_humidity_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    weather_code: Optional[int] = None


class PredictionEnvelope(BaseModel):
    """Standard reliability and provenance wrapper for future predictive outputs."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, protected_namespaces=())

    prediction_timestamp_utc: datetime
    forecast_horizon_minutes: int = Field(..., ge=0, le=10080)
    data_source: str = Field(..., min_length=1, max_length=128)
    model_version: str = Field(..., min_length=1, max_length=64)
    confidence_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    data_freshness_sec: Optional[int] = Field(default=None, ge=0)
    data_mode: DataMode
    prediction_status: PredictionStatus
    payload: Optional[Dict[str, Any]] = None

    @field_validator("prediction_timestamp_utc")
    @classmethod
    def _validate_prediction_ts(cls, v: datetime) -> datetime:
        return ensure_utc_datetime(v)

    @model_validator(mode="after")
    def _check_unavailable_consistency(self) -> "PredictionEnvelope":
        if self.prediction_status == PredictionStatus.UNAVAILABLE and self.data_mode != DataMode.UNAVAILABLE:
            raise ValueError("UNAVAILABLE prediction_status must use data_mode=UNAVAILABLE.")
        return self

