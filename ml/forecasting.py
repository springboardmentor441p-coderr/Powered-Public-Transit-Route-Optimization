"""
Chronological Demand Forecasting training, evaluation, and inference module.
Implements:
1. Last-Period Baseline (lag_1h, fallback lag_24h)
2. Seasonal-Average Baseline (strictly causal expanding route+hour+weekend average)
3. Linear Regression (with median imputation + standard scaling)
4. Random Forest Regressor (primary candidate)
5. XGBoost Regressor (candidate)

Evaluates all models chronologically on identical eligible test observations using
MAE, RMSE, WAPE, prediction coverage, peak/off-peak error split, and route-level errors.
Selects final serving model strictly from validation MAE/RMSE without assuming complexity wins.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, root_mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBRegressor


NUMERIC_FEATURES = [
    "hour_of_day",
    "day_of_week",
    "month",
    "is_weekend",
    "is_peak_hour",
    "lag_1h_ridership",
    "lag_24h_ridership",
    "lag_168h_ridership",
    "seasonal_avg_ridership",
    "prior_observation_count",
    "demand_trend_24h_vs_168h",
    "scheduled_trips_hour",
    "scheduled_trips_day",
    "avg_trip_duration_min",
    "route_stop_count",
    "route_length_km",
    "shared_stop_pct",
]

CATEGORICAL_FEATURES = ["route_id"]


def compute_metrics(y_true: np.ndarray, y_pred: np.ndarray, total_eligible_universe: int) -> Dict[str, Any]:
    mask = ~np.isnan(y_pred) & ~np.isnan(y_true)
    n_pred = int(mask.sum())
    coverage_pct = round((n_pred / total_eligible_universe * 100.0) if total_eligible_universe > 0 else 0.0, 2)
    if n_pred == 0:
        return {
            "n_evaluated": 0,
            "prediction_coverage_pct": 0.0,
            "mae": None,
            "rmse": None,
            "wape": None,
        }
    yt = y_true[mask]
    yp = np.clip(y_pred[mask], 0.0, None)
    mae = float(mean_absolute_error(yt, yp))
    rmse = float(root_mean_squared_error(yt, yp))
    denom = float(np.sum(np.abs(yt)))
    wape = round(float(np.sum(np.abs(yt - yp)) / denom * 100.0), 2) if denom > 0 else None
    return {
        "n_evaluated": n_pred,
        "prediction_coverage_pct": coverage_pct,
        "mae": round(mae, 3),
        "rmse": round(rmse, 3),
        "wape": wape,
    }


def train_and_evaluate_models(
    feat_df: pd.DataFrame,
    artifacts_dir: str,
    dataset_version: str,
) -> Dict[str, Any]:
    os.makedirs(artifacts_dir, exist_ok=True)

    if feat_df.empty or len(feat_df) < 60:
        raise ValueError(
            f"Insufficient observations for chronological forecasting training (found {len(feat_df)} rows, need >= 60)."
        )

    df = feat_df.sort_values("ts").reset_index(drop=True)
    # Require at least lag_24h or seasonal_avg so baselines & models evaluate on same eligible rows
    eligible = df[df["lag_24h_ridership"].notna() | df["seasonal_avg_ridership"].notna()].copy()
    if len(eligible) < 40:
        eligible = df[df["prior_observation_count"] >= 1].copy()
    if len(eligible) < 30:
        raise ValueError("Insufficient eligible observations with historical lag features for chronological evaluation.")

    # Chronological 70% train / 15% validation / 15% test by timestamp quantiles
    unique_ts = np.sort(eligible["ts"].unique())
    if len(unique_ts) < 10:
        raise ValueError("Need at least 10 distinct timestamps for chronological train/val/test split.")

    t_train_end = unique_ts[int(len(unique_ts) * 0.70)]
    t_val_end = unique_ts[int(len(unique_ts) * 0.85)]

    train_df = eligible[eligible["ts"] <= t_train_end].copy()
    val_df = eligible[(eligible["ts"] > t_train_end) & (eligible["ts"] <= t_val_end)].copy()
    test_df = eligible[eligible["ts"] > t_val_end].copy()

    if train_df.empty or val_df.empty or test_df.empty:
        n = len(eligible)
        i1 = int(n * 0.70)
        i2 = int(n * 0.85)
        train_df = eligible.iloc[:i1].copy()
        val_df = eligible.iloc[i1:i2].copy()
        test_df = eligible.iloc[i2:].copy()

    X_train = train_df[NUMERIC_FEATURES + CATEGORICAL_FEATURES]
    y_train = train_df["ridership"].values
    X_val = val_df[NUMERIC_FEATURES + CATEGORICAL_FEATURES]
    y_val = val_df["ridership"].values
    X_test = test_df[NUMERIC_FEATURES + CATEGORICAL_FEATURES]
    y_test = test_df["ridership"].values

    # Baselines
    def last_period_pred(frame: pd.DataFrame) -> np.ndarray:
        return frame["lag_1h_ridership"].fillna(frame["lag_24h_ridership"]).values

    def seasonal_pred(frame: pd.DataFrame) -> np.ndarray:
        return frame["seasonal_avg_ridership"].fillna(frame["lag_24h_ridership"]).values

    # Common eligible mask across all baselines & models on test/val
    val_common_mask = ~np.isnan(last_period_pred(val_df)) & ~np.isnan(seasonal_pred(val_df))
    test_common_mask = ~np.isnan(last_period_pred(test_df)) & ~np.isnan(seasonal_pred(test_df))

    if val_common_mask.sum() == 0:
        val_common_mask = np.ones(len(val_df), dtype=bool)
    if test_common_mask.sum() == 0:
        test_common_mask = np.ones(len(test_df), dtype=bool)

    def build_preprocessor(scale: bool) -> ColumnTransformer:
        num_steps = [("imputer", SimpleImputer(strategy="median"))]
        if scale:
            num_steps.append(("scaler", StandardScaler()))
        return ColumnTransformer(
            transformers=[
                ("num", Pipeline(num_steps), NUMERIC_FEATURES),
                ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL_FEATURES),
            ]
        )

    candidates: Dict[str, Any] = {
        "Linear Regression": Pipeline([
            ("prep", build_preprocessor(scale=True)),
            ("model", LinearRegression()),
        ]),
        "Random Forest Regressor": Pipeline([
            ("prep", build_preprocessor(scale=False)),
            ("model", RandomForestRegressor(n_estimators=120, max_depth=14, min_samples_leaf=3, random_state=42, n_jobs=-1)),
        ]),
        "XGBoost Regressor": Pipeline([
            ("prep", build_preprocessor(scale=False)),
            ("model", XGBRegressor(n_estimators=150, max_depth=6, learning_rate=0.07, subsample=0.85, colsample_bytree=0.85, random_state=42, n_jobs=-1)),
        ]),
    }

    trained_models: Dict[str, Any] = {}
    results: List[Dict[str, Any]] = []

    # Evaluate baselines on identical common slice
    for b_name, fn in [("Last-Period Baseline", last_period_pred), ("Seasonal-Average Baseline", seasonal_pred)]:
        val_p = fn(val_df)
        test_p = fn(test_df)
        val_m = compute_metrics(y_val[val_common_mask], val_p[val_common_mask], int(val_common_mask.sum()))
        test_m = compute_metrics(y_test[test_common_mask], test_p[test_common_mask], int(test_common_mask.sum()))
        results.append({
            "model_name": b_name,
            "is_baseline": True,
            "val_metrics": val_m,
            "test_metrics": test_m,
        })

    # Fit & evaluate ML models
    for name, pipe in candidates.items():
        pipe.fit(X_train, y_train)
        trained_models[name] = pipe
        val_p = pipe.predict(X_val)
        test_p = pipe.predict(X_test)
        val_m = compute_metrics(y_val[val_common_mask], val_p[val_common_mask], int(val_common_mask.sum()))
        test_m = compute_metrics(y_test[test_common_mask], test_p[test_common_mask], int(test_common_mask.sum()))
        results.append({
            "model_name": name,
            "is_baseline": False,
            "val_metrics": val_m,
            "test_metrics": test_m,
        })

    # Select best trainable model strictly by lowest Validation MAE (tiebreak RMSE)
    ml_results = [r for r in results if not r["is_baseline"] and r["val_metrics"]["mae"] is not None]
    best_ml = min(ml_results, key=lambda r: (r["val_metrics"]["mae"], r["val_metrics"]["rmse"]))
    selected_name = best_ml["model_name"]
    selected_pipe = trained_models[selected_name]

    # Compare vs best baseline
    baseline_results = [r for r in results if r["is_baseline"] and r["val_metrics"]["mae"] is not None]
    best_baseline = min(baseline_results, key=lambda r: r["val_metrics"]["mae"]) if baseline_results else None

    # Compute empirical conformal residual intervals strictly from out-of-sample VALIDATION residuals
    val_preds = np.clip(selected_pipe.predict(X_val), 0.0, None)
    val_abs_err = np.abs(y_val - val_preds)
    val_peak_mask = (val_df["is_peak_hour"] == 1).values
    global_q50 = float(np.quantile(val_abs_err, 0.50)) if len(val_abs_err) > 0 else 0.0
    global_q90 = float(np.quantile(val_abs_err, 0.90)) if len(val_abs_err) > 0 else 0.0
    peak_q50 = float(np.quantile(val_abs_err[val_peak_mask], 0.50)) if val_peak_mask.sum() >= 10 else global_q50
    peak_q90 = float(np.quantile(val_abs_err[val_peak_mask], 0.90)) if val_peak_mask.sum() >= 10 else global_q90
    offpeak_q50 = float(np.quantile(val_abs_err[~val_peak_mask], 0.50)) if (~val_peak_mask).sum() >= 10 else global_q50
    offpeak_q90 = float(np.quantile(val_abs_err[~val_peak_mask], 0.90)) if (~val_peak_mask).sum() >= 10 else global_q90

    residual_calibration = {
        "method": "Split-conformal empirical absolute residual quantiles calibrated strictly on chronological validation split",
        "peak_q50": round(peak_q50, 2),
        "peak_q90": round(peak_q90, 2),
        "off_peak_q50": round(offpeak_q50, 2),
        "off_peak_q90": round(offpeak_q90, 2),
        "global_q90": round(global_q90, 2),
    }

    # Extract feature importances (aggregate one-hot route_id features into single 'route_id' group)
    feature_importances: List[Dict[str, Any]] = []
    try:
        prep = selected_pipe.named_steps["prep"]
        est = selected_pipe.named_steps["model"]
        feat_names = prep.get_feature_names_out()
        if hasattr(est, "feature_importances_"):
            raw_imp = est.feature_importances_
        elif hasattr(est, "coef_"):
            raw_imp = np.abs(est.coef_)
        else:
            raw_imp = np.zeros(len(feat_names))

        grouped_imp: Dict[str, float] = {}
        for fname, val in zip(feat_names, raw_imp):
            if fname.startswith("num__"):
                key = fname[len("num__"):]
            elif fname.startswith("cat__route_id"):
                key = "route_id (encoded)"
            else:
                key = fname
            grouped_imp[key] = grouped_imp.get(key, 0.0) + float(val)

        total_imp = sum(grouped_imp.values()) or 1.0
        feature_importances = [
            {"feature": k, "importance_pct": round(v / total_imp * 100.0, 2)}
            for k, v in sorted(grouped_imp.items(), key=lambda x: -x[1])[:12]
        ]
    except Exception:
        feature_importances = []

    # Model hyperparameter & regime analysis for transparent val-vs-test comparison
    rf_entry = next((r for r in results if r["model_name"] == "Random Forest Regressor"), None)
    xgb_entry = next((r for r in results if r["model_name"] == "XGBoost Regressor"), None)
    val_mean = float(np.mean(y_val)) if len(y_val) > 0 else 0.0
    test_mean = float(np.mean(y_test)) if len(y_test) > 0 else 0.0
    val_weekend_pct = round(float(val_df["is_weekend"].mean() * 100.0), 1) if len(val_df) > 0 else 0.0
    test_weekend_pct = round(float(test_df["is_weekend"].mean() * 100.0), 1) if len(test_df) > 0 else 0.0

    regime_note = (
        f"Validation window ({val_weekend_pct}% weekend hours, mean {val_mean:.1f} boardings/hr) and "
        f"Test window ({test_weekend_pct}% weekend hours, mean {test_mean:.1f} boardings/hr) span distinct weekday/weekend mixes. "
        "Model selection strictly obeys lowest Validation MAE without peeking at Test scores."
    )
    if rf_entry and xgb_entry:
        regime_note += (
            f" Validation MAE: XGBoost {xgb_entry['val_metrics']['mae']} vs Random Forest {rf_entry['val_metrics']['mae']}; "
            f"Held-out Test MAE: Random Forest {rf_entry['test_metrics']['mae']} vs XGBoost {xgb_entry['test_metrics']['mae']}."
        )

    selected_est = selected_pipe.named_steps["model"]
    hyperparams = {
        k: v
        for k, v in selected_est.get_params().items()
        if isinstance(v, (int, float, str, bool)) and k in {
            "n_estimators", "max_depth", "learning_rate", "subsample", "colsample_bytree",
            "min_samples_leaf", "random_state", "fit_intercept",
        }
    }

    # Compute peak/off-peak and route-level errors on test set for selected model
    test_preds = np.clip(selected_pipe.predict(X_test), 0.0, None)
    eval_test_df = test_df.copy()
    eval_test_df["predicted"] = test_preds
    eval_test_df["abs_err"] = np.abs(eval_test_df["ridership"] - eval_test_df["predicted"])

    peak_mask = eval_test_df["is_peak_hour"] == 1
    peak_metrics = compute_metrics(
        eval_test_df.loc[peak_mask, "ridership"].values,
        eval_test_df.loc[peak_mask, "predicted"].values,
        int(peak_mask.sum()),
    )
    offpeak_metrics = compute_metrics(
        eval_test_df.loc[~peak_mask, "ridership"].values,
        eval_test_df.loc[~peak_mask, "predicted"].values,
        int((~peak_mask).sum()),
    )

    route_errors = []
    for rid, grp in eval_test_df.groupby("route_id"):
        m = compute_metrics(grp["ridership"].values, grp["predicted"].values, len(grp))
        route_errors.append({
            "route_id": str(rid),
            "route_short_name": str(grp["route_short_name"].iloc[0]),
            "n_test_rows": len(grp),
            "mean_actual": round(float(grp["ridership"].mean()), 2),
            "mean_predicted": round(float(grp["predicted"].mean()), 2),
            "mae": m["mae"],
            "rmse": m["rmse"],
            "wape": m["wape"],
        })
    route_errors.sort(key=lambda x: (x["mae"] or 0.0), reverse=True)

    # Sample actual vs predicted series for frontend visualization (last 240 test observations)
    sample_series = [
        {
            "timestamp": row["ts"].isoformat(),
            "route_id": row["route_id"],
            "route_short_name": row["route_short_name"],
            "actual_ridership": round(float(row["ridership"]), 2),
            "predicted_ridership": round(float(row["predicted"]), 2),
            "is_peak_hour": int(row["is_peak_hour"]),
        }
        for _, row in eval_test_df.tail(240).iterrows()
    ]

    model_version = f"rr-demand-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    model_path = os.path.join(artifacts_dir, "demand_model.joblib")
    joblib.dump(selected_pipe, model_path)

    evaluation_report = {
        "model_version": model_version,
        "dataset_version": dataset_version,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "selected_model": selected_name,
        "selection_criterion": "Lowest validation MAE (tiebreak: validation RMSE) across identical eligible observations",
        "beats_best_baseline_on_val": bool(
            best_baseline is None or best_ml["val_metrics"]["mae"] <= best_baseline["val_metrics"]["mae"]
        ),
        "feature_config": {
            "numeric_features": NUMERIC_FEATURES,
            "categorical_features": CATEGORICAL_FEATURES,
            "total_input_features": len(NUMERIC_FEATURES) + len(CATEGORICAL_FEATURES),
            "hyperparameters": hyperparams,
        },
        "feature_importances": feature_importances,
        "residual_calibration": residual_calibration,
        "split_regime_analysis": {
            "val_mean_ridership": round(val_mean, 2),
            "test_mean_ridership": round(test_mean, 2),
            "val_weekend_share_pct": val_weekend_pct,
            "test_weekend_share_pct": test_weekend_pct,
            "explanation": regime_note,
        },
        "split_windows": {
            "train_rows": int(len(train_df)),
            "val_rows": int(len(val_df)),
            "test_rows": int(len(test_df)),
            "train_start": str(train_df["ts"].min().isoformat()),
            "train_end": str(train_df["ts"].max().isoformat()),
            "val_start": str(val_df["ts"].min().isoformat()),
            "val_end": str(val_df["ts"].max().isoformat()),
            "test_start": str(test_df["ts"].min().isoformat()),
            "test_end": str(test_df["ts"].max().isoformat()),
        },
        "model_comparisons": results,
        "selected_test_metrics": best_ml["test_metrics"],
        "peak_vs_offpeak_test": {
            "peak": peak_metrics,
            "off_peak": offpeak_metrics,
        },
        "route_level_errors": route_errors,
        "test_actual_vs_predicted": sample_series,
        "monitoring_status": {
            "continuous_drift_monitoring": False,
            "status_note": "Offline batch evaluation only; automated live production drift telemetry is not configured.",
        },
        "limitations": [
            "Forecasts require valid GTFS schedule alignment and prior hourly ridership history; routes without historical lag features are marked unsupported.",
            "External disruption factors (weather, construction detours, special events, public holidays) are not present in MTA ridership or GTFS tables.",
            "Validation vs test regime shifts (weekday vs weekend composition) can invert narrow MAE margins between Random Forest and XGBoost; model selection strictly excludes test-set peeking.",
            "Continuous live production drift monitoring is not active; retrain manually after importing new dataset slices.",
        ],
    }

    with open(os.path.join(artifacts_dir, "evaluation_report.json"), "w", encoding="utf-8") as f:
        json.dump(evaluation_report, f, indent=2)

    return evaluation_report


def generate_route_forecast(
    feat_df: pd.DataFrame,
    artifacts_dir: str,
    route_id: str,
    issue_time_iso: Optional[str] = None,
    horizon_hours: int = 24,
    route_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Generate strictly causal, leakage-free forecasts for a specific route starting after issue_time_iso.
    """
    model_path = os.path.join(artifacts_dir, "demand_model.joblib")
    eval_path = os.path.join(artifacts_dir, "evaluation_report.json")
    if not os.path.exists(model_path) or not os.path.exists(eval_path):
        return {
            "supported": False,
            "reason": "No trained demand forecasting model artifact is currently available. Train models first.",
        }

    with open(eval_path, "r", encoding="utf-8") as f:
        eval_meta = json.load(f)

    route_rows = feat_df[feat_df["route_id"] == route_id].sort_values("ts").copy()
    if route_rows.empty:
        return {
            "supported": False,
            "route_id": route_id,
            "reason": "Route has zero matched historical ridership observations in the active dataset.",
        }

    if len(route_rows) < 24:
        return {
            "supported": False,
            "route_id": route_id,
            "reason": f"Insufficient historical observations ({len(route_rows)} hours); minimum 24 hours required for reliable lag conditioning.",
        }

    pipe = joblib.load(model_path)
    route_rows["ts_dt"] = pd.to_datetime(route_rows["timestamp"], utc=True)

    if issue_time_iso == "latest":
        cutoff = route_rows["ts_dt"].max()
    elif issue_time_iso:
        cutoff = pd.to_datetime(issue_time_iso, utc=True)
    else:
        # Default cutoff: hold back final horizon_hours (capped to <=25% of observations) so actuals vs predicted can be evaluated
        cutoff = route_rows["ts_dt"].max() - pd.Timedelta(hours=min(horizon_hours, max(6, len(route_rows) // 4)))

    pre_cutoff = route_rows[route_rows["ts_dt"] <= cutoff].copy()
    if pre_cutoff.empty:
        pre_cutoff = route_rows.head(24).copy()
        cutoff = pre_cutoff["ts_dt"].max()

    history = pre_cutoff.tail(48)
    target_window = route_rows[(route_rows["ts_dt"] > cutoff) & (route_rows["ts_dt"] <= cutoff + pd.Timedelta(hours=horizon_hours))]
    actuals_by_utc = target_window.set_index("ts_dt")["ridership"].to_dict() if not target_window.empty else {}

    # Strict pre-cutoff observed series (ZERO access to post-cutoff observations!)
    observed_lookup = pre_cutoff.set_index("ts_dt")["ridership"].to_dict()
    recursive_lookup: Dict[pd.Timestamp, float] = dict(observed_lookup)
    latest = pre_cutoff.iloc[-1]
    cutoff_ny = cutoff.tz_convert("America/New_York")

    hourly_departures = (route_meta or {}).get("hourly_departures", {})
    sched_wkday = float((route_meta or {}).get("scheduled_trips_weekday", latest["scheduled_trips_day"]) or 0)
    sched_wkend = float((route_meta or {}).get("scheduled_trips_weekend", sched_wkday) or 0)
    avg_dur = float((route_meta or {}).get("avg_trip_duration_min", latest["avg_trip_duration_min"]) or 30.0)
    stop_cnt = float((route_meta or {}).get("stop_count", latest["route_stop_count"]) or 0.0)
    length_km = float((route_meta or {}).get("route_length_km", latest["route_length_km"]) or 0.0)
    shared_pct = float((route_meta or {}).get("shared_stop_pct", latest["shared_stop_pct"]) or 0.0)

    calib = eval_meta.get("residual_calibration", {})
    peak_q90 = float(calib.get("peak_q90", 0.0) or 0.0)
    peak_q50 = float(calib.get("peak_q50", 0.0) or 0.0)
    offpeak_q90 = float(calib.get("off_peak_q90", 0.0) or 0.0)
    offpeak_q50 = float(calib.get("off_peak_q50", 0.0) or 0.0)

    forecasts: List[Dict[str, Any]] = []
    for h_step in range(1, horizon_hours + 1):
        fts = cutoff_ny + pd.Timedelta(hours=h_step)
        fts_utc = fts.tz_convert("UTC")
        is_wkend = 1 if fts.day_of_week >= 5 else 0
        is_peak = 1 if (fts.day_of_week < 5 and (7 <= fts.hour <= 9 or 16 <= fts.hour <= 19)) else 0

        # Strictly causal lags: only pre-cutoff observations or prior recursive step predictions
        lag_1h = recursive_lookup.get(fts_utc - pd.Timedelta(hours=1), np.nan)
        lag_24h = observed_lookup.get(fts_utc - pd.Timedelta(hours=24), np.nan)
        lag_168h = observed_lookup.get(fts_utc - pd.Timedelta(hours=168), np.nan)

        seasonal_subset = pre_cutoff[
            (pre_cutoff["hour_of_day"] == fts.hour)
            & (pre_cutoff["is_weekend"] == is_wkend)
        ]["ridership"]
        seasonal_val = float(seasonal_subset.mean()) if not seasonal_subset.empty else float(pre_cutoff["ridership"].mean())

        sched_hr = float(hourly_departures.get(str(fts.hour), latest["scheduled_trips_hour"])) if hourly_departures else float(latest["scheduled_trips_hour"])
        sched_day = sched_wkend if (is_wkend == 1 and sched_wkend > 0) else sched_wkday

        row_dict = {
            "route_id": route_id,
            "hour_of_day": fts.hour,
            "day_of_week": fts.day_of_week,
            "month": fts.month,
            "is_weekend": is_wkend,
            "is_peak_hour": is_peak,
            "lag_1h_ridership": lag_1h,
            "lag_24h_ridership": lag_24h,
            "lag_168h_ridership": lag_168h,
            "seasonal_avg_ridership": seasonal_val,
            "prior_observation_count": int(latest["prior_observation_count"]) + h_step,
            "demand_trend_24h_vs_168h": (lag_24h - lag_168h) if pd.notna(lag_24h) and pd.notna(lag_168h) else np.nan,
            "scheduled_trips_hour": sched_hr,
            "scheduled_trips_day": sched_day,
            "avg_trip_duration_min": avg_dur,
            "route_stop_count": stop_cnt,
            "route_length_km": length_km,
            "shared_stop_pct": shared_pct,
        }
        step_df = pd.DataFrame([row_dict])
        pred_val = float(np.clip(pipe.predict(step_df[NUMERIC_FEATURES + CATEGORICAL_FEATURES])[0], 0.0, None))
        recursive_lookup[fts_utc] = pred_val

        band90 = peak_q90 if is_peak == 1 else offpeak_q90
        band50 = peak_q50 if is_peak == 1 else offpeak_q50
        actual_val = actuals_by_utc.get(fts_utc)

        forecasts.append({
            "timestamp": fts.isoformat(),
            "predicted_ridership": round(pred_val, 2),
            "baseline_seasonal_ridership": round(seasonal_val, 2),
            "lower_90": round(max(0.0, pred_val - band90), 2) if calib else None,
            "upper_90": round(pred_val + band90, 2) if calib else None,
            "lower_50": round(max(0.0, pred_val - band50), 2) if calib else None,
            "upper_50": round(pred_val + band50, 2) if calib else None,
            "actual_ridership": round(float(actual_val), 2) if actual_val is not None and pd.notna(actual_val) else None,
            "category": "PREDICTED",
            "horizon_step_hours": h_step,
        })

    # Compute realized window accuracy when holdout actuals exist
    matched_fc = [f for f in forecasts if f["actual_ridership"] is not None]
    window_metrics = None
    if matched_fc:
        yt = np.array([f["actual_ridership"] for f in matched_fc], dtype=float)
        yp = np.array([f["predicted_ridership"] for f in matched_fc], dtype=float)
        yb = np.array([f["baseline_seasonal_ridership"] for f in matched_fc], dtype=float)
        ml_m = compute_metrics(yt, yp, len(matched_fc))
        base_m = compute_metrics(yt, yb, len(matched_fc))
        window_metrics = {
            "n_actuals": len(matched_fc),
            "model_mae": ml_m["mae"],
            "model_rmse": ml_m["rmse"],
            "model_wape": ml_m["wape"],
            "baseline_mae": base_m["mae"],
            "baseline_wape": base_m["wape"],
        }

    history_out = [
        {
            "timestamp": str(row["timestamp"]),
            "actual_ridership": round(float(row["ridership"]), 2),
            "category": "OBSERVED",
        }
        for _, row in history.iterrows()
    ]

    route_eval_row = next(
        (r for r in eval_meta.get("route_level_errors", []) if r.get("route_id") == route_id),
        None,
    )

    return {
        "supported": True,
        "route_id": route_id,
        "route_short_name": str(route_rows["route_short_name"].iloc[0]),
        "model_version": eval_meta["model_version"],
        "trained_at": eval_meta.get("trained_at"),
        "selected_model": eval_meta["selected_model"],
        "feature_config": eval_meta.get("feature_config"),
        "residual_calibration": calib or None,
        "issue_mode": "latest" if issue_time_iso == "latest" else ("live_current_time" if cutoff > route_rows["ts_dt"].max() else "holdout"),
        "forecast_issue_time": cutoff.isoformat(),
        "input_availability_cutoff": cutoff.isoformat(),
        "prediction_mode": "strictly_causal_recursive_horizon",
        "prediction_horizon_hours": horizon_hours,
        "history": history_out,
        "forecasts": forecasts,
        "window_metrics": window_metrics,
        "route_test_metrics": route_eval_row,
        "model_test_metrics": eval_meta["selected_test_metrics"],
    }
