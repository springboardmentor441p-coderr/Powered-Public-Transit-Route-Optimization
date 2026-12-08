"""
backend/routers/forecasts.py
============================
GET /api/forecasts
Validated ML model predictions, Option 2 missing-history policy,
status/reason_code metadata, and zero future-actual leakage.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

import joblib
import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Query

from backend.config import settings
from backend.database import duckdb_repo
from backend.schemas import ForecastDataPoint, ForecastsResponse
from src.models import (
    BoardingFeatureEngineer,
    _wape,
    baseline_seasonal_mean,
    compute_metrics,
)

router = APIRouter(prefix="/forecasts", tags=["forecasts"])

# Cache loaded joblib pipelines by (experiment, artifact_path)
_MODEL_CACHE: dict[tuple[str, str], Any] = {}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_training_metrics() -> dict:
    metrics_path = settings.MODELS_DIR / "training_metrics.json"
    if not metrics_path.exists():
        return {}
    try:
        with open(metrics_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _load_pipeline(exp_key: str, preferred_model: Optional[str] = None) -> tuple[Optional[Any], str]:
    """Load the best available trained sklearn Pipeline for the given experiment."""
    candidates: list[str] = []
    for name in [preferred_model, "xgboost", "random_forest", "gradient_boosting", "ridge_pooled"]:
        if name and name not in candidates:
            candidates.append(name)

    for model_name in candidates:
        path = settings.MODELS_DIR / f"{exp_key}_{model_name}.joblib"
        if path.exists():
            cache_key = (exp_key, str(path))
            if cache_key not in _MODEL_CACHE:
                _MODEL_CACHE[cache_key] = joblib.load(path)
            return _MODEL_CACHE[cache_key], model_name

    return None, "seasonal_mean_fallback"


def generate_route_forecasts(
    route: str,
    experiment: str = "matched_service",
    as_of_date: Optional[date] = None,
    reporting_delay_days: Optional[int] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
) -> ForecastsResponse:
    """
    Build leakage-free forecasts for a route with Option 2 missing-history
    policy and explicit status/reason_code metadata.
    """
    metrics_json = _load_training_metrics()
    exp_key = "matched_service" if experiment == "matched_service" else "demand_only"
    exp_data = metrics_json.get(exp_key, {})
    meta = metrics_json.get("metadata", {})
    models_metrics = exp_data.get("models", {})

    best_model_name = exp_data.get("route_level_test", {}).get("best_model")
    if not best_model_name and models_metrics:
        best_model_name = min(
            models_metrics,
            key=lambda k: models_metrics[k].get("test", {}).get("rmse", float("inf")),
        )

    include_service = exp_key == "matched_service"
    table_name = "route_profiles" if include_service else "boardings_clean"
    df = duckdb_repo.get_table(table_name)
    if df is None:
        raise HTTPException(status_code=404, detail=f"Processed table {table_name}.parquet not found")

    route_col = "route" if "route" in df.columns else "route_short_name"
    df[route_col] = df[route_col].astype(str)
    r_df = df[df[route_col] == str(route)].copy()

    if r_df.empty:
        raise HTTPException(status_code=404, detail=f"No data for route '{route}'")

    if "route" not in r_df.columns:
        r_df["route"] = r_df[route_col].astype(str)
    r_df["service_date"] = pd.to_datetime(r_df["service_date"]).dt.date
    r_df["rides"] = pd.to_numeric(r_df["rides"], errors="coerce").fillna(0)
    if include_service:
        for col in ["scheduled_trips", "scheduled_service_hours"]:
            r_df[col] = pd.to_numeric(r_df[col], errors="coerce").fillna(0)

    r_df = r_df.sort_values("service_date").reset_index(drop=True)

    # Reporting delay / as-of leakage gate:
    # When as_of_date is supplied, hide actuals after latest_available_date
    # BEFORE lag feature engineering so future rides can never leak into lags.
    delay_days = (
        int(reporting_delay_days)
        if reporting_delay_days is not None
        else int(meta.get("release_delay_days", 0))
    )
    latest_available: Optional[date] = None
    if as_of_date is not None:
        latest_available = as_of_date - timedelta(days=max(0, delay_days))
        visible_mask = r_df["service_date"] <= latest_available
        r_df_for_fe = r_df.copy()
        r_df_for_fe.loc[~visible_mask, "rides"] = np.nan
    else:
        max_hist_date = r_df["service_date"].max()
        latest_available = (
            max_hist_date - timedelta(days=max(0, delay_days))
            if max_hist_date is not None
            else None
        )
        r_df_for_fe = r_df

    exclude_lag1 = bool(meta.get("exclude_lag1", False)) or (delay_days >= 2)
    fe = BoardingFeatureEngineer(
        include_service=include_service,
        exclude_lag1=exclude_lag1,
        release_delay_days=delay_days,
    )
    feat_df = fe.build(r_df_for_fe)

    default_start = date(2026, 6, 1) if include_service else date(2026, 5, 1)
    start_bound = date_from or default_start
    end_bound = date_to or as_of_date

    mask = feat_df["service_date"] >= start_bound
    if end_bound is not None:
        mask = mask & (feat_df["service_date"] <= end_bound)

    if mask.any():
        test_feat = feat_df[mask].copy()
    elif as_of_date is not None:
        test_feat = feat_df.iloc[0:0].copy()
    else:
        test_feat = feat_df.tail(60).copy()
    test_feat = test_feat.sort_values("service_date").reset_index(drop=True)

    # Real model inference (with seasonal baseline fallback only if artifacts missing)
    pipe, loaded_model_name = _load_pipeline(exp_key, preferred_model=best_model_name)
    if pipe is not None:
        X_test = test_feat[fe.feature_columns]
        raw_preds = np.clip(pipe.predict(X_test), 0, None)
    else:
        raw_preds = np.clip(baseline_seasonal_mean(test_feat), 0, None)

    pooled = (
        models_metrics.get(loaded_model_name, {}).get("test")
        or (best_model_name and models_metrics.get(best_model_name, {}).get("test"))
        or (next(iter(models_metrics.values()), {}).get("test") if models_metrics else None)
    )

    pts: list[ForecastDataPoint] = []
    eval_actuals: list[float] = []
    eval_preds: list[float] = []

    for idx, row in test_feat.iterrows():
        svc_date = row["service_date"]
        row_status = str(row.get("forecast_status", "ok"))
        row_reason = str(row.get("forecast_reason_code", "COMPLETE_LAG_HISTORY"))

        # Withhold forecast when Option 2 finds no donor or required lags are missing
        if row_status == "insufficient_history":
            pred_val: Optional[float] = None
        else:
            pred_val = round(float(raw_preds[idx]), 1)

        if pipe is None and row_status == "ok":
            row_status = "fallback"
            row_reason = "SEASONAL_BASELINE_ARTIFACT_MISSING"

        actual_revealed = True
        actual_val: Optional[float] = float(row["rides"]) if pd.notna(row["rides"]) else None
        if as_of_date is not None and latest_available is not None and svc_date > latest_available:
            actual_revealed = False
            actual_val = None

        if actual_val is not None and pred_val is not None:
            eval_actuals.append(actual_val)
            eval_preds.append(pred_val)

        lag7 = float(row["lag_7d"]) if pd.notna(row.get("lag_7d")) else None
        seasonal = (
            round(float(row["seasonal_mean_lag"]), 1)
            if pd.notna(row.get("seasonal_mean_lag"))
            else None
        )
        r28 = (
            round(float(row["rides_28_days_before"]), 1)
            if pd.notna(row.get("rides_28_days_before"))
            else None
        )
        r28_avail = int(row.get("rides_28_days_before_available", 0))

        pts.append(
            ForecastDataPoint(
                service_date=str(svc_date),
                daytype=str(row.get("daytype", "W")),
                actual_rides=actual_val,
                predicted_rides=pred_val,
                lag_7d=lag7,
                seasonal_mean=seasonal,
                rides_28_days_before=r28,
                rides_28_days_before_available=r28_avail,
                status=row_status,
                reason_code=row_reason,
                actual_revealed=actual_revealed,
            )
        )

    # Overall forecast status & reason_code summary
    point_statuses = {p.status for p in pts}
    if not pts or point_statuses == {"insufficient_history"}:
        overall_status = "insufficient_history"
        overall_reason = "NO_DONOR_OR_REQUIRED_LAGS_MISSING"
    elif "fallback" in point_statuses or "insufficient_history" in point_statuses:
        overall_status = "fallback"
        overall_reason = (
            "OPTION2_DONOR_28D_FILLED"
            if any(p.reason_code == "OPTION2_DONOR_28D_FILLED" for p in pts)
            else "PARTIAL_LAG_HISTORY_FALLBACK"
        )
    else:
        overall_status = "ok"
        overall_reason = "COMPLETE_LAG_HISTORY"

    if eval_actuals:
        actual_np = np.array(eval_actuals, dtype=float)
        pred_np = np.array(eval_preds, dtype=float)
        m = compute_metrics(actual_np, pred_np, label=str(route))
        route_m = {
            "model_used": loaded_model_name,
            "n_test_observations": len(eval_actuals),
            "n_withheld": sum(1 for p in pts if p.predicted_rides is None),
            "route_mae": round(m["mae"], 1),
            "route_rmse": round(m["rmse"], 1),
            "route_wape": round(m["wape"], 4) if m["wape"] is not None else None,
            "wape_available": _wape(actual_np, pred_np) is not None,
        }
    else:
        route_m = {
            "model_used": loaded_model_name,
            "n_test_observations": 0,
            "n_withheld": sum(1 for p in pts if p.predicted_rides is None),
            "route_mae": None,
            "route_rmse": None,
            "route_wape": None,
            "wape_available": False,
        }

    if not pooled:
        pooled = {
            "label": f"{loaded_model_name}_route_fallback",
            "n": route_m["n_test_observations"],
            "mae": route_m["route_mae"] or 0.0,
            "rmse": route_m["route_rmse"] or 0.0,
            "wape": route_m["route_wape"],
        }

    delay_text = (
        f"Operational {delay_days}-day reporting delay (actuals revealed for service_date <= {latest_available})"
        if as_of_date is not None and latest_available is not None
        else meta.get(
            "release_delay_assumption",
            "Retrospective experiment (complete lag_1d history available)",
        )
    )

    return ForecastsResponse(
        route=str(route),
        status=overall_status,
        reason_code=overall_reason,
        model_version=metrics_json.get("artifact_version", "2.0.0"),
        issued_at=_utc_now_iso(),
        latest_available_date=str(latest_available) if latest_available is not None else None,
        release_delay_assumption=delay_text,
        pooled_metrics=pooled,
        route_metrics=route_m,
        data_points=pts,
    )


@router.get("", response_model=ForecastsResponse)
def get_forecasts(
    route: str = Query(..., description="Route ID to retrieve forecasts for (e.g. 20, 66, X49)"),
    experiment: str = Query("matched_service", description="Experiment: 'matched_service' or 'demand_only'"),
    as_of_date: Optional[str] = Query(None, description="Optional issue date YYYY-MM-DD (prevents future actuals leakage)"),
    reporting_delay_days: Optional[int] = Query(None, ge=0, le=30, description="Reporting delay in days when as_of_date is provided"),
) -> ForecastsResponse:
    parsed_as_of: Optional[date] = None
    if as_of_date:
        try:
            parsed_as_of = date.fromisoformat(as_of_date)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid as_of_date format; expected YYYY-MM-DD")

    return generate_route_forecasts(
        route=route,
        experiment=experiment,
        as_of_date=parsed_as_of,
        reporting_delay_days=reporting_delay_days,
    )
