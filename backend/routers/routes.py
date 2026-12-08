"""
backend/routers/routes.py
=========================
GET /api/routes
GET /api/routes/{route}/history
Route discovery and historical demand/service observations.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional
from fastapi import APIRouter, HTTPException, Query
import numpy as np
import pandas as pd

from backend.database import duckdb_repo
from backend.schemas import RouteListResponse, RouteSummary, RouteHistoryResponse, RouteHistoryItem
from src.models import MIN_SEASONAL_LAGS, SEASONAL_LAG_DAYS

router = APIRouter(prefix="/routes", tags=["routes"])


@router.get("", response_model=RouteListResponse)
def list_routes(
    daytype: Optional[str] = Query(None, description="Filter by daytype: W, A, or U"),
    min_rides: Optional[int] = Query(None, description="Minimum total boardings"),
) -> RouteListResponse:
    df = duckdb_repo.get_table("route_profiles")
    if df is None:
        raise HTTPException(status_code=404, detail="route_profiles.parquet not found")

    route_col = "route" if "route" in df.columns else "route_short_name"
    df[route_col] = df[route_col].astype(str)

    if daytype:
        df = df[df["daytype"] == daytype.upper()]

    # Load structure for stop counts
    struct_df = duckdb_repo.get_table("route_structure")
    stop_map = {}
    excl_map = {}
    if struct_df is not None and not struct_df.empty:
        # Latest snapshot
        latest_snap = struct_df["snapshot_id"].max()
        latest_s = struct_df[struct_df["snapshot_id"] == latest_snap]
        for _, row in latest_s.iterrows():
            stop_map[str(row["route"])] = int(row.get("served_stops_count", 0))
            excl_map[str(row["route"])] = int(row.get("exclusive_stops_count", 0))

    # Load cluster assignments
    cluster_df = duckdb_repo.get_table("route_clusters")
    cluster_map = {}
    if cluster_df is not None and not cluster_df.empty:
        for _, row in cluster_df.iterrows():
            cluster_map[str(row["route"])] = int(row.get("cluster_id", 0))

    grouped = df.groupby(route_col).agg(
        total_boardings=("rides", "sum"),
        avg_daily_boardings=("rides", "mean"),
        service_days=("service_date", "nunique"),
    ).reset_index()

    routes_out = []
    for _, row in grouped.iterrows():
        r = str(row[route_col])
        tot = int(row["total_boardings"])
        if min_rides is not None and tot < min_rides:
            continue
        routes_out.append(
            RouteSummary(
                route=r,
                route_short_name=r,
                total_boardings=tot,
                avg_daily_boardings=round(float(row["avg_daily_boardings"]), 1),
                service_days=int(row["service_days"]),
                served_stops_count=stop_map.get(r, 60),
                exclusive_stops_count=excl_map.get(r, 5),
                cluster_id=cluster_map.get(r),
            )
        )

    # Sort descending by total boardings
    routes_out.sort(key=lambda x: x.total_boardings, reverse=True)
    return RouteListResponse(total_routes=len(routes_out), routes=routes_out)


@router.get("/{route}/history", response_model=RouteHistoryResponse)
def get_route_history(
    route: str,
    daytype: Optional[str] = Query(None, description="Filter by daytype: W, A, or U"),
    date_from: Optional[str] = Query(None, description="Start date (YYYY-MM-DD)"),
    date_to: Optional[str] = Query(None, description="End date (YYYY-MM-DD)"),
    as_of_date: Optional[str] = Query(None, description="Replay/issue date (YYYY-MM-DD); masks rows after latest_available_date"),
    reporting_delay_days: Optional[int] = Query(None, ge=0, le=30, description="Reporting delay in days when as_of_date is provided (default: 1)"),
) -> RouteHistoryResponse:
    df = duckdb_repo.get_table("route_profiles")
    if df is None:
        raise HTTPException(status_code=404, detail="route_profiles.parquet not found")

    parsed_as_of: Optional[date] = None
    if as_of_date is not None:
        try:
            parsed_as_of = date.fromisoformat(as_of_date)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid as_of_date format; expected YYYY-MM-DD")

    route_col = "route" if "route" in df.columns else "route_short_name"
    df[route_col] = df[route_col].astype(str)
    r_df = df[df[route_col] == str(route)].copy()

    if r_df.empty:
        raise HTTPException(status_code=404, detail=f"Route '{route}' not found in observations")

    r_df["service_date_dt"] = pd.to_datetime(r_df["service_date"]).dt.date
    r_df["service_date_str"] = r_df["service_date_dt"].astype(str)

    latest_available_str: Optional[str] = None
    delay_note: str = "Unrestricted historical observations"
    if parsed_as_of is not None:
        delay_days = 1 if reporting_delay_days is None else int(reporting_delay_days)
        latest_avail = parsed_as_of - timedelta(days=delay_days)
        latest_available_str = str(latest_avail)
        delay_note = f"Operational {delay_days}-day reporting delay (observations revealed for service_date <= {latest_avail})"
        # Omit observations after latest_available_date before building lag lookups
        r_df = r_df[r_df["service_date_dt"] <= latest_avail].copy()

    # Exact calendar-date lookup from visible route history (before daytype/date filters)
    rides_lookup = (
        r_df.drop_duplicates(subset=["service_date_dt"])
        .set_index("service_date_dt")["rides"]
        .to_dict()
        if not r_df.empty
        else {}
    )

    if daytype:
        r_df = r_df[r_df["daytype"] == daytype.upper()]
    if date_from:
        r_df = r_df[r_df["service_date_str"] >= date_from]
    if date_to:
        r_df = r_df[r_df["service_date_str"] <= date_to]

    r_df = r_df.sort_values("service_date_dt").reset_index(drop=True)

    items = []
    for _, row in r_df.iterrows():
        svc_date = row["service_date_dt"]
        lag_7_raw = rides_lookup.get(svc_date - timedelta(days=7))
        lag_7 = float(lag_7_raw) if lag_7_raw is not None and pd.notna(lag_7_raw) else None

        seasonal_vals = [
            float(v)
            for k in SEASONAL_LAG_DAYS
            if (v := rides_lookup.get(svc_date - timedelta(days=k))) is not None and pd.notna(v)
        ]
        seasonal = (
            float(np.mean(seasonal_vals))
            if len(seasonal_vals) >= MIN_SEASONAL_LAGS
            else None
        )

        items.append(
            RouteHistoryItem(
                route=str(row[route_col]),
                service_date=str(row["service_date_str"]),
                daytype=str(row.get("daytype", "W")),
                rides=int(row.get("rides", 0)),
                scheduled_trips=int(row["scheduled_trips"]) if "scheduled_trips" in row and pd.notna(row["scheduled_trips"]) else None,
                scheduled_service_hours=float(row["scheduled_service_hours"]) if "scheduled_service_hours" in row and pd.notna(row["scheduled_service_hours"]) else None,
                source_snapshot=str(row.get("source_snapshot", "")),
                lag_7d=lag_7,
                seasonal_mean=round(seasonal, 1) if seasonal is not None else None,
            )
        )

    min_date = str(r_df["service_date_dt"].min()) if not r_df.empty else ""
    max_date = str(r_df["service_date_dt"].max()) if not r_df.empty else ""
    if latest_available_str is None and max_date:
        latest_available_str = max_date

    return RouteHistoryResponse(
        route=str(route),
        total_observations=len(items),
        date_from=min_date,
        date_to=max_date,
        latest_available_date=latest_available_str,
        release_delay_assumption=delay_note,
        history=items,
    )
