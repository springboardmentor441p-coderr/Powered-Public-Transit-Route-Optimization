"""Modular passenger-demand forecasting models (Persistence, Seasonal, Gradient Boosting)."""

from collections import defaultdict
from enum import Enum
from statistics import median
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from routeranker.features.demand import DemandFeatureRow


class DemandTarget(str, Enum):
    """Independent passenger-demand forecasting targets (never merged)."""

    BOARDING_COUNT = "boarding_count"
    ALIGHTING_COUNT = "alighting_count"
    ONBOARD_LOAD = "onboard_load"


class DemandPersistenceBaseline:
    """Uses the latest valid historical demand count as baseline (>= 0)."""

    model_name = "demand_persistence_baseline"

    def fit(self, _rows: Sequence[DemandFeatureRow]) -> "DemandPersistenceBaseline":
        return self

    def predict_one(self, row: DemandFeatureRow) -> float:
        return max(0.0, float(row.current_value))

    def predict(self, rows: Sequence[DemandFeatureRow]) -> List[float]:
        return [self.predict_one(r) for r in rows]


class DemandSeasonalBaseline:
    """Predicts non-negative demand using `(route_id, stop_id, hour_of_day, is_weekend)` medians."""

    model_name = "demand_seasonal_baseline"

    def __init__(self) -> None:
        self._bucket_medians: Dict[Tuple[str, str, int, int], float] = {}
        self._stop_medians: Dict[Tuple[str, str], float] = {}
        self._global_median: Optional[float] = None

    def fit(self, rows: Sequence[DemandFeatureRow]) -> "DemandSeasonalBaseline":
        buckets: Dict[Tuple[str, str, int, int], List[float]] = defaultdict(list)
        stop_vals: Dict[Tuple[str, str], List[float]] = defaultdict(list)
        all_vals: List[float] = []

        for r in rows:
            if r.target_value is None:
                continue
            v = max(0.0, float(r.target_value))
            buckets[(r.route_id, r.stop_id, r.hour_of_day, r.is_weekend)].append(v)
            stop_vals[(r.route_id, r.stop_id)].append(v)
            all_vals.append(v)

        self._bucket_medians = {k: float(median(v)) for k, v in buckets.items()}
        self._stop_medians = {k: float(median(v)) for k, v in stop_vals.items()}
        self._global_median = float(median(all_vals)) if all_vals else None
        return self

    def predict_one(self, row: DemandFeatureRow) -> Optional[float]:
        key = (row.route_id, row.stop_id, row.hour_of_day, row.is_weekend)
        if key in self._bucket_medians:
            return max(0.0, self._bucket_medians[key])
        skey = (row.route_id, row.stop_id)
        if skey in self._stop_medians:
            return max(0.0, self._stop_medians[skey])
        return max(0.0, self._global_median) if self._global_median is not None else None

    def predict(self, rows: Sequence[DemandFeatureRow]) -> List[Optional[float]]:
        return [self.predict_one(r) for r in rows]


class GradientBoostingDemandModel:
    """Non-negative gradient-boosted demand forecaster (LightGBM if installed, else sklearn HistGB)."""

    def __init__(self, random_state: int = 42) -> None:
        self.random_state = random_state
        self._estimator = None
        self.backend_name = "unavailable"

    def fit(self, rows: Sequence[DemandFeatureRow]) -> "GradientBoostingDemandModel":
        labeled = [r for r in rows if r.target_value is not None]
        if len(labeled) < 5:
            raise ValueError("Insufficient labeled rows to fit GradientBoostingDemandModel.")

        X = np.asarray([r.to_feature_vector() for r in labeled], dtype=float)
        y = np.asarray([max(0.0, float(r.target_value)) for r in labeled], dtype=float)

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
            self.backend_name = "lightgbm_demand"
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
            self.backend_name = "sklearn_hist_gb_demand"

        return self

    def predict_one(self, row: DemandFeatureRow) -> Optional[float]:
        if self._estimator is None:
            return None
        X = np.asarray([row.to_feature_vector()], dtype=float)
        pred = float(self._estimator.predict(X)[0])
        return max(0.0, round(pred, 4))

    def predict(self, rows: Sequence[DemandFeatureRow]) -> List[Optional[float]]:
        if self._estimator is None or not rows:
            return [None for _ in rows]
        X = np.asarray([r.to_feature_vector() for r in rows], dtype=float)
        preds = self._estimator.predict(X)
        return [max(0.0, round(float(p), 4)) for p in preds]

