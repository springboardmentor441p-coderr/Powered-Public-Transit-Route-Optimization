"""Forecasting orchestration service coordinating training, speed forecasts, and travel time."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from routeranker.features.traffic import SegmentStaticMetadata, build_traffic_features
from routeranker.ingestion.schemas import DataMode, PredictionStatus, QualityFlag
from routeranker.models.traffic.models import ModelValidationStatus
from routeranker.models.traffic.trainer import TrafficModelTrainer, TrafficTrainingArtifact
from routeranker.models.travel_time.predictor import TravelTimePrediction, TravelTimePredictor
from routeranker.traffic.history.importer import HistoricalTrafficImporter, HistoricalTrafficRecord
from routeranker.traffic.storage import ForecastRecord, InMemoryTrafficStore


class TrafficForecastService:
    """Coordinates historical traffic training, forecasts, and road-segment travel times."""

    def __init__(
        self,
        store: Optional[InMemoryTrafficStore] = None,
        trainer: Optional[TrafficModelTrainer] = None,
        travel_time_predictor: Optional[TravelTimePredictor] = None,
        allowed_history_dir: Path = Path("outputs/traffic_history"),
    ) -> None:
        self.store = store or InMemoryTrafficStore()
        self.trainer = trainer or TrafficModelTrainer()
        self.travel_time_predictor = travel_time_predictor or TravelTimePredictor()
        self.allowed_history_dir = Path(allowed_history_dir)

        self.historical_records: List[HistoricalTrafficRecord] = []
        self.dataset_fingerprint: Optional[str] = None
        self.artifact: Optional[TrafficTrainingArtifact] = None

    def get_model_status(self) -> Dict[str, object]:
        if self.artifact is None:
            return {
                "model_available": False,
                "model_version": None,
                "validation_status": ModelValidationStatus.INSUFFICIENT_TRAINING_DATA.value,
                "dataset_available": bool(self.historical_records),
                "dataset_fingerprint": self.dataset_fingerprint,
                "historical_record_count": len(self.historical_records),
                "last_trained_at_utc": None,
                "supported_horizons": [],
                "forecast_capable": False,
                "metrics_by_horizon": {},
                "message": "TRAFFIC FORECAST UNAVAILABLE — INSUFFICIENT VALIDATED HISTORICAL DATA",
            }

        metrics_dict = {}
        for h, res in self.artifact.horizon_results.items():
            metrics_dict[str(h)] = {
                "selected_model": res.selected_model_name,
                "train_count": res.train_count,
                "val_count": res.val_count,
                "test_count": res.test_count,
                "persistence_mae_kmh": res.persistence_test_metrics.mae_kmh,
                "persistence_rmse_kmh": res.persistence_test_metrics.rmse_kmh,
                "seasonal_mae_kmh": res.seasonal_test_metrics.mae_kmh if res.seasonal_test_metrics else None,
                "gbdt_mae_kmh": res.gbdt_test_metrics.mae_kmh if res.gbdt_test_metrics else None,
            }

        capable = (
            self.artifact.validation_status != ModelValidationStatus.INSUFFICIENT_TRAINING_DATA
            and len(self.artifact.supported_horizons) > 0
        )
        return {
            "model_available": capable,
            "model_version": self.artifact.model_version,
            "validation_status": self.artifact.validation_status.value,
            "dataset_available": bool(self.historical_records),
            "dataset_fingerprint": self.artifact.dataset_fingerprint,
            "historical_record_count": len(self.historical_records),
            "last_trained_at_utc": self.artifact.trained_at_utc.isoformat(),
            "supported_horizons": list(self.artifact.supported_horizons),
            "forecast_capable": capable,
            "metrics_by_horizon": metrics_dict,
            "message": self.artifact.message,
        }

    def train_from_records(
        self,
        records: Sequence[HistoricalTrafficRecord],
        dataset_fingerprint: str,
        model_version: str = "traffic-v0.1",
        segment_metadata: Optional[Dict[str, SegmentStaticMetadata]] = None,
    ) -> TrafficTrainingArtifact:
        self.historical_records = list(records)
        self.dataset_fingerprint = dataset_fingerprint
        self.artifact = self.trainer.train(
            records=self.historical_records,
            dataset_fingerprint=dataset_fingerprint,
            model_version=model_version,
            segment_metadata=segment_metadata,
        )
        return self.artifact

    def train_from_safe_filename(self, filename: str, model_version: str = "traffic-v0.1") -> TrafficTrainingArtifact:
        """Load and train only from a validated filename inside `allowed_history_dir`."""
        clean_name = Path(filename).name
        if clean_name != filename or ".." in filename:
            raise ValueError("Invalid dataset filename; directory traversal is not permitted.")

        target = (self.allowed_history_dir / clean_name).resolve()
        base = self.allowed_history_dir.resolve()
        if base not in target.parents:
            raise ValueError("Dataset path escapes allowed history directory.")
        if not target.exists():
            raise FileNotFoundError(f"Historical dataset '{clean_name}' not found.")

        importer = HistoricalTrafficImporter()
        if target.suffix.lower() == ".csv":
            report = importer.import_csv(target)
        elif target.suffix.lower() == ".json":
            report = importer.import_json(target)
        else:
            raise ValueError("Only .csv and .json historical datasets are supported.")

        return self.train_from_records(
            records=report.records,
            dataset_fingerprint=report.dataset_fingerprint,
            model_version=model_version,
        )

    def forecast_segment(
        self,
        segment_id: str,
        horizon_minutes: int = 15,
        now_utc: Optional[datetime] = None,
    ) -> ForecastRecord:
        now = now_utc or datetime.now(timezone.utc)
        if (
            self.artifact is None
            or self.artifact.validation_status == ModelValidationStatus.INSUFFICIENT_TRAINING_DATA
            or horizon_minutes not in self.artifact.supported_horizons
        ):
            return ForecastRecord(
                forecast_id=f"fc_unavail_{segment_id}_{horizon_minutes}",
                segment_id=segment_id,
                forecast_horizon_minutes=horizon_minutes,
                predicted_speed_kmh=None,
                model_version=self.artifact.model_version if self.artifact else "untrained",
                dataset_fingerprint=self.dataset_fingerprint or "none",
                data_source="unavailable",
                data_mode=DataMode.UNAVAILABLE,
                quality_flag=QualityFlag.UNAVAILABLE,
                prediction_timestamp_utc=now,
                created_at_utc=now,
                confidence_note="TRAFFIC FORECAST UNAVAILABLE — INSUFFICIENT VALIDATED HISTORICAL DATA",
            )

        seg_recs = [r for r in self.historical_records if r.segment_id == segment_id]
        if not seg_recs:
            return ForecastRecord(
                forecast_id=f"fc_missing_{segment_id}_{horizon_minutes}",
                segment_id=segment_id,
                forecast_horizon_minutes=horizon_minutes,
                predicted_speed_kmh=None,
                model_version=self.artifact.model_version,
                dataset_fingerprint=self.artifact.dataset_fingerprint,
                data_source="historical_traffic",
                data_mode=DataMode.UNAVAILABLE,
                quality_flag=QualityFlag.UNAVAILABLE,
                prediction_timestamp_utc=now,
                created_at_utc=now,
                confidence_note=f"No historical observations available for segment '{segment_id}'.",
            )

        feat_rows = build_traffic_features(seg_recs, horizon_minutes=horizon_minutes)
        latest_row = feat_rows[-1]
        model = self.artifact.trained_models[horizon_minutes]
        pred_speed = model.predict_one(latest_row)  # type: ignore[attr-defined]
        freshness_sec = max(0, int((now - latest_row.observed_at_utc).total_seconds()))

        rec = ForecastRecord(
            forecast_id=f"fc_{segment_id}_{horizon_minutes}_{int(now.timestamp())}",
            segment_id=segment_id,
            forecast_horizon_minutes=horizon_minutes,
            predicted_speed_kmh=round(float(pred_speed), 4) if pred_speed is not None else None,
            model_version=self.artifact.model_version,
            dataset_fingerprint=self.artifact.dataset_fingerprint,
            data_source=getattr(model, "model_name", getattr(model, "backend_name", "traffic_model")),
            data_mode=DataMode.FORECAST if pred_speed is not None else DataMode.UNAVAILABLE,
            quality_flag=QualityFlag.VALID if pred_speed is not None else QualityFlag.UNAVAILABLE,
            prediction_timestamp_utc=now,
            created_at_utc=now,
            training_period_utc=(
                f"{self.artifact.train_period_utc[0]}..{self.artifact.train_period_utc[1]}"
                if self.artifact.train_period_utc
                else None
            ),
            data_freshness_sec=freshness_sec,
            confidence_note="Point estimate only; uncertainty intervals unavailable.",
        )
        return self.store.save_forecast(rec)

    def predict_travel_time(
        self,
        segment_id: str,
        segment_length_m: Optional[float],
        horizon_minutes: int = 15,
        now_utc: Optional[datetime] = None,
    ) -> TravelTimePrediction:
        fc = self.forecast_segment(segment_id=segment_id, horizon_minutes=horizon_minutes, now_utc=now_utc)
        supported = self.artifact.supported_horizons if self.artifact else ()
        return self.travel_time_predictor.estimate(
            segment_id=segment_id,
            segment_length_m=segment_length_m,
            predicted_speed_kmh=fc.predicted_speed_kmh,
            forecast_horizon_minutes=horizon_minutes,
            model_version=fc.model_version,
            data_source=fc.data_source,
            observed_at_utc=fc.prediction_timestamp_utc if fc.data_mode == DataMode.FORECAST else None,
            training_period_utc=fc.training_period_utc,
            supported_horizons=supported,
            now_utc=now_utc,
        )

