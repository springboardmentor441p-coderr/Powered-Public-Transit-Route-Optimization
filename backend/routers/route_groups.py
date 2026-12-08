"""
backend/routers/route_groups.py
===============================
GET /api/route-groups
Returns KMeans structural route cluster summaries and route memberships
from route_clusters.parquet and models/training_metrics.json.
"""

from __future__ import annotations

import json
from fastapi import APIRouter, HTTPException
import pandas as pd

from backend.config import settings
from backend.database import duckdb_repo
from backend.schemas import RouteGroupSummary, RouteGroupsResponse

router = APIRouter(prefix="/route-groups", tags=["route-groups"])


@router.get("", response_model=RouteGroupsResponse)
def get_route_groups() -> RouteGroupsResponse:
    cluster_df = duckdb_repo.get_table("route_clusters")
    if cluster_df is None or cluster_df.empty:
        raise HTTPException(
            status_code=404,
            detail="route_clusters.parquet not found. Run train_models.py to generate cluster groups.",
        )

    metrics_path = settings.MODELS_DIR / "training_metrics.json"
    model_version = "2.0.0"
    if metrics_path.exists():
        try:
            with open(metrics_path, "r", encoding="utf-8") as f:
                metrics_json = json.load(f)
            model_version = str(metrics_json.get("artifact_version", "2.0.0"))
        except Exception:
            pass

    cluster_df["route"] = cluster_df["route"].astype(str)
    cluster_df["cluster_id"] = cluster_df["cluster_id"].astype(int)

    groups: list[RouteGroupSummary] = []
    for cid, grp in cluster_df.groupby("cluster_id"):
        routes_list = sorted(grp["route"].tolist())
        mean_rides = round(float(grp["mean_rides"].mean()), 1) if "mean_rides" in grp else 0.0
        mean_ratio = round(float(grp["wd_we_ratio"].mean()), 2) if "wd_we_ratio" in grp else 1.0
        mean_trips = (
            round(float(grp["mean_scheduled_trips"].mean()), 1)
            if "mean_scheduled_trips" in grp and grp["mean_scheduled_trips"].notna().any()
            else None
        )
        mean_hours = (
            round(float(grp["mean_scheduled_service_hours"].mean()), 1)
            if "mean_scheduled_service_hours" in grp and grp["mean_scheduled_service_hours"].notna().any()
            else None
        )
        groups.append(
            RouteGroupSummary(
                cluster_id=int(cid),
                route_count=len(routes_list),
                routes=routes_list,
                mean_rides=mean_rides,
                mean_wd_we_ratio=mean_ratio,
                mean_scheduled_trips=mean_trips,
                mean_scheduled_service_hours=mean_hours,
            )
        )

    groups.sort(key=lambda g: g.cluster_id)
    return RouteGroupsResponse(
        n_clusters=len(groups),
        total_routes=len(cluster_df),
        model_version=model_version,
        note="Cluster IDs represent KMeans structural demand/service archetypes only — not performance labels.",
        groups=groups,
    )
