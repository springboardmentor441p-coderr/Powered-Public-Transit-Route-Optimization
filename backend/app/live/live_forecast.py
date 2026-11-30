"""Live hourly boarding forecast builder using the frozen Step 5 pipeline.

Loads models/final_forecaster.joblib read-only via backend.app.forecasting,
never refits or modifies any model, and constructs the 22 model inputs using
live GTFS schedules, fixed route metadata, public holiday flags (covered
through 2027), and published lags <= ridership_client.published_through().
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from backend.app.data import clean_records
from backend.app.forecasting import (
    LAG_DAYS,
    load_frozen_model,
    model_input_features,
    model_version_label,
)
from backend.app.live import gtfs_client, ridership_client
from backend.app.live.env import NY_TZ, ScheduleUnavailableError, today_ny, tomorrow_ny
from src.build_matched_table import assign_time_band
from src.predict import EXTENDED_PUBLIC_HOLIDAYS

# Extended holiday registry covering December 2026 and all 2027 federal/NYC Transit holidays.
# Lives in backend/app/live/live_forecast.py so live forecasts treat upcoming holidays accurately
# without altering the 2026 historical study constants in src/predict.py.
LIVE_PUBLIC_HOLIDAYS: dict[str, str] = {
    **EXTENDED_PUBLIC_HOLIDAYS,
    "2027-01-01": "New Year's Day",
    "2027-01-18": "Martin Luther King Jr. Day",
    "2027-02-15": "Presidents' Day",
    "2027-05-31": "Memorial Day",
    "2027-06-18": "Juneteenth (Observed)",
    "2027-06-19": "Juneteenth",
    "2027-07-04": "Independence Day",
    "2027-07-05": "Independence Day (Observed)",
    "2027-09-06": "Labor Day",
    "2027-10-11": "Columbus Day / Indigenous Peoples' Day",
    "2027-11-11": "Veterans Day",
    "2027-11-25": "Thanksgiving Day",
    "2027-12-24": "Christmas Day (Observed)",
    "2027-12-25": "Christmas Day",
    "2027-12-31": "New Year's Day 2028 (Observed)",
}


def resolve_target_date(target_date: str) -> str:
    """Resolve 'today', 'tomorrow', or YYYY-MM-DD against America/New_York."""
    raw = target_date.strip().lower()
    t_today = today_ny()
    t_tomorrow = tomorrow_ny()
    if raw == "today":
        return t_today
    if raw == "tomorrow":
        return t_tomorrow
    try:
        parsed = pd.Timestamp(target_date).strftime("%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("target_date must be 'today', 'tomorrow', or YYYY-MM-DD.") from exc
    if parsed not in {t_today, t_tomorrow}:
        raise ValueError(
            f"Live forecasts only support today ({t_today}) and tomorrow ({t_tomorrow}) in New York."
        )
    return parsed


def _row_status(trips_running: float, lags_count: int) -> str:
    if trips_running <= 0:
        return "not available"
    if lags_count >= len(LAG_DAYS):
        return "normal"
    if lags_count >= 2:
        return "fewer past weeks"
    return "baseline not available"


def build_live_forecast(
    route: str,
    target_date: str,
    route_features: pd.DataFrame,
    valid_routes: set[str],
    cache_dir: Path | None = None,
) -> dict:
    """Generate an hourly forecast for one route on today or tomorrow (New York time)."""
    route_clean = route.strip()
    if route_clean not in valid_routes:
        raise ValueError(f"Route '{route_clean}' not found in the 41 Manhattan study routes.")

    resolved_date = resolve_target_date(target_date)
    now_utc = datetime.now(timezone.utc)
    now_local = now_utc.astimezone(NY_TZ)
    issued_at_utc = now_utc.isoformat(timespec="microseconds")
    issued_at_ny = now_local.isoformat(timespec="seconds")
    forecast_id = uuid.uuid4().hex[:12]

    pub_date = ridership_client.published_through(cache_dir=cache_dir)
    lag_dates = [
        (datetime.strptime(resolved_date, "%Y-%m-%d") - timedelta(days=k)).strftime(
            "%Y-%m-%d"
        )
        for k in LAG_DAYS
    ]
    allowed_lag_dates = [d for d in lag_dates if d <= pub_date]

    if allowed_lag_dates:
        ridership_df = ridership_client.fetch_window(
            min(allowed_lag_dates),
            max(allowed_lag_dates),
            cache_dir=cache_dir,
        )
        r_sub = ridership_df[ridership_df["route"] == route_clean]
        lookup = {
            (str(r.date), int(r.hour)): float(r.ridership)
            for r in r_sub.itertuples(index=False)
        }
        latest_used = max(allowed_lag_dates)
    else:
        lookup = {}
        latest_used = pub_date

    gtfs_meta: dict
    try:
        sched_all, holiday_sched, gtfs_meta = gtfs_client.get_schedule_for_date(
            resolved_date, cache_dir=cache_dir
        )
        schedule_available = True
        schedule_note = None
    except ScheduleUnavailableError as exc:
        gtfs_meta = gtfs_client.ensure_current_gtfs(cache_dir=cache_dir)
        sched_all = pd.DataFrame(
            [
                {
                    "route": route_clean,
                    "date": resolved_date,
                    "hour": h,
                    "trips_starting": 0,
                    "trips_running": 0,
                    "service_hours": 0.0,
                }
                for h in range(24)
            ]
        )
        holiday_sched = False
        schedule_available = False
        schedule_note = str(exc)

    r_sched = sched_all[sched_all["route"] == route_clean].copy()
    if r_sched.empty:
        r_sched = pd.DataFrame(
            [
                {
                    "route": route_clean,
                    "date": resolved_date,
                    "hour": h,
                    "trips_starting": 0,
                    "trips_running": 0,
                    "service_hours": 0.0,
                }
                for h in range(24)
            ]
        )

    r_sched = r_sched.sort_values("hour").reset_index(drop=True)
    dt_val = pd.Timestamp(resolved_date)
    r_sched["day_of_week"] = dt_val.day_name()
    r_sched["is_weekend"] = r_sched["day_of_week"].isin(["Saturday", "Sunday"])
    r_sched["is_public_holiday"] = resolved_date in LIVE_PUBLIC_HOLIDAYS
    r_sched["holiday_schedule"] = bool(holiday_sched)
    r_sched["is_storm"] = False
    r_sched["time_band"] = r_sched["hour"].apply(assign_time_band)
    r_sched["hour_sin"] = np.sin(2 * np.pi * r_sched["hour"] / 24.0).round(4)
    r_sched["hour_cos"] = np.cos(2 * np.pi * r_sched["hour"] / 24.0).round(4)

    r_sched = r_sched.merge(route_features, on="route", how="left")

    lag_cols = []
    for k, lag_d in zip(LAG_DAYS, lag_dates):
        col = f"lag_{k}d"
        lag_cols.append(col)
        if lag_d <= pub_date:
            r_sched[col] = [lookup.get((lag_d, int(h)), np.nan) for h in r_sched["hour"]]
        else:
            r_sched[col] = np.nan

    r_sched["lags_available_count"] = (
        r_sched[lag_cols].notnull().sum(axis=1).astype("int8")
    )
    mean_val = r_sched[lag_cols].mean(axis=1)
    r_sched["lag_mean_available"] = np.where(
        r_sched["lags_available_count"] >= 2, mean_val.round(2), np.nan
    )

    bundle = load_frozen_model()
    pipe = bundle["pipeline"]
    card = bundle["model_card"]
    feats = model_input_features(card)
    m_version = model_version_label(card)

    active_mask = r_sched["trips_running"] > 0
    r_sched["pred_boardings"] = np.nan
    if schedule_available and active_mask.any():
        preds = np.clip(pipe.predict(r_sched.loc[active_mask, feats]), 0.0, None)
        r_sched.loc[active_mask, "pred_boardings"] = np.round(preds, 2)

    r_sched["baseline_boardings"] = np.where(
        active_mask, r_sched["lag_mean_available"], np.nan
    )
    r_sched["status"] = [
        ("not available" if not schedule_available else _row_status(tr, lc))
        for tr, lc in zip(
            r_sched["trips_running"].astype(float),
            r_sched["lags_available_count"].astype(int),
        )
    ]
    r_sched["low_confidence"] = r_sched["status"] == "baseline not available"

    lags_used_days = [k for k, lag_d in zip(LAG_DAYS, lag_dates) if lag_d <= pub_date]
    lags_skipped_days = [k for k, lag_d in zip(LAG_DAYS, lag_dates) if lag_d > pub_date]
    delay_days = max(
        0,
        (datetime.strptime(today_ny(), "%Y-%m-%d") - datetime.strptime(pub_date, "%Y-%m-%d")).days,
    )

    active_rows = r_sched[active_mask] if schedule_available else r_sched.iloc[0:0]
    pred_daily = (
        round(float(active_rows["pred_boardings"].sum()), 1)
        if not active_rows.empty and active_rows["pred_boardings"].notna().any()
        else None
    )
    base_daily = (
        round(float(active_rows["baseline_boardings"].sum()), 1)
        if not active_rows.empty and active_rows["baseline_boardings"].notna().any()
        else None
    )
    sched_dep = (
        int(active_rows["trips_starting"].sum()) if not active_rows.empty else (0 if schedule_available else None)
    )
    day_status = (
        schedule_note
        if not schedule_available
        else (
            "not available"
            if active_rows.empty
            else str(active_rows["status"].iloc[0])
        )
    )

    hourly_cols = [
        "hour",
        "pred_boardings",
        "baseline_boardings",
        "trips_running",
        "trips_starting",
        "service_hours",
        "lags_available_count",
        "status",
        "low_confidence",
    ]
    return {
        "forecast_id": forecast_id,
        "route": route_clean,
        "target_date": resolved_date,
        "issued_at_utc": issued_at_utc,
        "issued_at_ny": issued_at_ny,
        "schedule_available": schedule_available,
        "status": day_status,
        "daily_totals": {
            "predicted_boardings": pred_daily,
            "baseline_boardings": base_daily,
            "scheduled_departures": sched_dep,
            "active_hours": int(len(active_rows)),
        },
        "information_policy": {
            "issue_time_utc": issued_at_utc,
            "issue_time_ny": issued_at_ny,
            "horizon": f"Service day {resolved_date} (America/New_York), hourly",
            "published_through": pub_date,
            "delay_days": delay_days,
            "latest_ridership_date_used": latest_used,
            "lags_used_days": lags_used_days,
            "lags_skipped_days": lags_skipped_days,
            "lags_summary": f"{len(lags_used_days)} of {len(LAG_DAYS)} past weeks ({', '.join(f'{k}d' for k in lags_used_days) or 'none'})",
            "gtfs_download_date": gtfs_meta["download_date"],
            "gtfs_sha256": gtfs_meta["sha256"],
            "model_version": m_version,
            "storm_flag_note": "Live storm flags are not available; is_storm is set to False.",
            "holiday_registry": "LIVE_PUBLIC_HOLIDAYS in backend/app/live/live_forecast.py (covers through 2027).",
        },
        "hourly": clean_records(r_sched[hourly_cols]),
    }
