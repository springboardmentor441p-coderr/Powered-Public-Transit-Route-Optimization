"""Async weather provider adapters for Open-Meteo and OpenWeatherMap."""

from datetime import datetime, timezone
import logging
from typing import Any, Dict, Optional

import httpx
from pydantic import ValidationError

from routeranker.ingestion.interfaces import AdapterResult, WeatherProviderAdapter
from routeranker.ingestion.schemas import (
    DataMode,
    ProviderStatus,
    QualityFlag,
    WeatherObservation,
)

logger = logging.getLogger(__name__)


def _parse_iso_utc(raw: Any) -> datetime:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("Missing or invalid ISO timestamp string.")
    s = raw.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _validate_lat_lon(latitude: float, longitude: float) -> None:
    if not (-90.0 <= latitude <= 90.0) or not (-180.0 <= longitude <= 180.0):
        raise ValueError(f"Invalid WGS84 coordinates: ({latitude}, {longitude}).")


class OpenMeteoWeatherAdapter(WeatherProviderAdapter):
    """Open-Meteo current weather adapter (no API key required for non-commercial use)."""

    provider_name = "open_meteo"

    def __init__(
        self,
        base_url: str = "https://api.open-meteo.com/v1",
        timeout_sec: float = 10.0,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec
        self._client = client

    async def fetch_current_weather(
        self, latitude: float, longitude: float
    ) -> AdapterResult[WeatherObservation]:
        fetched_at = datetime.now(timezone.utc)
        try:
            _validate_lat_lon(latitude, longitude)
        except ValueError as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=str(exc),
            )

        url = f"{self.base_url}/forecast"
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "current": "temperature_2m,precipitation,wind_speed_10m,relative_humidity_2m,weather_code",
            "timezone": "UTC",
        }

        try:
            if self._client is not None:
                resp = await self._client.get(url, params=params, timeout=self.timeout_sec)
            else:
                async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                    resp = await client.get(url, params=params)
            resp.raise_for_status()
            payload: Dict[str, Any] = resp.json()
        except httpx.TimeoutException:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.UNAVAILABLE,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"Open-Meteo request timed out after {self.timeout_sec}s.",
            )
        except httpx.HTTPStatusError as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"Open-Meteo HTTP error: {exc.response.status_code}.",
            )
        except (httpx.RequestError, ValueError) as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"Open-Meteo request/JSON failure: {type(exc).__name__}.",
            )

        current = payload.get("current") if isinstance(payload, dict) else None
        if not isinstance(current, dict):
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message="Open-Meteo response missing 'current' object.",
            )

        try:
            obs = WeatherObservation(
                observed_at_utc=_parse_iso_utc(current.get("time")),
                received_at_utc=fetched_at,
                source_provider=self.provider_name,
                data_mode=DataMode.LIVE,
                quality_flag=QualityFlag.VALID,
                latitude=float(payload.get("latitude", latitude)),
                longitude=float(payload.get("longitude", longitude)),
                temperature_celsius=current["temperature_2m"],
                precipitation_mm=current["precipitation"],
                wind_speed_kmh=current.get("wind_speed_10m"),
                relative_humidity_pct=current.get("relative_humidity_2m"),
                weather_code=current.get("weather_code"),
            )
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"Open-Meteo payload validation error: {exc}",
            )

        return AdapterResult(
            provider_name=self.provider_name,
            status=ProviderStatus.OK,
            data_mode=DataMode.LIVE,
            fetched_at_utc=fetched_at,
            observations=[obs],
        )


class OpenWeatherMapWeatherAdapter(WeatherProviderAdapter):
    """OpenWeatherMap current weather adapter; disabled when API key is absent."""

    provider_name = "openweathermap"

    def __init__(
        self,
        api_key: Optional[str],
        base_url: str = "https://api.openweathermap.org/data/2.5",
        timeout_sec: float = 10.0,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self._api_key = api_key.strip() if api_key and api_key.strip() else None
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec
        self._client = client

    async def fetch_current_weather(
        self, latitude: float, longitude: float
    ) -> AdapterResult[WeatherObservation]:
        fetched_at = datetime.now(timezone.utc)
        if not self._api_key:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.DISABLED,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                observations=[],
                message="OpenWeatherMap is disabled because OPENWEATHER_API_KEY is not set.",
            )

        try:
            _validate_lat_lon(latitude, longitude)
        except ValueError as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=str(exc),
            )

        url = f"{self.base_url}/weather"
        params = {
            "lat": latitude,
            "lon": longitude,
            "appid": self._api_key,
            "units": "metric",
        }

        try:
            if self._client is not None:
                resp = await self._client.get(url, params=params, timeout=self.timeout_sec)
            else:
                async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                    resp = await client.get(url, params=params)
            resp.raise_for_status()
            payload: Dict[str, Any] = resp.json()
        except httpx.TimeoutException:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.UNAVAILABLE,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"OpenWeatherMap request timed out after {self.timeout_sec}s.",
            )
        except httpx.HTTPStatusError as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"OpenWeatherMap HTTP error: {exc.response.status_code}.",
            )
        except (httpx.RequestError, ValueError) as exc:
            # Never include request URL/params in error text to avoid leaking appid
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"OpenWeatherMap request/JSON failure: {type(exc).__name__}.",
            )

        try:
            main = payload["main"]
            dt_epoch = payload["dt"]
            observed_at = datetime.fromtimestamp(float(dt_epoch), tz=timezone.utc)
            rain = payload.get("rain") or {}
            precip_mm = float(rain.get("1h", rain.get("3h", 0.0)))
            wind_mps = (payload.get("wind") or {}).get("speed")
            wind_kmh = float(wind_mps) * 3.6 if wind_mps is not None else None
            weather_list = payload.get("weather") or []
            w_code = weather_list[0].get("id") if weather_list and isinstance(weather_list[0], dict) else None
            coord = payload.get("coord") or {}

            obs = WeatherObservation(
                observed_at_utc=observed_at,
                received_at_utc=fetched_at,
                source_provider=self.provider_name,
                data_mode=DataMode.LIVE,
                quality_flag=QualityFlag.VALID,
                latitude=float(coord.get("lat", latitude)),
                longitude=float(coord.get("lon", longitude)),
                temperature_celsius=main["temp"],
                precipitation_mm=precip_mm,
                wind_speed_kmh=wind_kmh,
                relative_humidity_pct=main.get("humidity"),
                weather_code=w_code,
            )
        except (KeyError, TypeError, ValueError, ValidationError) as exc:
            return AdapterResult(
                provider_name=self.provider_name,
                status=ProviderStatus.ERROR,
                data_mode=DataMode.UNAVAILABLE,
                fetched_at_utc=fetched_at,
                message=f"OpenWeatherMap payload validation error: {exc}",
            )

        return AdapterResult(
            provider_name=self.provider_name,
            status=ProviderStatus.OK,
            data_mode=DataMode.LIVE,
            fetched_at_utc=fetched_at,
            observations=[obs],
        )

