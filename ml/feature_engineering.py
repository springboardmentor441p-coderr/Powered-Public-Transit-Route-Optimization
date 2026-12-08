"""
Feature engineering for RouteRanker hourly transit demand forecasting.
Strict rules:
- Time lags (1h, 24h, 168h) are computed via exact timestamp alignment, NEVER row index shift.
- Missing observations remain NaN (never silently imputed as 0).
- Historical seasonal averages and trends use strictly past observations (< forecast_issue_time)
  so there is zero future-data leakage.
- All features have documented meanings, units, and availability rules.
"""

from __future__ import annotations

from typing import Any, Dict, List
import numpy as np
import pandas as pd


FEATURE_DEFINITIONS: List[Dict[str, str]] = [
    {"name": "hour_of_day", "category": "Calendar", "unit": "hour (0-23)", "meaning": "Local agency hour of forecast target timestamp", "availability": "Known at forecast issue time"},
    {"name": "day_of_week", "category": "Calendar", "unit": "index (0=Mon..6=Sun)", "meaning": "Day of week of forecast target timestamp", "availability": "Known at forecast issue time"},
    {"name": "month", "category": "Calendar", "unit": "month (1-12)", "meaning": "Calendar month", "availability": "Known at forecast issue time"},
    {"name": "is_weekend", "category": "Calendar", "unit": "binary (0/1)", "meaning": "1 if Saturday or Sunday, else 0", "availability": "Known at forecast issue time"},
    {"name": "is_peak_hour", "category": "Calendar", "unit": "binary (0/1)", "meaning": "1 during weekday AM (07-09) or PM (16-19) windows", "availability": "Known at forecast issue time"},
    {"name": "lag_1h_ridership", "category": "Demand", "unit": "boardings/hour", "meaning": "Exact observed ridership 1 hour prior (NaN if missing)", "availability": "Available for t >= issue_time + 1h"},
    {"name": "lag_24h_ridership", "category": "Demand", "unit": "boardings/hour", "meaning": "Exact observed ridership 24 hours prior at same hour", "availability": "Known up to 24h horizon"},
    {"name": "lag_168h_ridership", "category": "Demand", "unit": "boardings/hour", "meaning": "Exact observed ridership 7 days (168h) prior at same hour", "availability": "Known up to 7d horizon"},
    {"name": "seasonal_avg_ridership", "category": "Demand", "unit": "boardings/hour", "meaning": "Expanding historical mean for same route, hour, and weekend flag strictly prior to timestamp", "availability": "Strictly causal (< t)"},
    {"name": "prior_observation_count", "category": "Demand", "unit": "count", "meaning": "Number of eligible historical observations for this route prior to timestamp", "availability": "Strictly causal (< t)"},
    {"name": "demand_trend_24h_vs_168h", "category": "Demand", "unit": "boardings/hour", "meaning": "Difference between 24h lag and 168h lag demand", "availability": "Known when both lags observed"},
    {"name": "scheduled_trips_hour", "category": "Service", "unit": "trips/hour", "meaning": "GTFS scheduled trips departing in this hour", "availability": "Known from published GTFS schedule"},
    {"name": "scheduled_trips_day", "category": "Service", "unit": "trips/day", "meaning": "GTFS scheduled trips on representative weekday/weekend", "availability": "Known from published GTFS schedule"},
    {"name": "avg_trip_duration_min", "category": "Service", "unit": "minutes", "meaning": "Mean scheduled GTFS trip runtime", "availability": "Known from published GTFS schedule"},
    {"name": "route_stop_count", "category": "Geographic", "unit": "stops", "meaning": "Total unique GTFS stops served by the route", "availability": "Known from published GTFS network"},
    {"name": "route_length_km", "category": "Geographic", "unit": "kilometers", "meaning": "GTFS route polyline length in kilometers", "availability": "Known from published GTFS shapes/stops"},
    {"name": "shared_stop_pct", "category": "Geographic", "unit": "percent", "meaning": "Percentage of route stops shared with >= 1 other route", "availability": "Known from published GTFS network"},
]


def engineer_features(
    obs_df: pd.DataFrame,
    gtfs_routes: List[Dict[str, Any]],
) -> pd.DataFrame:
    """
    Build strictly causal route-hour feature matrix from observed ridership and GTFS metadata.
    """
    if obs_df.empty:
        return pd.DataFrame()

    df = obs_df.copy()
    df["ts"] = pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert("America/New_York")
    df = df.sort_values(["route_id", "ts"]).reset_index(drop=True)

    # Calendar features
    df["hour_of_day"] = df["ts"].dt.hour.astype(int)
    df["day_of_week"] = df["ts"].dt.day_of_week.astype(int)
    df["month"] = df["ts"].dt.month.astype(int)
    df["is_weekend"] = (df["day_of_week"] >= 5).astype(int)
    df["is_peak_hour"] = (
        (df["is_weekend"] == 0)
        & ((df["hour_of_day"].between(7, 9)) | (df["hour_of_day"].between(16, 19)))
    ).astype(int)

    # Exact timestamp-based lags (NEVER row index shift)
    lookup = df[["route_id", "ts", "ridership"]].rename(columns={"ts": "lag_ts", "ridership": "lag_val"})

    for lag_hours, col_name in [(1, "lag_1h_ridership"), (24, "lag_24h_ridership"), (168, "lag_168h_ridership")]:
        probe = df[["route_id", "ts"]].copy()
        probe["lag_ts"] = probe["ts"] - pd.Timedelta(hours=lag_hours)
        merged = probe.merge(lookup, on=["route_id", "lag_ts"], how="left")
        df[col_name] = merged["lag_val"].values

    df["demand_trend_24h_vs_168h"] = df["lag_24h_ridership"] - df["lag_168h_ridership"]

    # Strictly causal expanding seasonal average (shifted by 1 within (route_id, hour_of_day, is_weekend))
    grp_cols = ["route_id", "hour_of_day", "is_weekend"]
    df["seasonal_avg_ridership"] = (
        df.groupby(grp_cols)["ridership"]
        .transform(lambda s: s.expanding().mean().shift(1))
    )

    # Prior observation count per route strictly before current timestamp
    df["prior_observation_count"] = df.groupby("route_id").cumcount().astype(int)

    # Join GTFS service & geographic features
    route_meta = {}
    for r in gtfs_routes:
        route_meta[r["id"]] = r

    def get_meta(rid: str, key: str, default: float = 0.0) -> float:
        r = route_meta.get(rid)
        if not r:
            return default
        return float(r.get(key, default) or default)

    def get_hourly_sched(row: pd.Series) -> float:
        r = route_meta.get(row["route_id"])
        if not r:
            return 0.0
        hd = r.get("hourly_departures", {})
        return float(hd.get(str(int(row["hour_of_day"])), 0))

    df["scheduled_trips_hour"] = df.apply(get_hourly_sched, axis=1)
    df["scheduled_trips_day"] = df.apply(
        lambda row: get_meta(row["route_id"], "scheduled_trips_weekend" if row["is_weekend"] == 1 else "scheduled_trips_weekday"),
        axis=1,
    )
    df["avg_trip_duration_min"] = df["route_id"].apply(lambda rid: get_meta(rid, "avg_trip_duration_min", 30.0))
    df["route_stop_count"] = df["route_id"].apply(lambda rid: get_meta(rid, "stop_count", 0.0))
    df["route_length_km"] = df["route_id"].apply(lambda rid: get_meta(rid, "route_length_km", 0.0))
    df["shared_stop_pct"] = df["route_id"].apply(lambda rid: get_meta(rid, "shared_stop_pct", 0.0))

    return df


def engineer_live_features(live_observations: pd.DataFrame) -> pd.DataFrame:
    """Aggregate GTFS-Realtime operational telemetry into hourly route features.

    This intentionally does not create passenger-demand labels: GTFS-Realtime vehicle,
    trip-update and alert feeds do not contain observed passenger counts.
    """
    if live_observations.empty:
        return pd.DataFrame()
    df = live_observations.copy()
    df["captured_at"] = pd.to_datetime(df["captured_at"], utc=True, errors="coerce")
    df = df.dropna(subset=["captured_at", "route_id"])
    df["hour"] = df["captured_at"].dt.floor("h")
    numeric = [
        c for c in ["vehicle_count", "trip_update_count", "avg_delay_seconds",
                    "max_delay_seconds", "active_alert_count", "load_proxy",
                    "avg_speed_kmh", "segment_speed_kmh", "speed_sample_count", "segment_speed_sample_count", "headway_proxy_seconds", "headway_sample_count"]
        if c in df.columns
    ]
    if not numeric:
        return pd.DataFrame()
    hourly = df.groupby(["hour", "route_id"], as_index=False)[numeric].mean()
    hourly = hourly.rename(columns={"hour": "timestamp"})
    hourly["source"] = "GTFS-REALTIME"
    hourly["demand_label_available"] = False
    return hourly
