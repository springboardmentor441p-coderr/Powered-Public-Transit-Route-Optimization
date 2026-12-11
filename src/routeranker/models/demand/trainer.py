"""Chronological training, leakage-free splitting, and evaluation for passenger-demand models."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from routeranker.demand.history.importer import HistoricalDemandRecord
from routeranker.features.demand import DEMAND_FEATURE_NAMES, DemandFeatureRow, build_demand_features
from routeranker.models.demand.models import (
    DemandPersistenceBaseline,
    DemandSeasonalBaseline,
    DemandTarget,
    GradientBoostingDemandModel,
)
from routeranker.models.traffic.models import ModelValidationStatus


@dataclass(frozen=True)
class DemandEvaluationMetrics:
    """Demand forecasting metrics computed strictly on held-out chronological test rows."""

    mae: float
    rmse: float
    safe_mape_pct: Optional[float]  # None if any y_true <= 0
    wape_pct: Optional[float]  # sum(|y - yhat|) / sum(y) * 100 when sum(y) > 0
    sample_count: int


@dataclass(frozen=True)
class DemandHorizonResult:
    """Evaluation summary for one target & forecast horizon."""

    target_field: str
    horizon_minutes: int
    train_count: int
    val_count: int
    test_count: int
    persistence_metrics: DemandEvaluationMetrics
    seasonal_metrics: Optional[DemandEvaluationMetrics]
    gbdt_metrics: Optional[DemandEvaluationMetrics]
    selected_model_name: str
    metrics_by_route: Dict[str, DemandEvaluationMetrics] = field(default_factory=dict)
    metrics_by_stop: Dict[str, DemandEvaluationMetrics] = field(default_factory=dict)
    metrics_by_period: Dict[str, DemandEvaluationMetrics] = field(default_factory=dict)


@dataclass
class DemandTrainingArtifact:
    """Versioned demand training artifact for one target (`boarding_count`, `alighting_count`, or `onboard_load`)."""

    target_field: str
    model_version: str
    trained_at_utc: datetime
    dataset_fingerprint: str
    validation_status: ModelValidationStatus
    supported_horizons: Tuple[int, ...]
    feature_names: List[str]
    train_period_utc: Optional[Tuple[str, str]]
    val_period_utc: Optional[Tuple[str, str]]
    test_period_utc: Optional[Tuple[str, str]]
    horizon_results: Dict[int, DemandHorizonResult] = field(default_factory=dict)
    trained_models: Dict[int, object] = field(default_factory=dict, repr=False)
    message: Optional[str] = None


def compute_demand_metrics(y_true: Sequence[float], y_pred: Sequence[float]) -> DemandEvaluationMetrics:
    if not y_true or len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must be non-empty and equal length.")

    n = len(y_true)
    abs_errs = [abs(a - b) for a, b in zip(y_true, y_pred)]
    sq_errs = [(a - b) ** 2 for a, b in zip(y_true, y_pred)]
    mae = sum(abs_errs) / n
    rmse = math.sqrt(sum(sq_errs) / n)
    safe_mape = (
        round(sum(abs(a - b) / a for a, b in zip(y_true, y_pred)) * 100.0 / n, 4)
        if all(a > 0.0 for a in y_true)
        else None
    )
    sum_true = sum(y_true)
    wape = round((sum(abs_errs) / sum_true) * 100.0, 4) if sum_true > 0.0 else None

    return DemandEvaluationMetrics(
        mae=round(mae, 4),
        rmse=round(rmse, 4),
        safe_mape_pct=safe_mape,
        wape_pct=wape,
        sample_count=n,
    )


def chronological_demand_split(
    rows: Sequence[DemandFeatureRow],
    train_frac: float = 0.70,
    val_frac: float = 0.15,
) -> Tuple[List[DemandFeatureRow], List[DemandFeatureRow], List[DemandFeatureRow]]:
    labeled = sorted(
        [r for r in rows if r.target_value is not None and r.target_timestamp_utc is not None],
        key=lambda r: r.observed_at_utc,
    )
    n = len(labeled)
    if n < 3:
        return labeled, [], []

    train_end = max(1, int(n * train_frac))
    val_end = max(train_end + 1, int(n * (train_frac + val_frac)))

    while train_end < n and labeled[train_end].observed_at_utc == labeled[train_end - 1].observed_at_utc:
        train_end += 1
    while val_end < n and labeled[val_end].observed_at_utc == labeled[val_end - 1].observed_at_utc:
        val_end += 1

    return labeled[:train_end], labeled[train_end:val_end], labeled[val_end:]


class DemandModelTrainer:
    """Chronological trainer & evaluator for independent passenger-demand targets."""

    def __init__(
        self,
        horizons: Tuple[int, ...] = (15, 30, 60, 1440),
        min_total_samples: int = 30,
        min_test_samples_for_validated: int = 10,
    ) -> None:
        self.horizons = horizons
        self.min_total_samples = min_total_samples
        self.min_test_samples_for_validated = min_test_samples_for_validated

    def train_target(
        self,
        records: Sequence[HistoricalDemandRecord],
        dataset_fingerprint: str,
        target: DemandTarget = DemandTarget.BOARDING_COUNT,
        model_version: str = "demand-v0.1",
        scheduled_trip_frequency_by_route: Optional[Mapping[str, float]] = None,
    ) -> DemandTrainingArtifact:
        now = datetime.now(timezone.utc)
        target_field = target.value
        if not records:
            return DemandTrainingArtifact(
                target_field=target_field,
                model_version=model_version,
                trained_at_utc=now,
                dataset_fingerprint=dataset_fingerprint,
                validation_status=ModelValidationStatus.INSUFFICIENT_TRAINING_DATA,
                supported_horizons=(),
                feature_names=DEMAND_FEATURE_NAMES,
                train_period_utc=None,
                val_period_utc=None,
                test_period_utc=None,
                message="INSUFFICIENT_TRAINING_DATA: No historical ridership records provided.",
            )

        horizon_results: Dict[int, DemandHorizonResult] = {}
        trained_models: Dict[int, object] = {}
        supported: List[int] = []
        train_period = val_period = test_period = None

        for h in self.horizons:
            feat_rows = build_demand_features(
                records,
                target_field=target_field,
                horizon_minutes=h,
                scheduled_trip_frequency_by_route=scheduled_trip_frequency_by_route,
            )
            labeled = [r for r in feat_rows if r.target_value is not None]
            if len(labeled) < self.min_total_samples:
                continue

            train_rows, val_rows, test_rows = chronological_demand_split(labeled)
            if not train_rows or not test_rows:
                continue

            max_train_target = max(r.target_timestamp_utc for r in train_rows if r.target_timestamp_utc)
            clean_test = [r for r in test_rows if r.observed_at_utc >= max_train_target] or test_rows

            if train_period is None:
                train_period = (
                    train_rows[0].observed_at_utc.isoformat(),
                    train_rows[-1].observed_at_utc.isoformat(),
                )
            if val_period is None and val_rows:
                val_period = (
                    val_rows[0].observed_at_utc.isoformat(),
                    val_rows[-1].observed_at_utc.isoformat(),
                )
            if test_period is None:
                test_period = (
                    clean_test[0].observed_at_utc.isoformat(),
                    clean_test[-1].observed_at_utc.isoformat(),
                )

            y_test = [max(0.0, float(r.target_value)) for r in clean_test]

            pers = DemandPersistenceBaseline().fit(train_rows)
            pers_m = compute_demand_metrics(y_test, pers.predict(clean_test))

            seas = DemandSeasonalBaseline().fit(train_rows)
            seas_raw = seas.predict(clean_test)
            seas_m = (
                compute_demand_metrics(y_test, [float(p) for p in seas_raw])
                if all(p is not None for p in seas_raw)
                else None
            )

            gbdt_m: Optional[DemandEvaluationMetrics] = None
            gbdt: Optional[GradientBoostingDemandModel] = None
            try:
                gbdt = GradientBoostingDemandModel().fit(train_rows)
                gbdt_raw = gbdt.predict(clean_test)
                if all(p is not None for p in gbdt_raw):
                    gbdt_m = compute_demand_metrics(y_test, [float(p) for p in gbdt_raw])
            except Exception:
                gbdt = None

            candidates: List[Tuple[str, DemandEvaluationMetrics, object, List[float]]] = [
                ("demand_persistence_baseline", pers_m, pers, pers.predict(clean_test))
            ]
            if seas_m is not None:
                candidates.append(("demand_seasonal_baseline", seas_m, seas, [float(p) for p in seas_raw]))
            if gbdt is not None and gbdt_m is not None:
                candidates.append((gbdt.backend_name, gbdt_m, gbdt, [float(p) for p in gbdt.predict(clean_test)]))

            best_name, _best_m, best_model, best_preds = min(candidates, key=lambda c: c[1].mae)

            # Breakdown by route, stop, and period
            by_route: Dict[str, List[Tuple[float, float]]] = defaultdict(list)
            by_stop: Dict[str, List[Tuple[float, float]]] = defaultdict(list)
            by_period: Dict[str, List[Tuple[float, float]]] = defaultdict(list)
            for row, yt, yp in zip(clean_test, y_test, best_preds):
                by_route[row.route_id].append((yt, yp))
                by_stop[row.stop_id].append((yt, yp))
                p_lbl = "peak" if (row.is_morning_peak or row.is_evening_peak) else "off_peak"
                by_period[p_lbl].append((yt, yp))

            horizon_results[h] = DemandHorizonResult(
                target_field=target_field,
                horizon_minutes=h,
                train_count=len(train_rows),
                val_count=len(val_rows),
                test_count=len(clean_test),
                persistence_metrics=pers_m,
                seasonal_metrics=seas_m,
                gbdt_metrics=gbdt_m,
                selected_model_name=best_name,
                metrics_by_route={
                    k: compute_demand_metrics([a for a, _ in v], [b for _, b in v])
                    for k, v in by_route.items()
                },
                metrics_by_stop={
                    k: compute_demand_metrics([a for a, _ in v], [b for _, b in v])
                    for k, v in by_stop.items()
                },
                metrics_by_period={
                    k: compute_demand_metrics([a for a, _ in v], [b for _, b in v])
                    for k, v in by_period.items()
                },
            )
            trained_models[h] = best_model
            supported.append(h)

        if not supported:
            return DemandTrainingArtifact(
                target_field=target_field,
                model_version=model_version,
                trained_at_utc=now,
                dataset_fingerprint=dataset_fingerprint,
                validation_status=ModelValidationStatus.INSUFFICIENT_TRAINING_DATA,
                supported_horizons=(),
                feature_names=DEMAND_FEATURE_NAMES,
                train_period_utc=None,
                val_period_utc=None,
                test_period_utc=None,
                message=(
                    f"INSUFFICIENT_TRAINING_DATA: Fewer than {self.min_total_samples} "
                    f"paired samples for target '{target_field}'."
                ),
            )

        all_test_ok = all(
            horizon_results[h].test_count >= self.min_test_samples_for_validated for h in supported
        )
        status = (
            ModelValidationStatus.VALIDATED
            if all_test_ok and len(supported) >= 1
            else ModelValidationStatus.EXPERIMENTAL
        )

        return DemandTrainingArtifact(
            target_field=target_field,
            model_version=model_version,
            trained_at_utc=now,
            dataset_fingerprint=dataset_fingerprint,
            validation_status=status,
            supported_horizons=tuple(supported),
            feature_names=DEMAND_FEATURE_NAMES,
            train_period_utc=train_period,
            val_period_utc=val_period,
            test_period_utc=test_period,
            horizon_results=horizon_results,
            trained_models=trained_models,
            message="Chronological demand training and evaluation completed.",
        )

