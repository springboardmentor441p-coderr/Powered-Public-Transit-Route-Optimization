"""Storage abstraction and in-memory development store for demand observations & forecasts."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional

from routeranker.demand.history.importer import HistoricalDemandRecord
from routeranker.ingestion.schemas import DataMode, QualityFlag


@dataclass(frozen=True)
class DemandForecastRecord:
    """Persisted passenger-demand forecast record with provenance & target separation."""

    forecast_id: str
    route_id: str
    stop_id: Optional[str]
    target_field: str
    forecast_horizon_minutes: int
    predicted_value: Optional[float]
    model_version: str
    dataset_fingerprint: str
    data_source: str
    data_mode: DataMode
    quality_flag: QualityFlag
    prediction_timestamp_utc: datetime
    created_at_utc: datetime
    training_period_utc: Optional[str] = None
    confidence_note: str = "Uncertainty estimation unavailable."


class DemandForecastStore(ABC):
    """Database-agnostic interface for historical demand and forecast storage."""

    @abstractmethod
    def save_historical(self, records: List[HistoricalDemandRecord]) -> int:
        """Store validated historical demand records."""

    @abstractmethod
    def save_forecast(self, forecast: DemandForecastRecord) -> DemandForecastRecord:
        """Store a generated demand forecast record."""

    @abstractmethod
    def list_forecasts(
        self,
        route_id: Optional[str] = None,
        stop_id: Optional[str] = None,
        target_field: Optional[str] = None,
    ) -> List[DemandForecastRecord]:
        """List stored forecasts newest-first."""


class InMemoryDemandStore(DemandForecastStore):
    """Zero-dependency development/testing store (production targets PostgreSQL/TimescaleDB)."""

    def __init__(self) -> None:
        self._historical: List[HistoricalDemandRecord] = []
        self._forecasts: List[DemandForecastRecord] = []

    def save_historical(self, records: List[HistoricalDemandRecord]) -> int:
        self._historical = list(records)
        return len(self._historical)

    def save_forecast(self, forecast: DemandForecastRecord) -> DemandForecastRecord:
        self._forecasts.append(forecast)
        return forecast

    def list_forecasts(
        self,
        route_id: Optional[str] = None,
        stop_id: Optional[str] = None,
        target_field: Optional[str] = None,
    ) -> List[DemandForecastRecord]:
        items = list(reversed(self._forecasts))
        if route_id is not None:
            items = [f for f in items if f.route_id == route_id]
        if stop_id is not None:
            items = [f for f in items if f.stop_id == stop_id]
        if target_field is not None:
            items = [f for f in items if f.target_field == target_field]
        return items

