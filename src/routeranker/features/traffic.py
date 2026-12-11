"""Deterministic, leakage-free traffic feature engineering (Milestone 4.3)."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import mean, median, pvariance
from typing import Dict, List, Mapping, Optional, Sequence

from routeranker.features.temporal import HolidayStatus, extract_temporal_features
from routeranker.traffic.history.importer import HistoricalTrafficRecord


@dataclass(frozen=True)
class SegmentStaticMetadata:
    """Optional static road-segment attributes from the OSM road graph."""

    segment_length_m: float = 0.0
    highway_class: str = "unknown"
    is_oneway: int = 0


@dataclass(frozen=True)
class TrafficFeatureRow:
    """Single chronological feature row paired with optional future target (no leakage)."""

    segment_id: str
    observed_at_utc: datetime
    target_timestamp_utc: Optional[datetime]
    horizon_minutes: int
    current_speed_kmh: float
    free_flow_speed_kmh: float
    congestion_ratio: float
    prev_speed_kmh: float
    lag_2_speed_kmh: float
    rolling_mean_speed_kmh: float
    rolling_median_speed_kmh: float
    rolling_var_speed_kmh: float
    hour_of_day: int
    day_of_week: int
    is_weekend: int
    is_morning_peak: int
    is_evening_peak: int
    is_holiday_known: int
    segment_length_m: float
    is_oneway: int
    target_speed_kmh: Optional[float] = None

    def to_feature_vector(self) -> List[float]:
        """Numeric feature vector used by baseline and gradient-boosting models."""
        return [
            self.current_speed_kmh,
            self.free_flow_speed_kmh,
            self.congestion_ratio,
            self.prev_speed_kmh,
            self.lag_2_speed_kmh,
            self.rolling_mean_speed_kmh,
            self.rolling_median_speed_kmh,
            self.rolling_var_speed_kmh,
            float(self.hour_of_day),
            float(self.day_of_week),
            float(self.is_weekend),
            float(self.is_morning_peak),
            float(self.is_evening_peak),
            float(self.is_holiday_known),
            self.segment_length_m,
            float(self.is_oneway),
        ]


FEATURE_NAMES: List[str] = [
    "current_speed_kmh",
    "free_flow_speed_kmh",
    "congestion_ratio",
    "prev_speed_kmh",
    "lag_2_speed_kmh",
    "rolling_mean_speed_kmh",
    "rolling_median_speed_kmh",
    "rolling_var_speed_kmh",
    "hour_of_day",
    "day_of_week",
    "is_weekend",
    "is_morning_peak",
    "is_evening_peak",
    "is_holiday_known",
    "segment_length_m",
    "is_oneway",
]


def build_traffic_features(
    records: Sequence[HistoricalTrafficRecord],
    horizon_minutes: int = 15,
    rolling_window_size: int = 3,
    horizon_tolerance_minutes: int = 5,
    segment_metadata: Optional[Mapping[str, SegmentStaticMetadata]] = None,
) -> List[TrafficFeatureRow]:
    """Build strictly chronological lag/rolling/temporal features without future target leakage.

    All lag and rolling features for timestamp `t` are computed exclusively from observations
    on the same `segment_id` with `observed_at_utc <= t`.
    """
    if horizon_minutes <= 0:
        raise ValueError("horizon_minutes must be > 0.")

    by_seg: Dict[str, List[HistoricalTrafficRecord]] = defaultdict(list)
    for r in records:
        by_seg[r.segment_id].append(r)

    rows: List[TrafficFeatureRow] = []
    meta_map = segment_metadata or {}

    for seg_id, seg_recs in by_seg.items():
        seg_sorted = sorted(seg_recs, key=lambda x: x.observed_at_utc)
        meta = meta_map.get(seg_id, SegmentStaticMetadata())

        for i, rec in enumerate(seg_sorted):
            # Strictly past/current window (<= i), never looking forward
            win_start = max(0, i - rolling_window_size + 1)
            hist_speeds = [seg_sorted[j].current_speed_kmh for j in range(win_start, i + 1)]
            prev_speed = seg_sorted[i - 1].current_speed_kmh if i >= 1 else rec.current_speed_kmh
            lag_2_speed = seg_sorted[i - 2].current_speed_kmh if i >= 2 else prev_speed

            ff = rec.free_flow_speed_kmh if rec.free_flow_speed_kmh is not None else rec.current_speed_kmh
            cong = max(0.0, min(1.0, 1.0 - (rec.current_speed_kmh / ff))) if ff > 0 else 0.0

            temp = extract_temporal_features(rec.observed_at_utc)
            holiday_num = 1 if temp.holiday_status == HolidayStatus.HOLIDAY else 0

            # Find matching future target at t + horizon_minutes (within tolerance)
            desired_t = rec.observed_at_utc + timedelta(minutes=horizon_minutes)
            tol = timedelta(minutes=horizon_tolerance_minutes)
            target_speed: Optional[float] = None
            target_ts: Optional[datetime] = None
            best_diff: Optional[float] = None
            for k in range(i + 1, len(seg_sorted)):
                cand = seg_sorted[k]
                diff = abs((cand.observed_at_utc - desired_t).total_seconds())
                if cand.observed_at_utc >= desired_t - tol and cand.observed_at_utc <= desired_t + tol:
                    if best_diff is None or diff < best_diff:
                        best_diff = diff
                        target_speed = cand.current_speed_kmh
                        target_ts = cand.observed_at_utc
                elif cand.observed_at_utc > desired_t + tol:
                    break

            rows.append(
                TrafficFeatureRow(
                    segment_id=seg_id,
                    observed_at_utc=rec.observed_at_utc,
                    target_timestamp_utc=target_ts,
                    horizon_minutes=horizon_minutes,
                    current_speed_kmh=rec.current_speed_kmh,
                    free_flow_speed_kmh=ff,
                    congestion_ratio=round(cong, 4),
                    prev_speed_kmh=prev_speed,
                    lag_2_speed_kmh=lag_2_speed,
                    rolling_mean_speed_kmh=round(mean(hist_speeds), 4),
                    rolling_median_speed_kmh=round(median(hist_speeds), 4),
                    rolling_var_speed_kmh=round(pvariance(hist_speeds), 4) if len(hist_speeds) > 1 else 0.0,
                    hour_of_day=temp.hour_of_day,
                    day_of_week=temp.day_of_week,
                    is_weekend=1 if temp.is_weekend else 0,
                    is_morning_peak=1 if temp.is_morning_peak else 0,
                    is_evening_peak=1 if temp.is_evening_peak else 0,
                    is_holiday_known=holiday_num,
                    segment_length_m=meta.segment_length_m,
                    is_oneway=meta.is_oneway,
                    target_speed_kmh=target_speed,
                )
            )

    rows.sort(key=lambda r: (r.observed_at_utc, r.segment_id))
    return rows

