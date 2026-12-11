"""Provider-independent adapter interfaces and disabled default implementations."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Generic, List, Optional, TypeVar

from routeranker.ingestion.schemas import (
    DataMode,
    PassengerDemandObservation,
    ProviderStatus,
    TrafficObservation,
    VehiclePosition,
    WeatherObservation,
)

T = TypeVar("T")


@dataclass(frozen=True)
class AdapterResult(Generic[T]):
    """Predictable response contract returned by every ingestion adapter."""

    provider_name: str
    status: ProviderStatus
    data_mode: DataMode
    fetched_at_utc: datetime
    observations: List[T] = field(default_factory=list)
    message: Optional[str] = None


class TrafficProviderAdapter(ABC):
    """Interface for live or historical traffic speed/congestion providers."""

    provider_name: str = "traffic_provider"

    @abstractmethod
    async def fetch_traffic(self, latitude: float, longitude: float) -> AdapterResult[TrafficObservation]:
        """Fetch traffic observations near a WGS84 coordinate."""


class AVLProviderAdapter(ABC):
    """Interface for transit vehicle GPS/AVL providers (e.g., GTFS-RT)."""

    provider_name: str = "avl_provider"

    @abstractmethod
    async def fetch_vehicle_positions(
        self, route_id: Optional[str] = None
    ) -> AdapterResult[VehiclePosition]:
        """Fetch current transit vehicle positions."""


class RidershipImportAdapter(ABC):
    """Interface for importing historical ridership / ETM / APC records."""

    provider_name: str = "ridership_importer"

    @abstractmethod
    def load_observations(self, source_path: str) -> AdapterResult[PassengerDemandObservation]:
        """Load passenger demand observations from a verified source."""


class WeatherProviderAdapter(ABC):
    """Interface for current or forecast weather providers."""

    provider_name: str = "weather_provider"

    @abstractmethod
    async def fetch_current_weather(
        self, latitude: float, longitude: float
    ) -> AdapterResult[WeatherObservation]:
        """Fetch normalized current weather for a WGS84 coordinate."""


class DisabledTrafficAdapter(TrafficProviderAdapter):
    """Default adapter when no traffic provider is configured; never fabricates data."""

    provider_name = "disabled_traffic"

    async def fetch_traffic(self, latitude: float, longitude: float) -> AdapterResult[TrafficObservation]:
        return AdapterResult(
            provider_name=self.provider_name,
            status=ProviderStatus.DISABLED,
            data_mode=DataMode.UNAVAILABLE,
            fetched_at_utc=datetime.now(timezone.utc),
            observations=[],
            message="Traffic provider is disabled or unconfigured.",
        )


class DisabledAVLAdapter(AVLProviderAdapter):
    """Default adapter when no BMTC AVL/GTFS-RT feed is configured; never fabricates data."""

    provider_name = "disabled_avl"

    async def fetch_vehicle_positions(
        self, route_id: Optional[str] = None
    ) -> AdapterResult[VehiclePosition]:
        return AdapterResult(
            provider_name=self.provider_name,
            status=ProviderStatus.DISABLED,
            data_mode=DataMode.UNAVAILABLE,
            fetched_at_utc=datetime.now(timezone.utc),
            observations=[],
            message="BMTC AVL/GPS provider is disabled or unauthorized.",
        )


class DisabledRidershipAdapter(RidershipImportAdapter):
    """Default adapter when no ridership dataset is configured; never fabricates data."""

    provider_name = "disabled_ridership"

    def load_observations(self, source_path: str) -> AdapterResult[PassengerDemandObservation]:
        return AdapterResult(
            provider_name=self.provider_name,
            status=ProviderStatus.DISABLED,
            data_mode=DataMode.UNAVAILABLE,
            fetched_at_utc=datetime.now(timezone.utc),
            observations=[],
            message="Passenger demand / ETM / APC data source is disabled or unavailable.",
        )


class DisabledWeatherAdapter(WeatherProviderAdapter):
    """Default adapter when no weather provider is configured; never fabricates data."""

    provider_name = "disabled_weather"

    async def fetch_current_weather(
        self, latitude: float, longitude: float
    ) -> AdapterResult[WeatherObservation]:
        return AdapterResult(
            provider_name=self.provider_name,
            status=ProviderStatus.DISABLED,
            data_mode=DataMode.UNAVAILABLE,
            fetched_at_utc=datetime.now(timezone.utc),
            observations=[],
            message="Weather provider is disabled or missing credentials.",
        )

