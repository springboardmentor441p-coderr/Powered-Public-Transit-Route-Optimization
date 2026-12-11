"""Unit tests for Milestone 4.1 data ingestion foundation, weather adapters, and temporal features."""

import asyncio
from datetime import date, datetime, timezone
import json

import httpx
import pytest
from pydantic import ValidationError

from routeranker.features import HolidayStatus, TemporalConfig, extract_temporal_features
from routeranker.ingestion import (
    DataMode,
    DisabledAVLAdapter,
    DisabledRidershipAdapter,
    DisabledTrafficAdapter,
    DisabledWeatherAdapter,
    IngestionConfig,
    IngestionConfigError,
    IngestionService,
    OpenMeteoWeatherAdapter,
    OpenWeatherMapWeatherAdapter,
    PassengerDemandObservation,
    PredictionEnvelope,
    PredictionStatus,
    ProviderStatus,
    QualityFlag,
    RoadSegmentObservation,
    TrafficObservation,
    VehiclePosition,
    WeatherObservation,
)


# ---------------------------------------------------------------------------
# 1. Schema & Validation Tests
# ---------------------------------------------------------------------------


def test_valid_observations_and_utc_normalization():
    ts_ist = "2026-12-05T10:30:00+05:30"
    traffic = TrafficObservation(
        observed_at_utc=ts_ist,
        source_provider="tomtom_flow_v4",
        data_mode=DataMode.LIVE,
        quality_flag=QualityFlag.VALID,
        latitude=12.9716,
        longitude=77.5946,
        current_speed_kmh=24.5,
        free_flow_speed_kmh=45.0,
        congestion_ratio=0.45,
        confidence_score=0.92,
    )
    assert traffic.observed_at_utc.tzinfo == timezone.utc
    assert traffic.observed_at_utc.hour == 5

    seg = RoadSegmentObservation(
        observed_at_utc="2026-12-05T05:00:00Z",
        source_provider="here_flow_v7",
        data_mode=DataMode.HISTORICAL,
        osm_way_id=123456,
        segment_length_m=320.0,
        current_speed_kmh=18.0,
        travel_time_sec=64.0,
    )
    assert seg.osm_way_id == 123456

    veh = VehiclePosition(
        observed_at_utc="2026-12-05T05:00:00Z",
        source_provider="bmtc_gtfs_rt",
        data_mode=DataMode.LIVE,
        vehicle_id="KA01F1234",
        route_id="1030",
        latitude=12.9716,
        longitude=77.5946,
        bearing_deg=180.0,
        speed_mps=8.5,
    )
    assert veh.vehicle_id == "KA01F1234"

    demand = PassengerDemandObservation(
        observed_at_utc="2026-12-05T05:00:00Z",
        source_provider="bmtc_etm",
        data_mode=DataMode.HISTORICAL,
        route_id="1030",
        stop_id="20623",
        time_bucket_minutes=60,
        boarding_count=42,
        alighting_count=18,
        onboard_load=35,
    )
    assert demand.boarding_count == 42


def test_invalid_coordinates_and_naive_timestamps_rejected():
    with pytest.raises(ValidationError):
        TrafficObservation(
            observed_at_utc="2026-12-05T05:00:00Z",
            source_provider="test",
            data_mode=DataMode.LIVE,
            latitude=95.0,  # invalid > 90
            longitude=77.5,
            current_speed_kmh=20.0,
        )

    with pytest.raises(ValidationError):
        TrafficObservation(
            observed_at_utc=datetime(2026, 12, 5, 5, 0, 0),  # naive timestamp
            source_provider="test",
            data_mode=DataMode.LIVE,
            latitude=12.97,
            longitude=77.59,
            current_speed_kmh=20.0,
        )


def test_missing_metadata_ambiguous_fields_and_negative_values_rejected():
    with pytest.raises(ValidationError):
        WeatherObservation(
            observed_at_utc="2026-12-05T05:00:00Z",
            source_provider="",  # empty provider
            data_mode=DataMode.LIVE,
            latitude=12.97,
            longitude=77.59,
            temperature_celsius=24.0,
            precipitation_mm=0.0,
        )

    with pytest.raises(ValidationError):
        TrafficObservation(
            observed_at_utc="2026-12-05T05:00:00Z",
            source_provider="test",
            data_mode=DataMode.LIVE,
            latitude=12.97,
            longitude=77.59,
            current_speed_kmh=-5.0,  # negative prohibited
        )

    with pytest.raises(ValidationError):
        PassengerDemandObservation(
            observed_at_utc="2026-12-05T05:00:00Z",
            source_provider="bmtc_etm",
            data_mode=DataMode.HISTORICAL,
            route_id="1030",
            stop_id="20623",
            time_bucket_minutes=60,
            boarding_count=-1,  # negative prohibited
            alighting_count=0,
        )

    with pytest.raises(ValidationError):
        # Extra ambiguous field rejected by extra='forbid'
        TrafficObservation(
            observed_at_utc="2026-12-05T05:00:00Z",
            source_provider="test",
            data_mode=DataMode.LIVE,
            latitude=12.97,
            longitude=77.59,
            current_speed_kmh=20.0,
            speed=20.0,  # type: ignore[call-arg]
        )


def test_prediction_envelope_validation():
    env = PredictionEnvelope(
        prediction_timestamp_utc="2026-12-05T05:00:00Z",
        forecast_horizon_minutes=30,
        data_source="unavailable",
        model_version="baseline-v0",
        data_mode=DataMode.UNAVAILABLE,
        prediction_status=PredictionStatus.UNAVAILABLE,
    )
    assert env.prediction_status == PredictionStatus.UNAVAILABLE

    with pytest.raises(ValidationError):
        PredictionEnvelope(
            prediction_timestamp_utc="2026-12-05T05:00:00Z",
            forecast_horizon_minutes=30,
            data_source="test",
            model_version="v1",
            data_mode=DataMode.LIVE,  # inconsistent with UNAVAILABLE
            prediction_status=PredictionStatus.UNAVAILABLE,
        )


# ---------------------------------------------------------------------------
# 2. Config & Disabled Adapter Tests
# ---------------------------------------------------------------------------


def test_ingestion_config_masks_secrets_and_validates():
    cfg = IngestionConfig.from_env(
        {
            "WEATHER_PROVIDER": "openweathermap",
            "OPENWEATHER_API_KEY": "super-secret-key-123",
            "WEATHER_REQUEST_TIMEOUT_SEC": "8.5",
        }
    )
    assert "super-secret-key-123" not in repr(cfg)
    summary = cfg.safe_summary()
    assert summary["openweather_api_key"] == "***REDACTED***"
    assert summary["request_timeout_sec"] == 8.5

    with pytest.raises(IngestionConfigError):
        IngestionConfig.from_env({"WEATHER_PROVIDER": "unknown_provider"})

    with pytest.raises(IngestionConfigError):
        IngestionConfig.from_env({"WEATHER_REQUEST_TIMEOUT_SEC": "-1"})


def test_disabled_adapters_return_unavailable_without_fabricating():
    t_res = asyncio.run(DisabledTrafficAdapter().fetch_traffic(12.9716, 77.5946))
    a_res = asyncio.run(DisabledAVLAdapter().fetch_vehicle_positions())
    r_res = DisabledRidershipAdapter().load_observations("missing.csv")
    w_res = asyncio.run(DisabledWeatherAdapter().fetch_current_weather(12.9716, 77.5946))

    for res in (t_res, a_res, r_res, w_res):
        assert res.status == ProviderStatus.DISABLED
        assert res.data_mode == DataMode.UNAVAILABLE
        assert res.observations == []


# ---------------------------------------------------------------------------
# 3. Mocked Weather Adapter Tests (Open-Meteo & OpenWeatherMap)
# ---------------------------------------------------------------------------


def test_open_meteo_valid_response():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "latitude": 12.97,
                "longitude": 77.59,
                "current": {
                    "time": "2026-12-05T13:30",
                    "temperature_2m": 25.4,
                    "precipitation": 0.2,
                    "wind_speed_10m": 11.5,
                    "relative_humidity_2m": 62.0,
                    "weather_code": 2,
                },
            },
        )

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenMeteoWeatherAdapter(client=client)
            return await adapter.fetch_current_weather(12.9716, 77.5946)

    res = asyncio.run(_run())
    assert res.status == ProviderStatus.OK
    assert res.data_mode == DataMode.LIVE
    assert len(res.observations) == 1
    obs = res.observations[0]
    assert obs.source_provider == "open_meteo"
    assert obs.temperature_celsius == 25.4
    assert obs.precipitation_mm == 0.2
    assert obs.observed_at_utc.tzinfo == timezone.utc


def test_open_meteo_error_timeout_and_malformed_responses():
    def err_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="Service Unavailable")

    def timeout_handler(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    def malformed_json_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"{not-valid-json")

    def missing_fields_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"current": {"time": "2026-12-05T13:30"}})

    async def _call(handler):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await OpenMeteoWeatherAdapter(client=client).fetch_current_weather(12.97, 77.59)

    assert asyncio.run(_call(err_handler)).status == ProviderStatus.ERROR
    assert asyncio.run(_call(timeout_handler)).status == ProviderStatus.UNAVAILABLE
    assert asyncio.run(_call(malformed_json_handler)).status == ProviderStatus.ERROR
    assert asyncio.run(_call(missing_fields_handler)).status == ProviderStatus.ERROR


def test_openweathermap_missing_key_and_valid_response():
    # Missing API key -> DISABLED without HTTP call
    disabled_res = asyncio.run(
        OpenWeatherMapWeatherAdapter(api_key=None).fetch_current_weather(12.9716, 77.5946)
    )
    assert disabled_res.status == ProviderStatus.DISABLED
    assert disabled_res.data_mode == DataMode.UNAVAILABLE

    def owm_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("units") == "metric"
        return httpx.Response(
            200,
            json={
                "coord": {"lon": 77.5946, "lat": 12.9716},
                "dt": 1796477400,
                "main": {"temp": 26.1, "humidity": 58},
                "wind": {"speed": 3.0},  # 10.8 km/h
                "rain": {"1h": 1.4},
                "weather": [{"id": 500}],
            },
        )

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(owm_handler)) as client:
            adapter = OpenWeatherMapWeatherAdapter(api_key="dummy-test-key", client=client)
            return await adapter.fetch_current_weather(12.9716, 77.5946)

    res = asyncio.run(_run())
    assert res.status == ProviderStatus.OK
    assert len(res.observations) == 1
    obs = res.observations[0]
    assert obs.source_provider == "openweathermap"
    assert obs.temperature_celsius == 26.1
    assert obs.precipitation_mm == 1.4
    assert obs.wind_speed_kmh == pytest.approx(10.8)


# ---------------------------------------------------------------------------
# 4. Temporal Feature Tests (Asia/Kolkata & Karnataka Holidays)
# ---------------------------------------------------------------------------


def test_temporal_timezone_peaks_and_boundaries():
    # 2026-12-04 03:30 UTC == 09:00 IST (Friday morning peak)
    morning = extract_temporal_features(datetime(2026, 12, 4, 3, 30, tzinfo=timezone.utc))
    assert morning.hour_of_day == 9
    assert morning.day_of_week == 4  # Friday
    assert morning.is_weekend is False
    assert morning.is_morning_peak is True
    assert morning.is_evening_peak is False
    assert morning.is_peak_period is True

    # 2026-12-05 13:00 UTC == 18:30 IST (Saturday evening peak + weekend)
    evening_wknd = extract_temporal_features(datetime(2026, 12, 5, 13, 0, tzinfo=timezone.utc))
    assert evening_wknd.hour_of_day == 18
    assert evening_wknd.is_weekend is True
    assert evening_wknd.is_evening_peak is True

    # UTC/local date boundary & year boundary:
    # 2025-12-31 19:00 UTC == 2026-01-01 00:30 IST
    year_boundary = extract_temporal_features(datetime(2025, 12, 31, 19, 0, tzinfo=timezone.utc))
    assert year_boundary.local_date == date(2026, 1, 1)
    assert year_boundary.hour_of_day == 0
    assert year_boundary.is_peak_period is False


def test_temporal_holiday_known_and_unknown():
    cal = {date(2026, 11, 1): "Karnataka Rajyotsava"}
    hol = extract_temporal_features(
        datetime(2026, 11, 1, 4, 0, tzinfo=timezone.utc),
        holiday_calendar=cal,
    )
    assert hol.is_karnataka_public_holiday is True
    assert hol.holiday_status == HolidayStatus.HOLIDAY
    assert hol.holiday_name == "Karnataka Rajyotsava"

    non_hol = extract_temporal_features(
        datetime(2026, 11, 2, 4, 0, tzinfo=timezone.utc),
        holiday_calendar=cal,
    )
    assert non_hol.is_karnataka_public_holiday is False
    assert non_hol.holiday_status == HolidayStatus.NON_HOLIDAY

    # When no calendar/library is available, must return UNKNOWN (never False)
    unk = extract_temporal_features(
        datetime(2026, 11, 2, 4, 0, tzinfo=timezone.utc),
        holiday_calendar=None,
        use_holidays_library=False,
    )
    assert unk.is_karnataka_public_holiday is None
    assert unk.holiday_status == HolidayStatus.UNKNOWN


# ---------------------------------------------------------------------------
# 5. Ingestion Service Tests
# ---------------------------------------------------------------------------


def test_ingestion_service_mixed_batch_and_unavailable_providers():
    svc = IngestionService()
    batch = [
        {
            "observed_at_utc": "2026-12-05T05:00:00Z",
            "source_provider": "tomtom_flow_v4",
            "data_mode": "LIVE",
            "latitude": 12.9716,
            "longitude": 77.5946,
            "current_speed_kmh": 22.0,
        },
        {
            "observed_at_utc": "2026-12-05T05:00:00Z",
            "source_provider": "tomtom_flow_v4",
            "data_mode": "LIVE",
            "latitude": 999.0,  # invalid
            "longitude": 77.5946,
            "current_speed_kmh": 22.0,
        },
    ]

    result = svc.ingest_batch(TrafficObservation, batch)
    assert result.total_received == 2
    assert result.accepted_count == 1
    assert result.rejected_count == 1
    assert result.accepted[0].source_provider == "tomtom_flow_v4"
    assert result.rejected[0].index == 1

    w_res = asyncio.run(svc.fetch_weather(12.9716, 77.5946))
    assert w_res.status == ProviderStatus.DISABLED
    assert w_res.data_mode == DataMode.UNAVAILABLE

