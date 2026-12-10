"""
Route clustering module for RouteRanker.
Implements KMeans (comparing k=3..6) and DBSCAN alternative using scaled GTFS + historical demand profiles.
Strictly notes that clustering indicates structural similarity, NOT route quality.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List

import numpy as np
import pandas as pd
from sklearn.cluster import DBSCAN, KMeans
from sklearn.decomposition import PCA
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler


CLUSTER_FEATURES = [
    "avg_hourly_demand",
    "demand_std",
    "scheduled_trips_weekday",
    "scheduled_service_hours_weekday",
    "route_length_km",
    "stop_count",
    "demand_per_scheduled_trip",
]


def build_route_profiles(
    gtfs_routes: List[Dict[str, Any]],
    obs_df: pd.DataFrame,
) -> pd.DataFrame:
    demand_stats: Dict[str, Dict[str, float]] = {}
    if not obs_df.empty:
        # Compute daily & hourly matched totals
        df = obs_df.copy()
        df["ts"] = pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert("America/New_York")
        df["date_str"] = df["ts"].dt.strftime("%Y-%m-%d")
        daily_by_route = df.groupby(["route_id", "date_str"], as_index=False)["ridership"].sum()
        mean_daily = daily_by_route.groupby("route_id")["ridership"].mean().to_dict()

        grp = df.groupby("route_id").agg(
            avg_hourly_demand=("ridership", "mean"),
            demand_std=("ridership", "std"),
            total_ridership=("ridership", "sum"),
            observed_hours=("ridership", "count"),
        )
        for rid, row in grp.iterrows():
            demand_stats[str(rid)] = {
                "avg_hourly_demand": float(row["avg_hourly_demand"]),
                "demand_std": float(row["demand_std"] or 0.0),
                "avg_daily_demand": float(mean_daily.get(rid, 0.0)),
                "observed_hours": int(row["observed_hours"]),
            }

    rows = []
    for r in gtfs_routes:
        rid = r["id"]
        ds = demand_stats.get(rid)
        sched_trips = float(r.get("scheduled_trips_weekday", 0) or 0)
        avg_daily = ds["avg_daily_demand"] if ds else np.nan
        demand_per_trip = (avg_daily / sched_trips) if (ds and sched_trips > 0) else np.nan
        rows.append({
            "route_id": rid,
            "route_short_name": r["route_short_name"],
            "route_long_name": r["route_long_name"],
            "avg_hourly_demand": ds["avg_hourly_demand"] if ds else np.nan,
            "demand_std": ds["demand_std"] if ds else np.nan,
            "scheduled_trips_weekday": sched_trips,
            "scheduled_service_hours_weekday": float(r.get("scheduled_service_hours_weekday", 0) or 0),
            "route_length_km": float(r.get("route_length_km", 0) or 0),
            "stop_count": float(r.get("stop_count", 0) or 0),
            "shared_stop_pct": float(r.get("shared_stop_pct", 0) or 0),
            "demand_per_scheduled_trip": demand_per_trip,
            "observed_hours": ds["observed_hours"] if ds else 0,
        })

    return pd.DataFrame(rows)


def run_route_clustering(
    gtfs_routes: List[Dict[str, Any]],
    obs_df: pd.DataFrame,
    artifacts_dir: str,
) -> Dict[str, Any]:
    os.makedirs(artifacts_dir, exist_ok=True)
    profiles = build_route_profiles(gtfs_routes, obs_df)

    # Determine available features (fallback to service-only clustering if demand observations absent)
    has_demand = not obs_df.empty and profiles["avg_hourly_demand"].notna().sum() >= 6
    if has_demand:
        eligible = profiles.dropna(subset=CLUSTER_FEATURES).copy()
        features_used = CLUSTER_FEATURES
    else:
        features_used = ["scheduled_trips_weekday", "scheduled_service_hours_weekday", "route_length_km", "stop_count"]
        eligible = profiles.dropna(subset=features_used).copy()

    if len(eligible) < 4:
        return {
            "supported": False,
            "reason": "Fewer than 4 eligible routes with complete profile features for clustering.",
            "routes": [],
            "clusters": [],
        }

    X_raw = eligible[features_used].values
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X_raw)

    # Compare KMeans across k=2..min(6, n-1)
    max_k = min(6, len(eligible) - 1)
    k_evaluations = []
    best_k = min(3, max_k)
    best_sil = -1.0
    best_labels = None

    for k in range(2, max_k + 1):
        km = KMeans(n_clusters=k, n_init=20, random_state=42)
        labels = km.fit_predict(X_scaled)
        sil = float(silhouette_score(X_scaled, labels)) if len(set(labels)) > 1 else 0.0
        sizes = pd.Series(labels).value_counts().sort_index().to_dict()
        k_evaluations.append({
            "k": k,
            "silhouette_score": round(sil, 4),
            "inertia": round(float(km.inertia_), 2),
            "cluster_sizes": {str(c): int(cnt) for c, cnt in sizes.items()},
        })
        if k >= 3 and sil > best_sil:
            best_sil = sil
            best_k = k
            best_labels = labels

    if best_labels is None:
        km = KMeans(n_clusters=best_k, n_init=20, random_state=42)
        best_labels = km.fit_predict(X_scaled)
        best_sil = float(silhouette_score(X_scaled, best_labels)) if len(set(best_labels)) > 1 else 0.0

    # DBSCAN alternative evaluation
    db = DBSCAN(eps=1.4, min_samples=max(2, min(4, len(eligible) // 5)))
    db_labels = db.fit_predict(X_scaled)
    n_db_clusters = len([c for c in set(db_labels) if c != -1])
    db_noise = int((db_labels == -1).sum())

    # 2D PCA projection for scatter plot
    pca = PCA(n_components=2, random_state=42)
    coords_2d = pca.fit_transform(X_scaled)
    pca_loadings = [
        {
            "feature": feat,
            "pc1_loading": round(float(pca.components_[0, i]), 3),
            "pc2_loading": round(float(pca.components_[1, i]), 3),
        }
        for i, feat in enumerate(features_used)
    ]

    eligible["cluster_id"] = best_labels
    eligible["dbscan_cluster_id"] = db_labels
    eligible["pca_x"] = np.round(coords_2d[:, 0], 4)
    eligible["pca_y"] = np.round(coords_2d[:, 1], 4)

    # Summarize original-unit cluster profiles & generate factual explanations
    global_means = eligible[features_used].mean()
    cluster_summaries = []
    for cid, grp in eligible.groupby("cluster_id"):
        means = {feat: round(float(grp[feat].mean()), 2) for feat in features_used}
        # Factual descriptor based on relative magnitude vs network average
        descriptors = []
        if has_demand:
            if means["avg_hourly_demand"] > global_means["avg_hourly_demand"] * 1.2:
                descriptors.append("higher-than-average hourly boardings")
            elif means["avg_hourly_demand"] < global_means["avg_hourly_demand"] * 0.8:
                descriptors.append("lower-than-average hourly boardings")
            else:
                descriptors.append("moderate hourly boardings")
        if means["scheduled_trips_weekday"] > global_means["scheduled_trips_weekday"] * 1.2:
            descriptors.append("high scheduled trip frequency")
        elif means["scheduled_trips_weekday"] < global_means["scheduled_trips_weekday"] * 0.8:
            descriptors.append("lower scheduled trip frequency")
        if means["route_length_km"] > global_means["route_length_km"] * 1.15:
            descriptors.append("longer corridor span")
        elif means["route_length_km"] < global_means["route_length_km"] * 0.85:
            descriptors.append("compact corridor span")

        explanation = (
            f"Cluster {int(cid)} groups {len(grp)} routes characterized by "
            + ", ".join(descriptors)
            + ". Clustering reflects structural and operational similarity only, not service quality."
        )

        cluster_summaries.append({
            "cluster_id": int(cid),
            "label": f"Peer Group {int(cid) + 1}",
            "size": int(len(grp)),
            "feature_means": means,
            "explanation": explanation,
            "member_routes": grp["route_short_name"].tolist(),
        })

    dbscan_outliers = eligible[eligible["dbscan_cluster_id"] == -1]["route_short_name"].tolist()
    route_assignments = [
        {
            "route_id": str(r["route_id"]),
            "route_short_name": str(r["route_short_name"]),
            "route_long_name": str(r["route_long_name"]),
            "cluster_id": int(r["cluster_id"]),
            "cluster_label": f"Peer Group {int(r['cluster_id']) + 1}",
            "dbscan_cluster_id": int(r["dbscan_cluster_id"]),
            "dbscan_label": "Density Outlier" if int(r["dbscan_cluster_id"]) == -1 else f"DBSCAN Core {int(r['dbscan_cluster_id']) + 1}",
            "pca_x": float(r["pca_x"]),
            "pca_y": float(r["pca_y"]),
            "features": {feat: round(float(r[feat]), 2) for feat in features_used},
        }
        for _, r in eligible.iterrows()
    ]

    report = {
        "supported": True,
        "algorithm": "KMeans",
        "alternative_evaluated": {
            "algorithm": "DBSCAN",
            "eps": 1.4,
            "clusters_found": n_db_clusters,
            "noise_routes": db_noise,
            "outlier_route_names": dbscan_outliers,
            "comparison_note": (
                f"KMeans (k={best_k}) partitions all {len(eligible)} routes into balanced structural peer groups, "
                f"whereas DBSCAN (eps=1.4) isolates {db_noise} high-magnitude/atypical corridors ({', '.join(dbscan_outliers) if dbscan_outliers else 'none'}) as density outliers."
            ),
        },
        "selected_k": best_k,
        "silhouette_score": round(best_sil, 4),
        "k_comparisons": k_evaluations,
        "features_used": features_used,
        "pca_explained_variance_ratio": [round(float(v), 4) for v in pca.explained_variance_ratio_],
        "pca_loadings": pca_loadings,
        "disclaimer": "Route clustering identifies peer similarity across service and demand profiles; it does not evaluate route quality or label routes as efficient/inefficient.",
        "clusters": cluster_summaries,
        "routes": route_assignments,
    }

    with open(os.path.join(artifacts_dir, "cluster_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    return report
