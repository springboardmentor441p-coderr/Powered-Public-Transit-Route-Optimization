"""Tests for Milestone 4.3 Historical Traffic Ingestion, Features, Models, Travel Time, and API.

Note: Synthetic time-series fixtures below are strictly isolated to unit tests and labeled SIMULATED_NOT_LIVE.
"""

from datetime import datetime, timedelta, timezone
import json

from fastapi.testclient import TestClient
import pytest

from routeranker.api.main import create_app
from routeranker.api.services.application_service import ApplicationService
from routeranker.features.traffic import SegmentStaticMetadata, build_traffic_features
from routeranker.ingestion.schemas import DataMode, PredictionStatus, QualityFlag
from routeranker.models.traffic import (
    HistoricalSeasonalBaselineModel,
    ModelValidationStatus,
    PersistenceBaselineModel,
    TrafficModelTrainer,
    chronological_split,
    compute_regression_metrics,
)
from routeranker.models.travel_time import TravelTimePredictor
from routeranker.traffic.history import HistoricalTrafficImporter, HistoricalTrafficRecord


def _synthetic_simulated_series(n_points: int = 80, step_min: int = 15) -> list[HistoricalTrafficRecord]:
    """Generate deterministic synthetic historical series (SIMULATED_NOT_LIVE) for unit testing only."""
    start = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    out: list[HistoricalTrafficRecord] = []
    for i in range(n_points):
        ts = start + timedelta(minutes=i * step_min)
        speed = 30.0 + ((i % 8) - 4) * 1.5
        out.append(
            HistoricalTrafficRecord(
                observed_at_utc=ts,
                segment_id="1:2:0",
                source_provider="unit_test_fixture",
                data_mode=DataMode.SIMULATED_NOT_LIVE,
                quality_flag=QualityFlag.VALID,
                current_speed_kmh=speed,
                free_flow_speed_kmh=45.0,
            )
        )
    return out


# ---------------------------------------------------------------------------
# 1. Historical Traffic Ingestion Tests
# ---------------------------------------------------------------------------


def test_historical_importer_csv_and_json_validation(tmp_path):
    csv_path = tmp_path / "hist.csv"
    csv_path.write_text(
        "observed_at_utc,segment_id,source_provider,current_speed_kmh,speed_unit,data_mode\n"
        "2026-12-05T10:00:00+05:30,1:2:0,tomtom_flow_v4,24.0,kmh,HISTORICAL\n"
        "2026-12-05T10:00:00+05:30,1:2:0,tomtom_flow_v4,24.0,kmh,HISTORICAL\n"  # duplicate
        "naive-ts,1:2:0,tomtom_flow_v4,24.0,kmh,HISTORICAL\n"  # invalid ts
        "2026-12-05T10:15:00+05:30,1:2:0,tomtom_flow_v4,10.0,invalid_unit,HISTORICAL\n"  # invalid unit
        "2026-12-05T10:30:00+05:30,1:2:0,tomtom_flow_v4,,kmh,HISTORICAL\n",  # missing speed
        encoding="utf-8",
    )

    imp = HistoricalTrafficImporter()
    rep_csv = imp.import_csv(csv_path)
    assert rep_csv.total_rows == 5
    assert rep_csv.accepted_count == 1
    assert rep_csv.duplicate_count == 1
    assert rep_csv.quarantined_count == 3
    assert len(rep_csv.dataset_fingerprint) == 64
    assert rep_csv.records[0].observed_at_utc.tzinfo == timezone.utc

    json_path = tmp_path / "hist.json"
    json_path.write_text(
        json.dumps(
            [
                {
                    "observed_at_utc": "2026-12-05T05:00:00Z",
                    "segment_id": "1:2:0",
                    "source_provider": "tomtom_flow_v4",
                    "current_speed_mps": 10.0,
                    "speed_unit": "mps",
                }
            ]
        ),
        encoding="utf-8",
    )
    rep_json = imp.import_json(json_path)
    assert rep_json.accepted_count == 1
    assert rep_json.records[0].current_speed_kmh == pytest.approx(36.0)


# ---------------------------------------------------------------------------
# 2. Feature Engineering & Leakage Prevention Tests
# ---------------------------------------------------------------------------


def test_traffic_feature_engineering_chronological_and_no_leakage():
    recs = _synthetic_simulated_series(n_points=10, step_min=15)
    # Shuffle input order to verify chronological sorting
    shuffled = list(reversed(recs))
    rows = build_traffic_features(
        shuffled,
        horizon_minutes=15,
        rolling_window_size=3,
        segment_metadata={"1:2:0": SegmentStaticMetadata(segment_length_m=250.0, is_oneway=1)},
    )
    assert len(rows) == 10
    # First row cannot see future rows: prev_speed == current_speed
    assert rows[0].prev_speed_kmh == rows[0].current_speed_kmh
    assert rows[0].rolling_mean_speed_kmh == rows[0].current_speed_kmh
    assert rows[0].target_speed_kmh == rows[1].current_speed_kmh
    # Last row has no future target
    assert rows[-1].target_speed_kmh is None
    # Timezone Asia/Kolkata: 2026-11-01 00:00 UTC == 05:30 IST
    assert rows[0].hour_of_day == 5
    assert rows[0].segment_length_m == 250.0


# ---------------------------------------------------------------------------
# 3. Model Training, Chronological Split & Evaluation Tests
# ---------------------------------------------------------------------------


def test_insufficient_training_data_handled_explicitly():
    trainer = TrafficModelTrainer(min_total_samples=30)
    art_empty = trainer.train(records=[], dataset_fingerprint="empty")
    assert art_empty.validation_status == ModelValidationStatus.INSUFFICIENT_TRAINING_DATA
    assert art_empty.supported_horizons == ()

    small_recs = _synthetic_simulated_series(n_points=6)
    art_small = trainer.train(records=small_recs, dataset_fingerprint="small")
    assert art_small.validation_status == ModelValidationStatus.INSUFFICIENT_TRAINING_DATA


def test_chronological_training_baselines_and_metrics():
    recs = _synthetic_simulated_series(n_points=160, step_min=15)
    rows = build_traffic_features(recs, horizon_minutes=15)
    train, val, test = chronological_split(rows)
    assert train and val and test
    assert train[-1].observed_at_utc < val[0].observed_at_utc
    assert val[-1].observed_at_utc < test[0].observed_at_utc

    pers = PersistenceBaselineModel().fit(train)
    seas = HistoricalSeasonalBaselineModel().fit(train)
    assert len(pers.predict(test)) == len(test)
    assert len(seas.predict(test)) == len(test)

    trainer = TrafficModelTrainer(horizons=(15, 30, 60), min_total_samples=20, min_test_samples_for_validated=5)
    artifact = trainer.train(records=recs, dataset_fingerprint="sim-fp-1", model_version="test-v1")
    assert artifact.validation_status == ModelValidationStatus.VALIDATED
    assert artifact.supported_horizons == (15, 30, 60)
    assert 15 in artifact.horizon_results
    assert artifact.horizon_results[15].persistence_test_metrics.mae_kmh >= 0.0

    # Zero true speed makes MAPE safely None
    m_zero = compute_regression_metrics([0.0, 10.0], [2.0, 12.0])
    assert m_zero.mape_pct is None


# ---------------------------------------------------------------------------
# 4. Travel-Time Prediction Tests
# ---------------------------------------------------------------------------


def test_travel_time_predictor_units_and_edge_cases():
    pred = TravelTimePredictor(freshness_ttl_sec=300)
    now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)

    # 36 km/h == 10 m/s; 250 m -> 25.0 s
    ok = pred.estimate(
        segment_id="1:2:0",
        segment_length_m=250.0,
        predicted_speed_kmh=36.0,
        forecast_horizon_minutes=15,
        model_version="v1",
        data_source="persistence_baseline",
        observed_at_utc=now - timedelta(seconds=60),
        now_utc=now,
    )
    assert ok.prediction_status == PredictionStatus.OK
    assert ok.predicted_speed_mps == pytest.approx(10.0)
    assert ok.predicted_travel_time_sec == pytest.approx(25.0)

    # Stale observation -> DEGRADED_FALLBACK
    stale = pred.estimate(
        segment_id="1:2:0",
        segment_length_m=250.0,
        predicted_speed_kmh=36.0,
        forecast_horizon_minutes=15,
        model_version="v1",
        data_source="persistence_baseline",
        observed_at_utc=now - timedelta(seconds=900),
        now_utc=now,
    )
    assert stale.prediction_status == PredictionStatus.DEGRADED_FALLBACK
    assert stale.quality_flag == QualityFlag.STALE

    # Zero speed, missing prediction, unsupported horizon -> UNAVAILABLE
    assert (
        pred.estimate("1:2:0", 250.0, 0.0, 15, "v1", "src").prediction_status
        == PredictionStatus.UNAVAILABLE
    )
    assert (
        pred.estimate("1:2:0", 250.0, None, 15, "v1", "src").prediction_status
        == PredictionStatus.UNAVAILABLE
    )
    assert (
        pred.estimate("1:2:0", 250.0, 36.0, 45, "v1", "src", supported_horizons=(15, 30, 60)).prediction_status
        == PredictionStatus.UNAVAILABLE
    )


# ---------------------------------------------------------------------------
# 5. FastAPI Forecast & Prediction Endpoints Tests
# ---------------------------------------------------------------------------


def test_forecast_and_prediction_api_endpoints(tmp_path):
    svc = ApplicationService(load_graph=False)
    app = create_app(service=svc)

    with TestClient(app) as client:
        # 1. Initially insufficient historical data
        st = client.get("/api/v1/predictions/models/status")
        assert st.status_code == 200
        assert st.json()["validation_status"] == "INSUFFICIENT_TRAINING_DATA"
        assert st.json()["forecast_capable"] is False

        fc_unavail = client.get("/api/v1/traffic/forecast?segment_id=1:2:0&horizon_minutes=15")
        assert fc_unavail.status_code == 200
        assert fc_unavail.json()["data_mode"] == "UNAVAILABLE"

        tt_unavail = client.get(
            "/api/v1/predictions/travel-time?segment_id=1:2:0&segment_length_m=250&horizon_minutes=15"
        )
        assert tt_unavail.status_code == 200
        assert tt_unavail.json()["prediction_status"] == "UNAVAILABLE"

        # 2. Path traversal blocked on /predictions/models/train
        bad_train = client.post(
            "/api/v1/predictions/models/train",
            json={"dataset_filename": "../secrets.csv"},
        )
        assert bad_train.status_code == 400

        # 3. Train using controlled in-memory fixture records and verify forecast + travel-time
        recs = _synthetic_simulated_series(n_points=100, step_min=15)
        svc.forecast_service.train_from_records(recs, dataset_fingerprint="test-fp", model_version="v-test")

        st2 = client.get("/api/v1/predictions/models/status")
        assert st2.status_code == 200
        assert st2.json()["forecast_capable"] is True

        fc_ok = client.get("/api/v1/traffic/forecast/segments/1:2:0?horizon_minutes=15")
        assert fc_ok.status_code == 200
        assert fc_ok.json()["data_mode"] == "FORECAST"
        assert fc_ok.json()["predicted_speed_kmh"] > 0

        tt_ok = client.get(
            "/api/v1/predictions/travel-time?segment_id=1:2:0&segment_length_m=250&horizon_minutes=15"
        )
        assert tt_ok.status_code == 200
        assert tt_ok.json()["prediction_status"] in ("OK", "DEGRADED_FALLBACK")
        assert tt_ok.json()["predicted_travel_time_sec"] > 0

        # Unknown segment returns UNAVAILABLE rather than fabricating
        fc_unknown = client.get("/api/v1/traffic/forecast?segment_id=UNKNOWN_SEG&horizon_minutes=15")
        assert fc_unknown.status_code == 200
        assert fc_unknown.json()["data_mode"] == "UNAVAILABLE"

