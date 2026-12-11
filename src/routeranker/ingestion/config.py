"""Environment-based configuration for Milestone 4.1 data ingestion."""

from dataclasses import dataclass, field
import os
from typing import Mapping, Optional


class IngestionConfigError(ValueError):
    """Raised when ingestion configuration values are invalid."""


def _mask_secret(value: Optional[str]) -> str:
    if not value:
        return "<unset>"
    return "***REDACTED***"


@dataclass(frozen=True)
class IngestionConfig:
    """Provider configuration loaded safely from environment variables.

    Never logs or exposes raw API keys in repr or error messages.
    """

    traffic_provider: str = "none"
    transit_avl_provider: str = "none"
    weather_provider: str = "none"

    open_meteo_base_url: str = "https://api.open-meteo.com/v1"
    tomtom_traffic_base_url: str = "https://api.tomtom.com/traffic/services/4/flowSegmentData"
    tomtom_traffic_zoom: int = 12
    openweather_api_key: Optional[str] = field(default=None, repr=False)
    tomtom_api_key: Optional[str] = field(default=None, repr=False)
    here_api_key: Optional[str] = field(default=None, repr=False)
    google_maps_api_key: Optional[str] = field(default=None, repr=False)
    mapbox_access_token: Optional[str] = field(default=None, repr=False)
    bmtc_api_key: Optional[str] = field(default=None, repr=False)

    bmtc_gtfs_rt_vehicle_url: Optional[str] = None
    bmtc_gtfs_rt_trip_updates_url: Optional[str] = None
    bmtc_avl_base_url: Optional[str] = None
    bmtc_avl_api_key: Optional[str] = field(default=None, repr=False)

    request_timeout_sec: float = 10.0
    observation_freshness_ttl_sec: int = 300
    avl_request_timeout_sec: float = 10.0
    avl_poll_interval_sec: int = 30
    avl_position_freshness_ttl_sec: int = 120
    avl_history_retention_hours: int = 24

    def __post_init__(self) -> None:
        if self.request_timeout_sec <= 0 or self.request_timeout_sec > 120:
            raise IngestionConfigError("request_timeout_sec must be in (0, 120].")
        if self.observation_freshness_ttl_sec <= 0:
            raise IngestionConfigError("observation_freshness_ttl_sec must be > 0.")
        if not (0 <= self.tomtom_traffic_zoom <= 22):
            raise IngestionConfigError("tomtom_traffic_zoom must be in [0, 22].")

        allowed_traffic = {"none", "tomtom", "here", "google", "mapbox"}
        if self.traffic_provider.lower() not in allowed_traffic:
            raise IngestionConfigError(f"Unsupported traffic_provider: {self.traffic_provider}")

        allowed_avl = {"none", "bmtc_gtfs_rt", "bmtc_avl_api"}
        if self.transit_avl_provider.lower() not in allowed_avl:
            raise IngestionConfigError(f"Unsupported transit_avl_provider: {self.transit_avl_provider}")

        allowed_weather = {"none", "open_meteo", "openweathermap"}
        if self.weather_provider.lower() not in allowed_weather:
            raise IngestionConfigError(f"Unsupported weather_provider: {self.weather_provider}")

    def safe_summary(self) -> dict:
        """Return a log-safe configuration summary with all secrets masked."""
        return {
            "traffic_provider": self.traffic_provider,
            "transit_avl_provider": self.transit_avl_provider,
            "weather_provider": self.weather_provider,
            "open_meteo_base_url": self.open_meteo_base_url,
            "openweather_api_key": _mask_secret(self.openweather_api_key),
            "tomtom_api_key": _mask_secret(self.tomtom_api_key),
            "here_api_key": _mask_secret(self.here_api_key),
            "bmtc_api_key": _mask_secret(self.bmtc_api_key),
            "bmtc_avl_api_key": _mask_secret(self.bmtc_avl_api_key),
            "request_timeout_sec": self.request_timeout_sec,
            "observation_freshness_ttl_sec": self.observation_freshness_ttl_sec,
            "avl_request_timeout_sec": self.avl_request_timeout_sec,
            "avl_poll_interval_sec": self.avl_poll_interval_sec,
            "avl_position_freshness_ttl_sec": self.avl_position_freshness_ttl_sec,
            "avl_history_retention_hours": self.avl_history_retention_hours,
        }

    @classmethod
    def from_env(cls, environ: Optional[Mapping[str, str]] = None) -> "IngestionConfig":
        """Load configuration from OS environment or an explicit mapping."""
        env = environ if environ is not None else os.environ

        def _get(key: str) -> Optional[str]:
            val = env.get(key)
            if val is None:
                return None
            stripped = val.strip()
            return stripped if stripped else None

        timeout_raw = _get("WEATHER_REQUEST_TIMEOUT_SEC") or "10.0"
        ttl_raw = _get("OBSERVATION_FRESHNESS_TTL_SEC") or "300"
        try:
            timeout_sec = float(timeout_raw)
        except ValueError as exc:
            raise IngestionConfigError("WEATHER_REQUEST_TIMEOUT_SEC must be a valid float.") from exc
        try:
            ttl_sec = int(ttl_raw)
        except ValueError as exc:
            raise IngestionConfigError("OBSERVATION_FRESHNESS_TTL_SEC must be a valid integer.") from exc

        zoom_raw = _get("TOMTOM_TRAFFIC_ZOOM") or "12"
        try:
            tomtom_zoom = int(zoom_raw)
        except ValueError as exc:
            raise IngestionConfigError("TOMTOM_TRAFFIC_ZOOM must be a valid integer.") from exc

        return cls(
            traffic_provider=(_get("TRAFFIC_PROVIDER") or "none").lower(),
            transit_avl_provider=(_get("TRANSIT_AVL_PROVIDER") or "none").lower(),
            weather_provider=(_get("WEATHER_PROVIDER") or "none").lower(),
            open_meteo_base_url=_get("OPEN_METEO_BASE_URL") or "https://api.open-meteo.com/v1",
            tomtom_traffic_base_url=(
                _get("TOMTOM_TRAFFIC_BASE_URL")
                or "https://api.tomtom.com/traffic/services/4/flowSegmentData"
            ),
            tomtom_traffic_zoom=tomtom_zoom,
            openweather_api_key=_get("OPENWEATHER_API_KEY"),
            tomtom_api_key=_get("TOMTOM_API_KEY"),
            here_api_key=_get("HERE_API_KEY"),
            google_maps_api_key=_get("GOOGLE_MAPS_API_KEY"),
            mapbox_access_token=_get("MAPBOX_ACCESS_TOKEN"),
            bmtc_api_key=_get("BMTC_API_KEY"),
            bmtc_gtfs_rt_vehicle_url=_get("BMTC_GTFS_RT_VEHICLE_URL"),
            bmtc_gtfs_rt_trip_updates_url=_get("BMTC_GTFS_RT_TRIP_UPDATES_URL"),
            bmtc_avl_base_url=_get("BMTC_AVL_BASE_URL"),
            bmtc_avl_api_key=_get("BMTC_AVL_API_KEY"),
            request_timeout_sec=timeout_sec,
            observation_freshness_ttl_sec=ttl_sec,
            avl_request_timeout_sec=float(_get("AVL_REQUEST_TIMEOUT_SEC") or "10.0"),
            avl_poll_interval_sec=int(_get("AVL_POLL_INTERVAL_SEC") or "30"),
            avl_position_freshness_ttl_sec=int(_get("AVL_POSITION_FRESHNESS_TTL_SEC") or "120"),
            avl_history_retention_hours=int(_get("AVL_HISTORY_RETENTION_HOURS") or "24"),
        )

