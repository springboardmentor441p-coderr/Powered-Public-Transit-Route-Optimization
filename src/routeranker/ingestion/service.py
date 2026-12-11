"""Provider-independent ingestion service for validating and normalizing observations."""

from dataclasses import dataclass, field
from typing import Any, Dict, Generic, List, Optional, Sequence, Type, TypeVar, Union

from pydantic import ValidationError

from routeranker.ingestion.interfaces import (
    AVLProviderAdapter,
    AdapterResult,
    DisabledAVLAdapter,
    DisabledTrafficAdapter,
    DisabledWeatherAdapter,
    TrafficProviderAdapter,
    WeatherProviderAdapter,
)
from routeranker.ingestion.schemas import BaseObservation, TrafficObservation, VehiclePosition, WeatherObservation

ObsT = TypeVar("ObsT", bound=BaseObservation)


@dataclass(frozen=True)
class RejectedRecord:
    """Validation failure record preserving index and explicit error reason."""

    index: int
    error: str


@dataclass(frozen=True)
class IngestionBatchResult(Generic[ObsT]):
    """Outcome of validating a batch of incoming observation records."""

    total_received: int
    accepted: List[ObsT] = field(default_factory=list)
    rejected: List[RejectedRecord] = field(default_factory=list)

    @property
    def accepted_count(self) -> int:
        return len(self.accepted)

    @property
    def rejected_count(self) -> int:
        return len(self.rejected)


class IngestionService:
    """Core provider-independent ingestion & validation service (no DB persistence in 4.1)."""

    def __init__(
        self,
        traffic_adapter: Optional[TrafficProviderAdapter] = None,
        avl_adapter: Optional[AVLProviderAdapter] = None,
        weather_adapter: Optional[WeatherProviderAdapter] = None,
    ) -> None:
        self.traffic_adapter: TrafficProviderAdapter = traffic_adapter or DisabledTrafficAdapter()
        self.avl_adapter: AVLProviderAdapter = avl_adapter or DisabledAVLAdapter()
        self.weather_adapter: WeatherProviderAdapter = weather_adapter or DisabledWeatherAdapter()

    def ingest_batch(
        self,
        schema_cls: Type[ObsT],
        records: Sequence[Union[ObsT, Dict[str, Any]]],
    ) -> IngestionBatchResult[ObsT]:
        """Validate a sequence of raw dicts or observation models without fabricating missing fields."""
        accepted: List[ObsT] = []
        rejected: List[RejectedRecord] = []

        for idx, raw in enumerate(records):
            try:
                if isinstance(raw, schema_cls):
                    validated = schema_cls.model_validate(raw.model_dump())
                elif isinstance(raw, dict):
                    validated = schema_cls.model_validate(raw)
                else:
                    raise TypeError(f"Unsupported record type: {type(raw).__name__}")
                accepted.append(validated)
            except (ValidationError, TypeError, ValueError) as exc:
                rejected.append(RejectedRecord(index=idx, error=str(exc)))

        return IngestionBatchResult(
            total_received=len(records),
            accepted=accepted,
            rejected=rejected,
        )

    async def fetch_weather(self, latitude: float, longitude: float) -> AdapterResult[WeatherObservation]:
        return await self.weather_adapter.fetch_current_weather(latitude, longitude)

    async def fetch_traffic(self, latitude: float, longitude: float) -> AdapterResult[TrafficObservation]:
        return await self.traffic_adapter.fetch_traffic(latitude, longitude)

    async def fetch_vehicle_positions(
        self, route_id: Optional[str] = None
    ) -> AdapterResult[VehiclePosition]:
        return await self.avl_adapter.fetch_vehicle_positions(route_id=route_id)

