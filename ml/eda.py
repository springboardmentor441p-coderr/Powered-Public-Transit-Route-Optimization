"""
Exploratory Data Analysis (EDA) module for RouteRanker.
Computes actual network, service, demand, missingness, peak, and overlap statistics
for interactive Plotly charts on the frontend.
"""

from __future__ import annotations

from typing import Any, Dict, List
import numpy as np
import pandas as pd


def compute_eda_report(
    gtfs_data: Dict[str, Any],
    obs_df: pd.DataFrame,
    ridership_quality: Dict[str, Any],
) -> Dict[str, Any]:
    routes = gtfs_data["routes"]
    stops = gtfs_data["stops"]
    overlap_edges = gtfs_data.get("overlap_edges", [])

    # Service structure summaries
    route_service_summary = sorted(
        [
            {
                "route_id": r["id"],
                "route_short_name": r["route_short_name"],
                "scheduled_trips_weekday": r["scheduled_trips_weekday"],
                "scheduled_service_hours_weekday": r["scheduled_service_hours_weekday"],
                "stop_count": r["stop_count"],
                "route_length_km": r["route_length_km"],
                "shared_stop_pct": r["shared_stop_pct"],
                "service_frequency_per_hour": r["service_frequency_per_hour"],
            }
            for r in routes
        ],
        key=lambda x: x["scheduled_trips_weekday"],
        reverse=True,
    )

    if obs_df.empty:
        return {
            "capability_level": "gtfs_only",
            "dataset_summary": {
                "routes": len(routes),
                "stops": len(stops),
                "scheduled_trips_weekday": sum(r["scheduled_trips_weekday"] for r in routes),
                "observed_rows": 0,
                "observed_coverage_pct": 0.0,
            },
            "ridership_quality": ridership_quality,
            "route_service_summary": route_service_summary,
            "overlap_edges": overlap_edges[:40],
            "hourly_pattern": [],
            "day_hour_heatmap": None,
            "daily_trend": [],
            "route_demand_summary": [],
            "demand_distribution": [],
        }

    df = obs_df.copy()
    df["ts"] = pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert("America/New_York")
    df["hour"] = df["ts"].dt.hour
    df["dow"] = df["ts"].dt.day_of_week
    df["date_str"] = df["ts"].dt.strftime("%Y-%m-%d")

    # Hourly pattern across all routes
    hourly = (
        df.groupby("hour", as_index=False)
        .agg(
            mean_ridership=("ridership", "mean"),
            total_ridership=("ridership", "sum"),
            total_transfers=("transfers", "sum"),
            observations=("ridership", "count"),
        )
        .sort_values("hour")
    )
    hourly_pattern = [
        {
            "hour": int(r["hour"]),
            "mean_ridership": round(float(r["mean_ridership"]), 2),
            "total_ridership": round(float(r["total_ridership"]), 1),
            "total_transfers": round(float(r["total_transfers"]), 1),
            "observations": int(r["observations"]),
        }
        for _, r in hourly.iterrows()
    ]

    # Day-of-week x Hour heatmap matrix
    day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    pivot = df.pivot_table(index="dow", columns="hour", values="ridership", aggfunc="mean")
    z_matrix = []
    for d in range(7):
        row_vals = []
        for h in range(24):
            if d in pivot.index and h in pivot.columns and pd.notna(pivot.loc[d, h]):
                row_vals.append(round(float(pivot.loc[d, h]), 2))
            else:
                row_vals.append(None)
        z_matrix.append(row_vals)

    # Daily network demand trend
    daily = (
        df.groupby("date_str", as_index=False)
        .agg(
            total_ridership=("ridership", "sum"),
            total_transfers=("transfers", "sum"),
            active_routes=("route_id", "nunique"),
            observations=("ridership", "count"),
        )
        .sort_values("date_str")
    )
    daily_trend = [
        {
            "date": str(r["date_str"]),
            "total_ridership": round(float(r["total_ridership"]), 1),
            "total_transfers": round(float(r["total_transfers"]), 1),
            "active_routes": int(r["active_routes"]),
            "observations": int(r["observations"]),
        }
        for _, r in daily.iterrows()
    ]

    # Route demand distribution & comparison
    route_meta = {r["id"]: r for r in routes}
    r_grp = (
        df.groupby("route_id", as_index=False)
        .agg(
            total_ridership=("ridership", "sum"),
            mean_hourly_ridership=("ridership", "mean"),
            std_hourly_ridership=("ridership", "std"),
            max_hourly_ridership=("ridership", "max"),
            observations=("ridership", "count"),
            zero_hours=("is_zero_observed", "sum"),
        )
        .sort_values("total_ridership", ascending=False)
    )
    route_demand_summary = []
    for _, r in r_grp.iterrows():
        rm = route_meta.get(r["route_id"], {})
        route_demand_summary.append({
            "route_id": r["route_id"],
            "route_short_name": rm.get("route_short_name", r["route_id"]),
            "total_ridership": round(float(r["total_ridership"]), 1),
            "mean_hourly_ridership": round(float(r["mean_hourly_ridership"]), 2),
            "std_hourly_ridership": round(float(r["std_hourly_ridership"] or 0.0), 2),
            "max_hourly_ridership": round(float(r["max_hourly_ridership"]), 1),
            "observations": int(r["observations"]),
            "zero_hours": int(r["zero_hours"]),
            "scheduled_trips_weekday": rm.get("scheduled_trips_weekday", 0),
        })

    # Histogram values sample for demand distribution
    vals = df["ridership"].dropna().values
    hist_counts, hist_edges = np.histogram(vals, bins=20)
    demand_distribution = [
        {
            "bin_start": round(float(hist_edges[i]), 1),
            "bin_end": round(float(hist_edges[i + 1]), 1),
            "count": int(hist_counts[i]),
        }
        for i in range(len(hist_counts))
    ]

    peak_hours = sorted(hourly_pattern, key=lambda x: x["mean_ridership"], reverse=True)[:5]

    return {
        "capability_level": "gtfs_plus_hourly",
        "dataset_summary": {
            "routes": len(routes),
            "routes_with_trips": sum(1 for r in routes if r.get("scheduled_trips_weekday", 0) > 0),
            "stops": len(stops),
            "scheduled_trips_weekday": sum(r["scheduled_trips_weekday"] for r in routes),
            "observed_rows": int(len(df)),
            "matched_routes": int(df["route_id"].nunique()),
            "avg_hourly_ridership": round(float(df["ridership"].mean()), 2),
            "observed_coverage_pct": ridership_quality.get("observed_coverage_pct", 0.0),
            "latest_observation": str(df["ts"].max().isoformat()),
            "earliest_observation": str(df["ts"].min().isoformat()),
            "total_observed_ridership": round(float(df["ridership"].sum()), 1),
            "total_observed_transfers": round(float(df["transfers"].sum()), 1),
        },
        "ridership_quality": ridership_quality,
        "hourly_pattern": hourly_pattern,
        "peak_hours": peak_hours,
        "day_hour_heatmap": {
            "days": day_names,
            "hours": list(range(24)),
            "z": z_matrix,
        },
        "daily_trend": daily_trend,
        "route_demand_summary": route_demand_summary,
        "route_service_summary": route_service_summary,
        "overlap_edges": overlap_edges[:40],
        "demand_distribution": demand_distribution,
    }
