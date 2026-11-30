"""Tests for Live data clients, forecast logic, scoring, and API endpoints (mocked HTTP)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from backend.app import forecasting as app_forecasting
from backend.app.live import bustime_client, env as live_env, gtfs_client, live_forecast, ridership_client
from backend.app.live.scoring import score_published_live_forecasts
from backend.app.main import create_app
from backend.app.runtime_store import RuntimeStore
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
APP_DATA_DIR = ROOT / "app_data"
FIXTURES_DIR = ROOT / "backend" / "tests" / "fixtures"
TEST_LOG_PATH = ROOT / "reports" / "test_runs.log"


@pytest.fixture()
def route_features() -> pd.DataFrame:
    return pd.read_csv(APP_DATA_DIR / "model_route_features.csv")


@pytest.fixture()
def valid_routes(route_features: pd.DataFrame) -> set[str]:
    return set(route_features["route"].astype(str).tolist())


def test_incomplete_latest_day_is_dropped(monkeypatch, tmp_path):
    """If the last published day has >20% fewer route-hours than the prior day, drop it."""
    raw = json.loads((FIXTURES_DIR / "live_ridership.json").read_text(encoding="utf-8"))
    monkeypatch.setenv("LIVE_FAKE_DATA", "0")

    def fake_socrata_get(params, retries=3):
        if "max(transit_timestamp)" in str(params.get("$select", "")):
            return [{"max_ts": "2026-11-18T01:00:00.000"}]
        where = str(params.get("$where", ""))
        if "offset" in str(params) and int(params.get("$offset", 0)) > 0:
            return []
        return raw

    monkeypatch.setattr(ridership_client, "_socrata_get", fake_socrata_get)
    pub = ridership_client.published_through(cache_dir=tmp_path, force_refresh=True)
    assert pub == "2026-11-17"

    win = ridership_client.fetch_window("2026-11-16", "2026-11-18", cache_dir=tmp_path, force_refresh=True)
    assert "2026-11-18" not in set(win["date"])
    assert set(win["date"]) == {"2026-11-16", "2026-11-17"}


def test_today_computed_in_america_new_york(monkeypatch):
    """When UTC has already rolled over to the next date, New York still keeps its local date."""

    class FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            # 2026-12-01 03:30 UTC == 2026-11-30 22:30 EST in America/New_York
            base = datetime(2026, 12, 1, 3, 30, tzinfo=timezone.utc)
            return base.astimezone(tz) if tz is not None else base

    monkeypatch.setattr(live_env, "datetime", FakeDatetime)
    assert live_env.today_ny() == "2026-11-30"
    assert live_env.tomorrow_ny() == "2026-12-01"


def test_lags_after_published_through_are_nan_and_model_is_readonly(
    monkeypatch, tmp_path, route_features, valid_routes
):
    """Lags newer than published_through are NaN; model is loaded read-only without fitting."""
    monkeypatch.setenv("LIVE_FAKE_DATA", "1")
    # Pin New York clock to 2026-11-30 so fixture published_through is 2026-11-17 (13d lag).
    monkeypatch.setattr(live_forecast, "today_ny", lambda: "2026-11-30")
    monkeypatch.setattr(live_forecast, "tomorrow_ny", lambda: "2026-12-01")
    monkeypatch.setattr(ridership_client, "today_ny", lambda: "2026-11-30")
    monkeypatch.setattr(gtfs_client, "today_ny", lambda: "2026-11-30")

    from sklearn.ensemble import HistGradientBoostingRegressor

    def forbid_fit(*args, **kwargs):
        raise AssertionError("Model fit must never be called during live forecasting!")

    monkeypatch.setattr(HistGradientBoostingRegressor, "fit", forbid_fit)

    res = live_forecast.build_live_forecast(
        "M15+", "today", route_features, valid_routes, cache_dir=tmp_path
    )
    pol = res["information_policy"]
    assert pol["published_through"] == "2026-11-17"
    assert pol["lags_used_days"] == [14, 21, 28]
    assert pol["lags_skipped_days"] == [7]

    by_hr = {h["hour"]: h for h in res["hourly"]}
    assert by_hr[8]["lags_available_count"] == 3
    assert by_hr[8]["status"] == "fewer past weeks"
    assert by_hr[8]["pred_boardings"] is not None
    assert by_hr[8]["baseline_boardings"] is not None
    # M15+ fixture has no scheduled trips at hour 2 -> "not available"
    assert by_hr[2]["status"] == "not available"
    assert by_hr[2]["pred_boardings"] is None


def test_gtfs_date_outside_calendar_returns_not_available(monkeypatch, tmp_path, route_features, valid_routes):
    """Dates outside the GTFS calendar return status 'not available: date outside the current timetable'."""
    monkeypatch.setenv("LIVE_FAKE_DATA", "1")
    monkeypatch.setattr(live_forecast, "today_ny", lambda: "2036-05-01")
    monkeypatch.setattr(live_forecast, "tomorrow_ny", lambda: "2036-05-02")
    monkeypatch.setattr(ridership_client, "today_ny", lambda: "2036-05-01")
    monkeypatch.setattr(gtfs_client, "today_ny", lambda: "2036-05-01")

    res = live_forecast.build_live_forecast(
        "M15+", "today", route_features, valid_routes, cache_dir=tmp_path
    )
    assert res["schedule_available"] is False
    assert res["status"] == "not available: date outside the current timetable"
    assert res["daily_totals"]["predicted_boardings"] is None


def test_forecast_saved_once_and_second_issue_adds_new_set(
    monkeypatch, tmp_path, route_features, valid_routes
):
    """Each live forecast set is immutable once saved; a second issue inserts a new set."""
    monkeypatch.setenv("LIVE_FAKE_DATA", "1")
    monkeypatch.setattr(live_forecast, "today_ny", lambda: "2026-11-30")
    monkeypatch.setattr(live_forecast, "tomorrow_ny", lambda: "2026-12-01")
    monkeypatch.setattr(ridership_client, "today_ny", lambda: "2026-11-30")
    monkeypatch.setattr(gtfs_client, "today_ny", lambda: "2026-11-30")

    rt = RuntimeStore(tmp_path)
    try:
        f1 = live_forecast.build_live_forecast("M15+", "tomorrow", route_features, valid_routes, cache_dir=tmp_path)
        f2 = live_forecast.build_live_forecast("M15+", "tomorrow", route_features, valid_routes, cache_dir=tmp_path)
        rt.save_live_forecast(f1)
        rt.save_live_forecast(f2)
        # Re-inserting f1 must ignore duplicates without overwriting
        inserted_dup = rt.save_live_forecast(f1)
        assert inserted_dup == 0

        saved = rt.list_live_forecasts(route="M15+", target_date="2026-12-01")
        assert len(saved) == 2
        assert {s["forecast_id"] for s in saved} == {f1["forecast_id"], f2["forecast_id"]}
    finally:
        rt.close()


def test_scoring_earliest_before_target_and_skips_unpublished(monkeypatch, tmp_path):
    """Scoring uses only the earliest forecast issued before target_date and skips unpublished dates."""
    rt = RuntimeStore(tmp_path)
    try:
        base_meta = {
            "lags_available_count": 3,
            "latest_ridership_date_used": "2026-11-09",
            "gtfs_download_date": "2026-11-15",
            "gtfs_sha256": "abc123",
            "model_version": "test-model",
        }
        # 1. Earliest forecast for 2026-11-16 issued on 2026-11-15 (eligible!)
        rt.save_live_forecast(
            {
                "forecast_id": "early_pre",
                "issued_at_utc": "2026-11-15T18:00:00.000000+00:00",
                "issued_at_ny": "2026-11-15T13:00:00-05:00",
                "target_date": "2026-11-16",
                "route": "M15+",
                "information_policy": base_meta,
                "hourly": [
                    {
                        "hour": 8,
                        "pred_boardings": 600.0,
                        "baseline_boardings": 580.0,
                        "lags_available_count": 3,
                        "status": "fewer past weeks",
                        "trips_running": 20,
                        "trips_starting": 18,
                        "service_hours": 15.0,
                    }
                ],
            }
        )
        # 2. Later re-issue for 2026-11-16 (still before 2026-11-16, or same-day) with artificially exact prediction
        rt.save_live_forecast(
            {
                "forecast_id": "later_reissue",
                "issued_at_utc": "2026-11-15T22:00:00.000000+00:00",
                "issued_at_ny": "2026-11-15T17:00:00-05:00",
                "target_date": "2026-11-16",
                "route": "M15+",
                "information_policy": base_meta,
                "hourly": [
                    {
                        "hour": 8,
                        "pred_boardings": 640.0,  # would give 0 error if chosen!
                        "baseline_boardings": 580.0,
                        "lags_available_count": 3,
                        "status": "fewer past weeks",
                        "trips_running": 20,
                        "trips_starting": 18,
                        "service_hours": 15.0,
                    }
                ],
            }
        )
        # 3. Unpublished future date 2026-11-25 (issued 2026-11-24) -> must be skipped!
        rt.save_live_forecast(
            {
                "forecast_id": "future_unpub",
                "issued_at_utc": "2026-11-24T18:00:00.000000+00:00",
                "issued_at_ny": "2026-11-24T13:00:00-05:00",
                "target_date": "2026-11-25",
                "route": "M15+",
                "information_policy": base_meta,
                "hourly": [
                    {
                        "hour": 8,
                        "pred_boardings": 500.0,
                        "baseline_boardings": 500.0,
                        "lags_available_count": 3,
                        "status": "fewer past weeks",
                        "trips_running": 20,
                        "trips_starting": 18,
                        "service_hours": 15.0,
                    }
                ],
            }
        )

        monkeypatch.setenv("LIVE_FAKE_DATA", "1")
        monkeypatch.setattr(ridership_client, "today_ny", lambda: "2026-11-30")
        res = score_published_live_forecasts(rt, cache_dir=tmp_path)
        assert res["published_through"] == "2026-11-17"
        assert res["scored_route_days"] == 1
        assert res["pairs"][0]["forecast_id"] == "early_pre"

        ev = rt.get_live_evaluation()
        assert ev["scored_route_days"] == 1
        assert ev["waiting_for_published_data"] == 1
        # Actual M15+ hour 8 in fixture is 640 (400 * 1.6); early_pre predicted 600 -> error 40, baseline 580 -> error 60
        assert ev["scores"][0]["actual_boardings"] == 640.0
        assert ev["scores"][0]["model_abs_error"] == 40.0
        assert ev["scores"][0]["baseline_abs_error"] == 60.0
    finally:
        rt.close()


def test_missing_bustime_key_returns_503_and_never_exposes_key(monkeypatch, tmp_path):
    """Missing Bus Time key returns HTTP 503 'not configured', and failures never expose secrets."""
    monkeypatch.setenv("LIVE_FAKE_DATA", "0")
    monkeypatch.setenv("MTA_BUSTIME_API_KEY", "")
    monkeypatch.setattr(live_env, "load_local_env", lambda *a, **kw: None)
    bustime_client.clear_vehicle_cache()

    app = create_app(APP_DATA_DIR, runtime_dir=tmp_path)
    with TestClient(app) as client:
        res = client.get("/api/live/vehicles?route=M15+")
        assert res.status_code == 503
        assert "not configured" in res.json()["detail"].lower()
        assert "MTA_BUSTIME_API_KEY" in res.json()["detail"]

        # Simulate requests failure containing a secret key in exception text
        secret = "SUPER_SECRET_KEY_12345"
        monkeypatch.setenv("MTA_BUSTIME_API_KEY", secret)
        bustime_client.clear_vehicle_cache()

        def fail_get(url, params=None, timeout=15):
            import requests

            raise requests.ConnectionError(f"Failed connecting to {url}?key={params.get('key')}")

        monkeypatch.setattr(bustime_client.requests, "get", fail_get)
        res2 = client.get("/api/live/vehicles?route=M15+")
        assert res2.status_code == 503
        assert secret not in res2.text


def test_live_router_end_to_end_with_fixtures(monkeypatch, tmp_path):
    """Verify GET /status, POST/GET /forecasts, GET /vehicles, POST /score, GET /evaluation, and 422 checks."""
    monkeypatch.setenv("LIVE_FAKE_DATA", "1")
    monkeypatch.setattr(live_forecast, "today_ny", lambda: "2026-11-30")
    monkeypatch.setattr(live_forecast, "tomorrow_ny", lambda: "2026-12-01")
    monkeypatch.setattr(ridership_client, "today_ny", lambda: "2026-11-30")
    monkeypatch.setattr(gtfs_client, "today_ny", lambda: "2026-11-30")

    from backend.app.routers import live as live_router

    monkeypatch.setattr(
        live_router,
        "now_ny",
        lambda: datetime(2026, 11, 30, 14, 30, tzinfo=ZoneInfo("America/New_York")),
    )
    monkeypatch.setattr(live_router, "today_ny", lambda: "2026-11-30")
    monkeypatch.setattr(live_router, "tomorrow_ny", lambda: "2026-12-01")

    app = create_app(APP_DATA_DIR, runtime_dir=tmp_path)
    with TestClient(app) as client:
        st = client.get("/api/live/status")
        assert st.status_code == 200
        st_body = st.json()
        assert st_body["published_through"] == "2026-11-17"
        assert st_body["delay_days"] == 13
        assert st_body["today_ny"] == "2026-11-30"
        assert st_body["tomorrow_ny"] == "2026-12-01"
        assert st_body["bustime_configured"] is True

        # Bad inputs -> 422
        assert client.post("/api/live/forecasts", json={"route": "NOPE", "target_date": "today"}).status_code == 422
        assert client.post("/api/live/forecasts", json={"route": "M15+", "target_date": "2026-12-10"}).status_code == 422
        assert client.get("/api/live/vehicles?route=NOPE").status_code == 422

        # Issue forecast for tomorrow
        fc = client.post("/api/live/forecasts", json={"route": "M15+", "target_date": "tomorrow"})
        assert fc.status_code == 200
        fc_body = fc.json()
        assert fc_body["target_date"] == "2026-12-01"
        assert fc_body["daily_totals"]["predicted_boardings"] > 0
        assert len(fc_body["hourly"]) == 24

        saved = client.get("/api/live/forecasts", params={"route": "M15+"})
        assert saved.status_code == 200
        assert saved.json()["count"] == 1

        veh = client.get("/api/live/vehicles", params={"route": "M15+"})
        assert veh.status_code == 200
        veh_body = veh.json()
        assert veh_body["vehicle_count"] == 3
        assert veh_body["scheduled_trips_running"] >= 1
        assert {v["occupancy"] for v in veh_body["vehicles"]} == {"seatsAvailable", "standingAvailable", None}

        sc = client.post("/api/live/score")
        assert sc.status_code == 200
        assert sc.json()["scored_route_days"] == 0

        ev = client.get("/api/live/evaluation")
        assert ev.status_code == 200
        assert ev.json()["waiting_for_published_data"] == 1


def test_holiday_registry_covers_dec_2026_and_2027():
    """Holiday registry covers December 2026 and 2027 dates."""
    assert "2026-12-25" in live_forecast.LIVE_PUBLIC_HOLIDAYS
    assert "2027-01-01" in live_forecast.LIVE_PUBLIC_HOLIDAYS
    assert "2027-11-25" in live_forecast.LIVE_PUBLIC_HOLIDAYS
    assert "2027-12-25" in live_forecast.LIVE_PUBLIC_HOLIDAYS


def test_test_runs_log_stays_single_line():
    lines = [ln for ln in TEST_LOG_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 1
