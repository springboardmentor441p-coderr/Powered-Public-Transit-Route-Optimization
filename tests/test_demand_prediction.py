"""Tests for Milestone 4.4 Passenger-Demand Ingestion, Features, Models, and API.

Note: Synthetic ridership fixtures below are strictly isolated to unit tests and labeled SIMULATED_NOT_LIVE.
"""

from datetime import datetime, timedelta, timezone
import json

from fastapi.testclient import TestClient
import pytest

from routeranker.api.main import create_app
from routeranker.api.services.application_service import ApplicationService
from routeranker.demand.history import HistoricalDemandImporter, HistoricalDemandRecord, MeasurementType
from routeranker.features.demand import build_demand_features
from routeranker.ingestion.schemas import DataMode, QualityFlag
from routeranker.models.demand import (
    DemandModelTrainer,
    DemandPersistenceBaseline,
    DemandSeasonalBaseline,
    DemandTarget,
    chronological_demand_split,
    compute_demand_metrics,
)
from routeranker.models.traffic import ModelValidationStatus


def _synthetic_demand_series(n_points: int = 80, step_min: int = 15) -> list[HistoricalDemandRecord]:
    """Generate deterministic synthetic ridership series (SIMULATED_NOT_LIVE) for unit testing only."""
    start = datetime(2026, 11, 1, 0, 0, tzinfo=timezone.utc)
    out: list[HistoricalDemandRecord] = []
    for i in range(n_points):
        ts = start + timedelta(minutes=i * step_min)
        b_cnt = 15 + (i % 10) * 2
        a_cnt = 10 + (i % 6)
        load_cnt = 20 + (i % 12)
        out.append(
            HistoricalDemandRecord(
                observed_at_utc=ts,
                route_id="1030",
                stop_id="20623",
                direction_id=0,
                time_bucket_minutes=step_min,
                boarding_count=b_cnt,
                alighting_count=a_cnt,
                onboard_load=load_cnt,
                measurement_type=MeasurementType.BOARDING_ALIGHTING_COUNT,
                source_provider="unit_test_fixture",
                data_mode=DataMode.SIMULATED_NOT_LIVE,
                quality_flag=QualityFlag.VALID,
            )
        )
    return out


# ---------------------------------------------------------------------------
# 1. Importer Tests
# ---------------------------------------------------------------------------


def test_demand_importer_csv_json_column_mapping_and_quarantine(tmp_path):
    csv_path = tmp_path / "ridership.csv"
    csv_path.write_text(
        "ts,rt,stp,boarded,alighted,src\n"
        "2026-12-05T10:00:00+05:30,1030,20623,25,12,bmtc_etm\n"
        "2026-12-05T10:00:00+05:30,1030,20623,25,12,bmtc_etm\n"  # duplicate
        "2026-12-05T11:00:00+05:30,1030,20623,-3,5,bmtc_etm\n"  # negative count
        "2026-12-05T12:00:00+05:30,,20623,10,5,bmtc_etm\n"  # missing route_id
        "naive-ts,1030,20623,10,5,bmtc_etm\n",  # invalid timestamp
        encoding="utf-8",
    )

    cmap = {
        "ts": "observed_at_utc",
        "rt": "route_id",
        "stp": "stop_id",
        "boarded": "boarding_count",
        "alighted": "alighting_count",
        "src": "source_provider",
    }
    imp = HistoricalDemandImporter()
    rep = imp.import_csv(csv_path, column_mapping=cmap)
    assert rep.total_rows == 5
    assert rep.accepted_count == 1
    assert rep.duplicate_count == 1
    assert rep.quarantined_count == 3
    assert len(rep.dataset_fingerprint) == 64
    assert rep.records[0].boarding_count == 25
    assert rep.records[0].alighting_count == 12
    assert rep.records[0].onboard_load is None

    json_path = tmp_path / "ridership.json"
    json_path.write_text(
        json.dumps(
            [
                {
                    "observed_at_utc": "2026-12-05T05:00:00Z",
                    "route_id": "1030",
                    "stop_id": "20623",
                    "onboard_load": 44,
                    "measurement_type": "ONBOARD_LOAD",
                    "source_provider": "bmtc_apc",
                }
            ]
        ),
        encoding="utf-8",
    )
    rep_json = imp.import_json(json_path)
    assert rep_json.accepted_count == 1
    assert rep_json.records[0].onboard_load == 44


# ---------------------------------------------------------------------------
# 2. Demand Feature Engineering Tests
# ---------------------------------------------------------------------------


def test_demand_features_chronological_no_leakage_and_independent_targets():
    recs = _synthetic_demand_series(n_points=10, step_min=15)
    rows_b = build_demand_features(
        list(reversed(recs)),
        target_field="boarding_count",
        horizon_minutes=15,
        scheduled_trip_frequency_by_route={"1030": 143.0},
    )
    assert len(rows_b) == 10
    assert rows_b[0].prev_value == rows_b[0].current_value  # no future lag leakage
    assert rows_b[0].target_value == float(recs[1].boarding_count)
    assert rows_b[-1].target_value is None
    assert rows_b[0].scheduled_trip_frequency == 143.0
    assert rows_b[0].hour_of_day == 5  # 00:00 UTC -> 05:30 IST

    rows_a = build_demand_features(recs, target_field="alighting_count", horizon_minutes=15)
    assert rows_a[0].current_value == float(recs[0].alighting_count)


# ---------------------------------------------------------------------------
# 3. Demand Models, Chronological Split & Metrics Tests
# ---------------------------------------------------------------------------


def test_demand_models_insufficient_data_and_chronological_evaluation():
    trainer = DemandModelTrainer(min_total_samples=30)
    empty_art = trainer.train_target(records=[], dataset_fingerprint="empty", target=DemandTarget.BOARDING_COUNT)
    assert empty_art.validation_status == ModelValidationStatus.INSUFFICIENT_TRAINING_DATA

    recs = _synthetic_demand_series(n_points=160, step_min=15)
    rows = build_demand_features(recs, target_field="boarding_count", horizon_minutes=15)
    train, val, test = chronological_demand_split(rows)
    assert train and val and test
    assert train[-1].observed_at_utc < val[0].observed_at_utc
    assert val[-1].observed_at_utc < test[0].observed_at_utc

    pers = DemandPersistenceBaseline().fit(train)
    seas = DemandSeasonalBaseline().fit(train)
    assert all(p >= 0.0 for p in pers.predict(test))
    assert all((p is None or p >= 0.0) for p in seas.predict(test))

    tr_ok = DemandModelTrainer(horizons=(15, 30, 60), min_total_samples=20, min_test_samples_for_validated=5)
    art = tr_ok.train_target(records=recs, dataset_fingerprint="sim-demand-1", target=DemandTarget.BOARDING_COUNT)
    assert art.validation_status == ModelValidationStatus.VALIDATED
    assert 15 in art.horizon_results
    assert art.horizon_results[15].persistence_metrics.wape_pct is not None

    m0 = compute_demand_metrics([0.0, 10.0], [1.0, 12.0])
    assert m0.safe_mape_pct is None
    assert m0.wape_pct == pytest.approx(30.0)


# ---------------------------------------------------------------------------
# 4. FastAPI Demand Endpoints Tests
# ---------------------------------------------------------------------------


def test_demand_api_endpoints_unavailable_and_trained():
    svc = ApplicationService(load_graph=False)
    app = create_app(service=svc)

    with TestClient(app) as client:
        # 1. Unavailable initially
        st = client.get("/api/v1/predictions/demand/models/status?target=boarding_count")
        assert st.status_code == 200
        assert st.json()["validation_status"] == "INSUFFICIENT_TRAINING_DATA"
        assert st.json()["forecast_capable"] is False

        df0 = client.get("/api/v1/predictions/demand?route_id=1030&horizon_minutes=15")
        assert df0.status_code == 200
        assert df0.json()["data_mode"] == "UNAVAILABLE"

        # 2. Path traversal blocked on /predictions/demand/models/train
        bad = client.post(
            "/api/v1/predictions/demand/models/train",
            json={"dataset_filename": "../../etc/passwd", "target": "boarding_count"},
        )
        assert bad.status_code == 400

        # 3. Train from isolated synthetic fixture and test route/stop endpoints
        recs = _synthetic_demand_series(n_points=100, step_min=15)
        svc.demand_service.train_from_records(
            recs,
            dataset_fingerprint="sim-fp",
            target=DemandTarget.BOARDING_COUNT,
            model_version="v-demand-test",
        )

        st2 = client.get("/api/v1/predictions/demand/models/status?target=boarding_count")
        assert st2.status_code == 200
        assert st2.json()["forecast_capable"] is True

        r_route = client.get("/api/v1/predictions/demand/routes/1030?horizon_minutes=15&target=boarding_count")
        assert r_route.status_code == 200
        assert r_route.json()["data_mode"] == "FORECAST"
        assert r_route.json()["predicted_value"] >= 0.0

        r_stop = client.get("/api/v1/predictions/demand/stops/20623?horizon_minutes=15&target=boarding_count")
        assert r_stop.status_code == 200
        assert r_stop.json()["data_mode"] == "FORECAST"

