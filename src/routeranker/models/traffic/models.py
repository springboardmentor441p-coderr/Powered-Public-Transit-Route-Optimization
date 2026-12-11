"""Modular traffic forecasting models: Persistence, Seasonal, and Gradient Boosting."""

from collections import defaultdict
from enum import Enum
from statistics import mean, median
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from routeranker.features.traffic import TrafficFeatureRow


class ModelValidationStatus(str, Enum):
    """Explicit validation state of a traffic forecasting model."""

    VALIDATED = "VALIDATED"
    EXPERIMENTAL = "EXPERIMENTAL"
    INSUFFICIENT_TRAINING_DATA = "INSUFFICIENT_TRAINING_DATA"


class PersistenceBaselineModel:
    """Predicts future speed equal to the most recent valid observed speed."""

    model_name = "persistence_baseline"

    def fit(self, _rows: Sequence[TrafficFeatureRow]) -> "PersistenceBaselineModel":
        return self

    def predict_one(self, row: TrafficFeatureRow) -> float:
        return max(0.0, float(row.current_speed_kmh))

    def predict(self, rows: Sequence[TrafficFeatureRow]) -> List[float]:
        return [self.predict_one(r) for r in rows]


class HistoricalSeasonalBaselineModel:
    """Predicts speed using historical `(segment_id, hour_of_day, is_weekend)` medians."""

    model_name = "historical_seasonal_baseline"

    def __init__(self) -> None:
        self._bucket_medians: Dict[Tuple[str, int, int], float] = {}
        self._segment_medians: Dict[str, float] = {}
        self._global_median: Optional[float] = None

    def fit(self, rows: Sequence[TrafficFeatureRow]) -> "HistoricalSeasonalBaselineModel":
        buckets: Dict[Tuple[str, int, int], List[float]] = defaultdict(list)
        seg_vals: Dict[str, List[float]] = defaultdict(list)
        all_vals: List[float] = []

        for r in rows:
            if r.target_speed_kmh is None:
                continue
            buckets[(r.segment_id, r.hour_of_day, r.is_weekend)].append(r.target_speed_kmh)
            seg_vals[r.segment_id].append(r.target_speed_kmh)
            all_vals.append(r.target_speed_kmh)

        self._bucket_medians = {k: float(median(v)) for k, v in buckets.items()}
        self._segment_medians = {k: float(median(v)) for k, v in seg_vals.items()}
        self._global_median = float(median(all_vals)) if all_vals else None
        return self

    def predict_one(self, row: TrafficFeatureRow) -> Optional[float]:
        key = (row.segment_id, row.hour_of_day, row.is_weekend)
        if key in self._bucket_medians:
            return self._bucket_medians[key]
        if row.segment_id in self._segment_medians:
            return self._segment_medians[row.segment_id]
        return self._global_median

    def predict(self, rows: Sequence[TrafficFeatureRow]) -> List[Optional[float]]:
        return [self.predict_one(r) for r in rows]


class GradientBoostingTrafficModel:
    """Gradient-boosted speed forecaster (uses LightGBM if installed, else sklearn HistGB)."""

    def __init__(self, random_state: int = 42) -> None:
        self.random_state = random_state
        self._estimator = None
        self.backend_name = "unavailable"

    def fit(self, rows: Sequence[TrafficFeatureRow]) -> "GradientBoostingTrafficModel":
        labeled = [r for r in rows if r.target_speed_kmh is not None]
        if len(labeled) < 5:
            raise ValueError("Insufficient labeled rows to fit GradientBoostingTrafficModel.")

        X = np.asarray([r.to_feature_vector() for r in labeled], dtype=float)
        y = np.asarray([float(r.target_speed_kmh) for r in labeled], dtype=float)

        try:
            import lightgbm as lgb  # type: ignore

            est = lgb.LGBMRegressor(
                n_estimators=80,
                learning_rate=0.05,
                random_state=self.random_state,
                verbose=-1,
            )
            est.fit(X, y)
            self._estimator = est
            self.backend_name = "lightgbm"
        except ImportError:
            from sklearn.ensemble import HistGradientBoostingRegressor

            est = HistGradientBoostingRegressor(
                max_iter=80,
                learning_rate=0.05,
                min_samples_leaf=5,
                random_state=self.random_state,
            )
            est.fit(X, y)
            self._estimator = est
            self.backend_name = "sklearn_hist_gradient_boosting"

        return self

    def predict_one(self, row: TrafficFeatureRow) -> Optional[float]:
        if self._estimator is None:
            return None
        X = np.asarray([row.to_feature_vector()], dtype=float)
        pred = float(self._estimator.predict(X)[0])
        return max(0.0, round(pred, 4))

    def predict(self, rows: Sequence[TrafficFeatureRow]) -> List[Optional[float]]:
        if self._estimator is None or not rows:
            return [None for _ in rows]
        X = np.asarray([r.to_feature_vector() for r in rows], dtype=float)
        preds = self._estimator.predict(X)
        return [max(0.0, round(float(p), 4)) for p in preds]

