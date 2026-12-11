"""Deterministic, leakage-free passenger-demand feature engineering (Milestone 4.4)."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import mean, median, pvariance
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from routeranker.demand.history.importer import HistoricalDemandRecord
from routeranker.features.temporal import HolidayStatus, extract_temporal_features


@dataclass(frozen=True)
class DemandFeatureRow:
    """Chronological demand feature row for one target (`boarding_count`, `alighting_count`, or `onboard_load`)."""

    route_id: str
    stop_id: str
    direction_id: int
    observed_at_utc: datetime
    target_timestamp_utc: Optional[datetime]
    horizon_minutes: int
    target_field: str
    current_value: float
    prev_value: float
    lag_2_value: float
    rolling_mean_value: float
    rolling_median_value: float
    rolling_var_value: float
    prev_boarding_count: float
    prev_alighting_count: float
    prev_onboard_load: float
    hour_of_day: int
    day_of_week: int
    is_weekend: int
    is_morning_peak: int
    is_evening_peak: int
    is_holiday_known: int
    time_bucket_minutes: int
    scheduled_trip_frequency: float
    target_value: Optional[float] = None

    def to_feature_vector(self) -> List[float]:
        return [
            self.current_value,
            self.prev_value,
            self.lag_2_value,
            self.rolling_mean_value,
            self.rolling_median_value,
            self.rolling_var_value,
            self.prev_boarding_count,
            self.prev_alighting_count,
            self.prev_onboard_load,
            float(self.hour_of_day),
            float(self.day_of_week),
            float(self.is_weekend),
            float(self.is_morning_peak),
            float(self.is_evening_peak),
            float(self.is_holiday_known),
            float(self.time_bucket_minutes),
            self.scheduled_trip_frequency,
        ]


DEMAND_FEATURE_NAMES: List[str] = [
    "current_value",
    "prev_value",
    "lag_2_value",
    "rolling_mean_value",
    "rolling_median_value",
    "rolling_var_value",
    "prev_boarding_count",
    "prev_alighting_count",
    "prev_onboard_load",
    "hour_of_day",
    "day_of_week",
    "is_weekend",
    "is_morning_peak",
    "is_evening_peak",
    "is_holiday_known",
    "time_bucket_minutes",
    "scheduled_trip_frequency",
]


def _extract_target(rec: HistoricalDemandRecord, target_field: str) -> Optional[float]:
    val = getattr(rec, target_field, None)
    return float(val) if val is not None else None


def build_demand_features(
    records: Sequence[HistoricalDemandRecord],
    target_field: str = "boarding_count",
    horizon_minutes: int = 15,
    rolling_window_size: int = 3,
    horizon_tolerance_minutes: int = 10,
    scheduled_trip_frequency_by_route: Optional[Mapping[str, float]] = None,
) -> List[DemandFeatureRow]:
    """Build strictly chronological demand features with zero future target leakage.

    Note: `scheduled_trip_frequency_by_route` is a GTFS supply-side explanatory feature only;
    it is never used as a proxy or substitute for actual passenger counts.
    """
    if target_field not in ("boarding_count", "alighting_count", "onboard_load"):
        raise ValueError(f"Unsupported demand target_field: {target_field}")
    if horizon_minutes <= 0:
        raise ValueError("horizon_minutes must be > 0.")

    by_key: Dict[Tuple[str, str, int], List[HistoricalDemandRecord]] = defaultdict(list)
    for r in records:
        if _extract_target(r, target_field) is None:
            continue
        by_key[(r.route_id, r.stop_id, r.direction_id if r.direction_id is not None else -1)].append(r)

    freq_map = scheduled_trip_frequency_by_route or {}
    rows: List[DemandFeatureRow] = []

    for (rid, sid, dir_id), grp in by_key.items():
        grp_sorted = sorted(grp, key=lambda x: x.observed_at_utc)
        sched_freq = float(freq_map.get(rid, 0.0))

        for i, rec in enumerate(grp_sorted):
            curr_val = float(_extract_target(rec, target_field) or 0.0)
            win_start = max(0, i - rolling_window_size + 1)
            hist_vals = [float(_extract_target(grp_sorted[j], target_field) or 0.0) for j in range(win_start, i + 1)]
            prev_val = float(_extract_target(grp_sorted[i - 1], target_field) or 0.0) if i >= 1 else curr_val
            lag2_val = float(_extract_target(grp_sorted[i - 2], target_field) or 0.0) if i >= 2 else prev_val

            prev_rec = grp_sorted[i - 1] if i >= 1 else rec
            prev_b = float(prev_rec.boarding_count or 0.0)
            prev_a = float(prev_rec.alighting_count or 0.0)
            prev_l = float(prev_rec.onboard_load or 0.0)

            temp = extract_temporal_features(rec.observed_at_utc)
            holiday_num = 1 if temp.holiday_status == HolidayStatus.HOLIDAY else 0

            desired_t = rec.observed_at_utc + timedelta(minutes=horizon_minutes)
            tol = timedelta(minutes=horizon_tolerance_minutes)
            target_val: Optional[float] = None
            target_ts: Optional[datetime] = None
            best_diff: Optional[float] = None
            for k in range(i + 1, len(grp_sorted)):
                cand = grp_sorted[k]
                diff = abs((cand.observed_at_utc - desired_t).total_seconds())
                if cand.observed_at_utc >= desired_t - tol and cand.observed_at_utc <= desired_t + tol:
                    if best_diff is None or diff < best_diff:
                        best_diff = diff
                        target_val = _extract_target(cand, target_field)
                        target_ts = cand.observed_at_utc
                elif cand.observed_at_utc > desired_t + tol:
                    break

            rows.append(
                DemandFeatureRow(
                    route_id=rid,
                    stop_id=sid,
                    direction_id=dir_id,
                    observed_at_utc=rec.observed_at_utc,
                    target_timestamp_utc=target_ts,
                    horizon_minutes=horizon_minutes,
                    target_field=target_field,
                    current_value=curr_val,
                    prev_value=prev_val,
                    lag_2_value=lag2_val,
                    rolling_mean_value=round(mean(hist_vals), 4),
                    rolling_median_value=round(median(hist_vals), 4),
                    rolling_var_value=round(pvariance(hist_vals), 4) if len(hist_vals) > 1 else 0.0,
                    prev_boarding_count=prev_b,
                    prev_alighting_count=prev_a,
                    prev_onboard_load=prev_l,
                    hour_of_day=temp.hour_of_day,
                    day_of_week=temp.day_of_week,
                    is_weekend=1 if temp.is_weekend else 0,
                    is_morning_peak=1 if temp.is_morning_peak else 0,
                    is_evening_peak=1 if temp.is_evening_peak else 0,
                    is_holiday_known=holiday_num,
                    time_bucket_minutes=rec.time_bucket_minutes,
                    scheduled_trip_frequency=sched_freq,
                    target_value=target_val,
                )
            )

    rows.sort(key=lambda r: (r.observed_at_utc, r.route_id, r.stop_id))
    return rows

