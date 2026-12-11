"""RouteRanker Milestone 4.1 data ingestion foundation and normalization layer."""

from routeranker.ingestion.config import IngestionConfig, IngestionConfigError
from routeranker.ingestion.interfaces import (
    AVLProviderAdapter,
    AdapterResult,
    DisabledAVLAdapter,
    DisabledRidershipAdapter,
    DisabledTrafficAdapter,
    DisabledWeatherAdapter,
    RidershipImportAdapter,
    TrafficProviderAdapter,
    WeatherProviderAdapter,
)
from routeranker.ingestion.schemas import (
    BaseObservation,
    DataMode,
    PassengerDemandObservation,
    PredictionEnvelope,
    PredictionStatus,
    ProviderStatus,
    QualityFlag,
    RoadSegmentObservation,
    TrafficObservation,
    VehiclePosition,
    VehicleTelemetry,
    WeatherObservation,
)
from routeranker.ingestion.service import IngestionBatchResult, IngestionService, RejectedRecord
from routeranker.ingestion.weather_adapter import OpenMeteoWeatherAdapter, OpenWeatherMapWeatherAdapter

__all__ = [
    "AVLProviderAdapter",
    "AdapterResult",
    "BaseObservation",
    "DataMode",
    "DisabledAVLAdapter",
    "DisabledRidershipAdapter",
    "DisabledTrafficAdapter",
    "DisabledWeatherAdapter",
    "IngestionBatchResult",
    "IngestionConfig",
    "IngestionConfigError",
    "IngestionService",
    "OpenMeteoWeatherAdapter",
    "OpenWeatherMapWeatherAdapter",
    "PassengerDemandObservation",
    "PredictionEnvelope",
    "PredictionStatus",
    "ProviderStatus",
    "QualityFlag",
    "RejectedRecord",
    "RidershipImportAdapter",
    "RoadSegmentObservation",
    "TrafficObservation",
    "TrafficProviderAdapter",
    "VehiclePosition",
    "VehicleTelemetry",
    "WeatherObservation",
    "WeatherProviderAdapter",
]

