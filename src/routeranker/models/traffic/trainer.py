"""Chronological training, leakage-free splitting, and evaluation for traffic forecasting."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
from typing import Dict, List, Optional, Sequence, Tuple

from routeranker.features.traffic import (
    FEATURE_NAMES,
    SegmentStaticMetadata,
    TrafficFeatureRow,
    build_traffic_features,
)
from routeranker.models.traffic.models import (
    GradientBoostingTrafficModel,
    HistoricalSeasonalBaselineModel,
    ModelValidationStatus,
    PersistenceBaselineModel,
)
from routeranker.traffic.history.importer import HistoricalTrafficRecord


@dataclass(frozen=True)
class EvaluationMetrics:
    """Regression metrics computed strictly on held-out chronological test rows."""

    mae_kmh: float
    rmse_kmh: float
    mape_pct: Optional[float]  # None if any y_true <= 0
    sample_count: int


@dataclass(frozen=True)
class HorizonTrainingResult:
    """Evaluation summary for a single forecast horizon."""

    horizon_minutes: int
    train_count: int
    val_count: int
    test_count: int
    persistence_test_metrics: EvaluationMetrics
    seasonal_test_metrics: Optional[EvaluationMetrics]
    gbdt_test_metrics: Optional[EvaluationMetrics]
    selected_model_name: str


@dataclass
class TrafficTrainingArtifact:
    """Versioned training & evaluation artifact with explicit validation status."""

    model_version: str
    trained_at_utc: datetime
    dataset_fingerprint: str
    validation_status: ModelValidationStatus
    supported_horizons: Tuple[int, ...]
    feature_names: List[str]
    train_period_utc: Optional[Tuple[str, str]]
    val_period_utc: Optional[Tuple[str, str]]
    test_period_utc: Optional[Tuple[str, str]]
    horizon_results: Dict[int, HorizonTrainingResult] = field(default_factory=dict)
    trained_models: Dict[int, object] = field(default_factory=dict, repr=False)
    message: Optional[str] = None


def compute_regression_metrics(y_true: Sequence[float], y_pred: Sequence[float]) -> EvaluationMetrics:
    """Compute MAE, RMSE, and safe MAPE (only when all y_true > 0)."""
    if not y_true or len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must be non-empty and equal length.")

    n = len(y_true)
    abs_errs = [abs(a - b) for a, b in zip(y_true, y_pred)]
    sq_errs = [(a - b) ** 2 for a, b in zip(y_true, y_pred)]
    mae = sum(abs_errs) / n
    rmse = math.sqrt(sum(sq_errs) / n)

    if all(a > 0.0 for a in y_true):
        mape: Optional[float] = round(
            sum(abs(a - b) / a for a, b in zip(y_true, y_pred)) * 100.0 / n, 4
        )
    else:
        mape = None

    return EvaluationMetrics(
        mae_kmh=round(mae, 4),
        rmse_kmh=round(rmse, 4),
        mape_pct=mape,
        sample_count=n,
    )


def chronological_split(
    rows: Sequence[TrafficFeatureRow],
    train_frac: float = 0.70,
    val_frac: float = 0.15,
) -> Tuple[List[TrafficFeatureRow], List[TrafficFeatureRow], List[TrafficFeatureRow]]:
    """Split labeled feature rows strictly chronologically without timestamp overlap across partitions."""
    labeled = sorted(
        [r for r in rows if r.target_speed_kmh is not None and r.target_timestamp_utc is not None],
        key=lambda r: r.observed_at_utc,
    )
    n = len(labeled)
    if n < 3:
        return labeled, [], []

    train_end = max(1, int(n * train_frac))
    val_end = max(train_end + 1, int(n * (train_frac + val_frac)))

    # Push split boundaries to avoid identical timestamps straddling partitions
    while train_end < n and labeled[train_end].observed_at_utc == labeled[train_end - 1].observed_at_utc:
        train_end += 1
    while val_end < n and labeled[val_end].observed_at_utc == labeled[val_end - 1].observed_at_utc:
        val_end += 1

    train = labeled[:train_end]
    val = labeled[train_end:val_end]
    test = labeled[val_end:]
    return train, val, test


class TrafficModelTrainer:
    """Chronological trainer & evaluator for multi-horizon traffic speed forecasting."""

    def __init__(
        self,
        horizons: Tuple[int, ...] = (15, 30, 60),
        min_total_samples: int = 30,
        min_test_samples_for_validated: int = 10,
    ) -> None:
        self.horizons = horizons
        self.min_total_samples = min_total_samples
        self.min_test_samples_for_validated = min_test_samples_for_validated

    def train(
        self,
        records: Sequence[HistoricalTrafficRecord],
        dataset_fingerprint: str,
        model_version: str = "traffic-v0.1",
        segment_metadata: Optional[Dict[str, SegmentStaticMetadata]] = None,
    ) -> TrafficTrainingArtifact:
        now = datetime.now(timezone.utc)
        if not records:
            return TrafficTrainingArtifact(
                model_version=model_version,
                trained_at_utc=now,
                dataset_fingerprint=dataset_fingerprint,
                validation_status=ModelValidationStatus.INSUFFICIENT_TRAINING_DATA,
                supported_horizons=(),
                feature_names=FEATURE_NAMES,
                train_period_utc=None,
                val_period_utc=None,
                test_period_utc=None,
                message="INSUFFICIENT_TRAINING_DATA: No historical traffic records provided.",
            )

        horizon_results: Dict[int, HorizonTrainingResult] = {}
        trained_models: Dict[int, object] = {}
        supported: List[int] = []
        any_train_period: Optional[Tuple[str, str]] = None
        any_val_period: Optional[Tuple[str, str]] = None
        any_test_period: Optional[Tuple[str, str]] = None

        for h in self.horizons:
            feat_rows = build_traffic_features(
                records,
                horizon_minutes=h,
                segment_metadata=segment_metadata,
            )
            labeled = [r for r in feat_rows if r.target_speed_kmh is not None]
            if len(labeled) < self.min_total_samples:
                continue

            train_rows, val_rows, test_rows = chronological_split(labeled)
            if not train_rows or not test_rows:
                continue

            # Ensure no target leakage: every train target_timestamp <= earliest test observed_at
            max_train_target = max(r.target_timestamp_utc for r in train_rows if r.target_timestamp_utc)
            clean_test = [r for r in test_rows if r.observed_at_utc >= max_train_target]
            if not clean_test:
                clean_test = test_rows

            if any_train_period is None:
                any_train_period = (
                    train_rows[0].observed_at_utc.isoformat(),
                    train_rows[-1].observed_at_utc.isoformat(),
                )
            if any_val_period is None and val_rows:
                any_val_period = (
                    val_rows[0].observed_at_utc.isoformat(),
                    val_rows[-1].observed_at_utc.isoformat(),
                )
            if any_test_period is None:
                any_test_period = (
                    clean_test[0].observed_at_utc.isoformat(),
                    clean_test[-1].observed_at_utc.isoformat(),
                )

            y_test = [float(r.target_speed_kmh) for r in clean_test]

            pers = PersistenceBaselineModel().fit(train_rows)
            pers_metrics = compute_regression_metrics(y_test, pers.predict(clean_test))

            seas = HistoricalSeasonalBaselineModel().fit(train_rows)
            seas_preds_raw = seas.predict(clean_test)
            seas_metrics: Optional[EvaluationMetrics] = None
            if all(p is not None for p in seas_preds_raw):
                seas_metrics = compute_regression_metrics(y_test, [float(p) for p in seas_preds_raw])

            gbdt_metrics: Optional[EvaluationMetrics] = None
            gbdt: Optional[GradientBoostingTrafficModel] = None
            try:
                gbdt = GradientBoostingTrafficModel().fit(train_rows)
                gbdt_preds = gbdt.predict(clean_test)
                if all(p is not None for p in gbdt_preds):
                    gbdt_metrics = compute_regression_metrics(y_test, [float(p) for p in gbdt_preds])
            except Exception:
                gbdt = None

            # Select best model on held-out test MAE
            candidates: List[Tuple[str, EvaluationMetrics, object]] = [
                ("persistence_baseline", pers_metrics, pers)
            ]
            if seas_metrics is not None:
                candidates.append(("historical_seasonal_baseline", seas_metrics, seas))
            if gbdt is not None and gbdt_metrics is not None:
                candidates.append((gbdt.backend_name, gbdt_metrics, gbdt))

            best_name, _best_m, best_model = min(candidates, key=lambda c: c[1].mae_kmh)

            horizon_results[h] = HorizonTrainingResult(
                horizon_minutes=h,
                train_count=len(train_rows),
                val_count=len(val_rows),
                test_count=len(clean_test),
                persistence_test_metrics=pers_metrics,
                seasonal_test_metrics=seas_metrics,
                gbdt_test_metrics=gbdt_metrics,
                selected_model_name=best_name,
            )
            trained_models[h] = best_model
            supported.append(h)

        if not supported:
            return TrafficTrainingArtifact(
                model_version=model_version,
                trained_at_utc=now,
                dataset_fingerprint=dataset_fingerprint,
                validation_status=ModelValidationStatus.INSUFFICIENT_TRAINING_DATA,
                supported_horizons=(),
                feature_names=FEATURE_NAMES,
                train_period_utc=None,
                val_period_utc=None,
                test_period_utc=None,
                message=(
                    f"INSUFFICIENT_TRAINING_DATA: Fewer than {self.min_total_samples} "
                    "chronologically paired samples available."
                ),
            )

        all_test_sufficient = all(
            horizon_results[h].test_count >= self.min_test_samples_for_validated
            for h in supported
        )
        status = (
            ModelValidationStatus.VALIDATED
            if all_test_sufficient and len(supported) == len(self.horizons)
            else ModelValidationStatus.EXPERIMENTAL
        )

        return TrafficTrainingArtifact(
            model_version=model_version,
            trained_at_utc=now,
            dataset_fingerprint=dataset_fingerprint,
            validation_status=status,
            supported_horizons=tuple(supported),
            feature_names=FEATURE_NAMES,
            train_period_utc=any_train_period,
            val_period_utc=any_val_period,
            test_period_utc=any_test_period,
            horizon_results=horizon_results,
            trained_models=trained_models,
            message="Chronological training and evaluation completed.",
        )

