"""Passenger-demand forecasting orchestration service."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence

from routeranker.demand.history.importer import HistoricalDemandImporter, HistoricalDemandRecord
from routeranker.demand.storage import DemandForecastRecord, InMemoryDemandStore
from routeranker.features.demand import build_demand_features
from routeranker.ingestion.schemas import DataMode, QualityFlag
from routeranker.models.demand.models import DemandTarget
from routeranker.models.demand.trainer import DemandModelTrainer, DemandTrainingArtifact
from routeranker.models.traffic.models import ModelValidationStatus


class DemandForecastService:
    """Coordinates authorized ridership imports, independent target training, and forecasts."""

    def __init__(
        self,
        store: Optional[InMemoryDemandStore] = None,
        trainer: Optional[DemandModelTrainer] = None,
        allowed_history_dir: Path = Path("outputs/demand_history"),
    ) -> None:
        self.store = store or InMemoryDemandStore()
        self.trainer = trainer or DemandModelTrainer()
        self.allowed_history_dir = Path(allowed_history_dir)

        self.historical_records: List[HistoricalDemandRecord] = []
        self.dataset_fingerprint: Optional[str] = None
        self.artifacts: Dict[str, DemandTrainingArtifact] = {}

    def get_model_status(self, target: DemandTarget = DemandTarget.BOARDING_COUNT) -> Dict[str, object]:
        art = self.artifacts.get(target.value)
        if art is None:
            return {
                "target_field": target.value,
                "model_available": False,
                "dataset_available": bool(self.historical_records),
                "dataset_period_utc": None,
                "dataset_fingerprint": self.dataset_fingerprint,
                "historical_record_count": len(self.historical_records),
                "model_version": None,
                "validation_status": ModelValidationStatus.INSUFFICIENT_TRAINING_DATA.value,
                "last_trained_at_utc": None,
                "supported_horizons": [],
                "forecast_capable": False,
                "metrics_by_horizon": {},
                "message": "PASSENGER-DEMAND FORECAST UNAVAILABLE — AUTHORIZED HISTORICAL RIDERSHIP DATA REQUIRED",
            }

        metrics_dict = {}
        for h, res in art.horizon_results.items():
            metrics_dict[str(h)] = {
                "selected_model": res.selected_model_name,
                "train_count": res.train_count,
                "test_count": res.test_count,
                "persistence_mae": res.persistence_metrics.mae,
                "persistence_wape_pct": res.persistence_metrics.wape_pct,
                "seasonal_mae": res.seasonal_metrics.mae if res.seasonal_metrics else None,
                "gbdt_mae": res.gbdt_metrics.mae if res.gbdt_metrics else None,
            }

        capable = (
            art.validation_status != ModelValidationStatus.INSUFFICIENT_TRAINING_DATA
            and len(art.supported_horizons) > 0
        )
        return {
            "target_field": target.value,
            "model_available": capable,
            "dataset_available": bool(self.historical_records),
            "dataset_period_utc": (
                f"{art.train_period_utc[0]}..{art.test_period_utc[1]}"
                if art.train_period_utc and art.test_period_utc
                else None
            ),
            "dataset_fingerprint": art.dataset_fingerprint,
            "historical_record_count": len(self.historical_records),
            "model_version": art.model_version,
            "validation_status": art.validation_status.value,
            "last_trained_at_utc": art.trained_at_utc.isoformat(),
            "supported_horizons": list(art.supported_horizons),
            "forecast_capable": capable,
            "metrics_by_horizon": metrics_dict,
            "message": art.message,
        }

    def train_from_records(
        self,
        records: Sequence[HistoricalDemandRecord],
        dataset_fingerprint: str,
        target: DemandTarget = DemandTarget.BOARDING_COUNT,
        model_version: str = "demand-v0.1",
        scheduled_trip_frequency_by_route: Optional[Mapping[str, float]] = None,
    ) -> DemandTrainingArtifact:
        self.historical_records = list(records)
        self.dataset_fingerprint = dataset_fingerprint
        self.store.save_historical(self.historical_records)
        art = self.trainer.train_target(
            records=self.historical_records,
            dataset_fingerprint=dataset_fingerprint,
            target=target,
            model_version=model_version,
            scheduled_trip_frequency_by_route=scheduled_trip_frequency_by_route,
        )
        self.artifacts[target.value] = art
        return art

    def train_from_safe_filename(
        self,
        filename: str,
        target: DemandTarget = DemandTarget.BOARDING_COUNT,
        model_version: str = "demand-v0.1",
    ) -> DemandTrainingArtifact:
        clean_name = Path(filename).name
        if clean_name != filename or ".." in filename:
            raise ValueError("Invalid dataset filename; directory traversal is not permitted.")

        target_path = (self.allowed_history_dir / clean_name).resolve()
        base = self.allowed_history_dir.resolve()
        if base not in target_path.parents:
            raise ValueError("Dataset path escapes allowed demand history directory.")
        if not target_path.exists():
            raise FileNotFoundError(f"Historical ridership dataset '{clean_name}' not found.")

        importer = HistoricalDemandImporter()
        if target_path.suffix.lower() == ".csv":
            report = importer.import_csv(target_path)
        elif target_path.suffix.lower() == ".json":
            report = importer.import_json(target_path)
        else:
            raise ValueError("Only .csv and .json ridership datasets are supported.")

        return self.train_from_records(
            records=report.records,
            dataset_fingerprint=report.dataset_fingerprint,
            target=target,
            model_version=model_version,
        )

    def forecast(
        self,
        route_id: Optional[str] = None,
        stop_id: Optional[str] = None,
        target: DemandTarget = DemandTarget.BOARDING_COUNT,
        horizon_minutes: int = 15,
        now_utc: Optional[datetime] = None,
    ) -> DemandForecastRecord:
        now = now_utc or datetime.now(timezone.utc)
        art = self.artifacts.get(target.value)
        if (
            art is None
            or art.validation_status == ModelValidationStatus.INSUFFICIENT_TRAINING_DATA
            or horizon_minutes not in art.supported_horizons
        ):
            return DemandForecastRecord(
                forecast_id=f"df_unavail_{route_id or 'all'}_{stop_id or 'all'}_{horizon_minutes}",
                route_id=route_id or "UNSPECIFIED",
                stop_id=stop_id,
                target_field=target.value,
                forecast_horizon_minutes=horizon_minutes,
                predicted_value=None,
                model_version=art.model_version if art else "untrained",
                dataset_fingerprint=self.dataset_fingerprint or "none",
                data_source="unavailable",
                data_mode=DataMode.UNAVAILABLE,
                quality_flag=QualityFlag.UNAVAILABLE,
                prediction_timestamp_utc=now,
                created_at_utc=now,
                confidence_note="PASSENGER-DEMAND FORECAST UNAVAILABLE — AUTHORIZED HISTORICAL RIDERSHIP DATA REQUIRED",
            )

        filtered = [
            r
            for r in self.historical_records
            if (route_id is None or r.route_id == route_id)
            and (stop_id is None or r.stop_id == stop_id)
            and getattr(r, target.value, None) is not None
        ]
        if not filtered:
            return DemandForecastRecord(
                forecast_id=f"df_missing_{route_id or 'all'}_{stop_id or 'all'}_{horizon_minutes}",
                route_id=route_id or "UNSPECIFIED",
                stop_id=stop_id,
                target_field=target.value,
                forecast_horizon_minutes=horizon_minutes,
                predicted_value=None,
                model_version=art.model_version,
                dataset_fingerprint=art.dataset_fingerprint,
                data_source="authorized_ridership_import",
                data_mode=DataMode.UNAVAILABLE,
                quality_flag=QualityFlag.UNAVAILABLE,
                prediction_timestamp_utc=now,
                created_at_utc=now,
                confidence_note="No historical ridership records found for requested route/stop.",
            )

        feat_rows = build_demand_features(filtered, target_field=target.value, horizon_minutes=horizon_minutes)
        latest = feat_rows[-1]
        model = art.trained_models[horizon_minutes]
        pred_val = model.predict_one(latest)  # type: ignore[attr-defined]
        non_neg = max(0.0, round(float(pred_val), 4)) if pred_val is not None else None

        rec = DemandForecastRecord(
            forecast_id=f"df_{latest.route_id}_{latest.stop_id}_{target.value}_{horizon_minutes}",
            route_id=route_id or latest.route_id,
            stop_id=stop_id,
            target_field=target.value,
            forecast_horizon_minutes=horizon_minutes,
            predicted_value=non_neg,
            model_version=art.model_version,
            dataset_fingerprint=art.dataset_fingerprint,
            data_source=getattr(model, "model_name", getattr(model, "backend_name", "demand_model")),
            data_mode=DataMode.FORECAST if non_neg is not None else DataMode.UNAVAILABLE,
            quality_flag=QualityFlag.VALID if non_neg is not None else QualityFlag.UNAVAILABLE,
            prediction_timestamp_utc=now,
            created_at_utc=now,
            training_period_utc=(
                f"{art.train_period_utc[0]}..{art.train_period_utc[1]}" if art.train_period_utc else None
            ),
            confidence_note="Point estimate only; uncertainty intervals unavailable.",
        )
        return self.store.save_forecast(rec)

