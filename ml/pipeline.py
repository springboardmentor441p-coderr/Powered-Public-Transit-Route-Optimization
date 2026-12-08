"""
Main Python CLI pipeline orchestrator invoked by Node.js backend.
Subcommands:
- fetch_mta: Downloads authentic Manhattan GTFS ZIP & MTA Bus Hourly Ridership JSON -> CSV,
             records source manifest (URLs, SHA256, capture timestamp), processes & trains models.
- process: Processes supplied GTFS ZIP and/or Ridership CSV into data/processed + EDA + clustering + intelligence.
- train: Trains & evaluates all 5 forecasting models chronologically on processed features.
- forecast: Generates leakage-free route forecast from trained joblib artifact.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import pandas as pd
import numpy as np
import requests

from gtfs_processor import process_gtfs_zip
from ridership_processor import process_ridership_csv
from feature_engineering import FEATURE_DEFINITIONS, engineer_features, engineer_live_features
from eda import compute_eda_report
from clustering import run_route_clustering
from intelligence import compute_route_intelligence
from forecasting import train_and_evaluate_models, generate_route_forecast


MANHATTAN_GTFS_URL = "https://rrgtfsfeeds.s3.amazonaws.com/gtfs_m.zip"
MTA_RIDERSHIP_API = "https://data.ny.gov/resource/gxb3-akrn.json"
MTA_RIDERSHIP_PORTAL = "https://data.ny.gov/Transportation/MTA-Bus-Hourly-Ridership-Beginning-2025/gxb3-akrn"


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run_process_pipeline(
    gtfs_zip: str,
    ridership_csv: Optional[str],
    processed_dir: str,
    artifacts_dir: str,
    dataset_version: str,
    source_manifest: Dict[str, Any],
) -> Dict[str, Any]:
    os.makedirs(processed_dir, exist_ok=True)
    os.makedirs(artifacts_dir, exist_ok=True)

    gtfs_data = process_gtfs_zip(gtfs_zip)
    routes = gtfs_data["routes"]
    tz_name = gtfs_data["agency"].get("timezone", "America/New_York")

    if ridership_csv and os.path.exists(ridership_csv):
        rid_res = process_ridership_csv(ridership_csv, routes, timezone_name=tz_name)
        obs_df = rid_res["observations"]
        rid_quality = rid_res["quality_report"]
        capability_level = "gtfs_plus_hourly" if not obs_df.empty else "gtfs_only"
    else:
        obs_df = pd.DataFrame()
        rid_quality = {
            "status": "not_provided",
            "message": "No ridership file imported. Platform operates in GTFS-only structural mode.",
        }
        capability_level = "gtfs_only"

    # Feature engineering
    if not obs_df.empty:
        feat_df = engineer_features(obs_df, routes)
        feat_df.to_csv(os.path.join(processed_dir, "hourly_features.csv"), index=False)
        obs_df.to_csv(os.path.join(processed_dir, "observations.csv"), index=False)
    else:
        feat_df = pd.DataFrame()

    # EDA, Clustering, Intelligence
    eda_report = compute_eda_report(gtfs_data, obs_df, rid_quality)
    cluster_report = run_route_clustering(routes, obs_df, artifacts_dir)
    intelligence_report = compute_route_intelligence(routes, obs_df, cluster_report)

    trip_schedules = gtfs_data.pop("trip_schedules", {})

    # Save processed network, trip schedules & reports
    with open(os.path.join(processed_dir, "network.json"), "w", encoding="utf-8") as f:
        json.dump(gtfs_data, f)

    with open(os.path.join(processed_dir, "trip_schedules.json"), "w", encoding="utf-8") as f:
        json.dump({"timezone": tz_name, "trips": trip_schedules}, f)

    with open(os.path.join(processed_dir, "eda_report.json"), "w", encoding="utf-8") as f:
        json.dump(eda_report, f, indent=2)

    with open(os.path.join(processed_dir, "intelligence_report.json"), "w", encoding="utf-8") as f:
        json.dump(intelligence_report, f, indent=2)

    with open(os.path.join(processed_dir, "feature_definitions.json"), "w", encoding="utf-8") as f:
        json.dump(FEATURE_DEFINITIONS, f, indent=2)

    quality_summary = {
        "dataset_version": dataset_version,
        "capability_level": capability_level,
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "source_manifest": source_manifest,
        "gtfs_quality": gtfs_data["quality_report"],
        "ridership_quality": rid_quality,
        "unsupported_capabilities": [
            {
                "capability": "Onboard Crowding / Occupancy Classification",
                "status": "UNAVAILABLE",
                "reason": "Supplied MTA GTFS and hourly boarding feeds do not include vehicle passenger-load sensors or seated/standing capacity occupancy labels.",
            }
        ],
    }
    with open(os.path.join(processed_dir, "quality_report.json"), "w", encoding="utf-8") as f:
        json.dump(quality_summary, f, indent=2)

    return {
        "status": "ok",
        "dataset_version": dataset_version,
        "capability_level": capability_level,
        "routes_count": len(routes),
        "stops_count": len(gtfs_data["stops"]),
        "observations_count": int(len(obs_df)),
        "feature_rows_count": int(len(feat_df)),
    }


def fetch_mta_datasets(raw_dir: str) -> Dict[str, Any]:
    os.makedirs(raw_dir, exist_ok=True)
    gtfs_path = os.path.join(raw_dir, "mta_manhattan_gtfs.zip")
    ridership_path = os.path.join(raw_dir, "mta_manhattan_hourly_ridership.csv")

    print("Downloading Manhattan GTFS from S3...", file=sys.stderr)
    r_gtfs = requests.get(MANHATTAN_GTFS_URL, timeout=60)
    r_gtfs.raise_for_status()
    with open(gtfs_path, "wb") as f:
        f.write(r_gtfs.content)

    # Fetch 21 full days of Manhattan bus routes ('M%') from NY Open Data Socrata API
    print("Downloading MTA Bus Hourly Ridership (21-day Manhattan routes M*)...", file=sys.stderr)
    all_records = []
    limit = 50000
    offset = 0
    for _ in range(3):
        params = {
            "$select": "transit_timestamp,bus_route,payment_method,sum(ridership) as ridership,sum(transfers) as transfers",
            "$where": "bus_route like 'M%' AND transit_timestamp >= '2026-10-08T00:00:00.000' AND transit_timestamp < '2026-10-29T00:00:00.000'",
            "$group": "transit_timestamp,bus_route,payment_method",
            "$order": "transit_timestamp ASC, bus_route ASC",
            "$limit": limit,
            "$offset": offset,
        }
        resp = requests.get(MTA_RIDERSHIP_API, params=params, timeout=60)
        resp.raise_for_status()
        batch = resp.json()
        if not batch:
            break
        all_records.extend(batch)
        if len(batch) < limit:
            break
        offset += limit

    if not all_records:
        params = {
            "$where": "bus_route like 'M%'",
            "$order": "transit_timestamp DESC",
            "$limit": 50000,
        }
        resp = requests.get(MTA_RIDERSHIP_API, params=params, timeout=60)
        resp.raise_for_status()
        all_records = resp.json()

    rid_df = pd.DataFrame(all_records)
    if "fare_class_category" not in rid_df.columns:
        rid_df["fare_class_category"] = rid_df.get("payment_method", "all")
    rid_df.to_csv(ridership_path, index=False)

    manifest = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "gtfs_source": {
            "name": "MTA Manhattan Bus GTFS Feed",
            "url": MANHATTAN_GTFS_URL,
            "local_file": gtfs_path,
            "sha256": sha256_file(gtfs_path),
            "bytes": os.path.getsize(gtfs_path),
        },
        "ridership_source": {
            "name": "MTA Bus Hourly Ridership (Beginning 2025) - Manhattan Routes",
            "portal_url": MTA_RIDERSHIP_PORTAL,
            "api_url": MTA_RIDERSHIP_API,
            "local_file": ridership_path,
            "sha256": sha256_file(ridership_path),
            "raw_records_downloaded": len(rid_df),
            "bytes": os.path.getsize(ridership_path),
        },
    }
    with open(os.path.join(raw_dir, "source_manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    return {
        "gtfs_path": gtfs_path,
        "ridership_path": ridership_path,
        "manifest": manifest,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="RouteRanker Python Analytics & ML Pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch_mta")
    p_fetch.add_argument("--base-dir", default=".")

    p_proc = sub.add_parser("process")
    p_proc.add_argument("--gtfs", required=True)
    p_proc.add_argument("--ridership", default=None)
    p_proc.add_argument("--base-dir", default=".")
    p_proc.add_argument("--version", default=None)

    p_train = sub.add_parser("train")
    p_train.add_argument("--base-dir", default=".")
    p_train.add_argument("--version", default="v1")

    p_live = sub.add_parser("live_refresh")
    p_live.add_argument("--base-dir", default=".")

    p_fc = sub.add_parser("forecast")
    p_fc.add_argument("--base-dir", default=".")
    p_fc.add_argument("--route-id", required=True)
    p_fc.add_argument("--issue-time", default=None)
    p_fc.add_argument("--horizon", type=int, default=24)

    args = parser.parse_args()

    if args.command == "fetch_mta":
        raw_dir = os.path.join(args.base_dir, "data", "raw")
        proc_dir = os.path.join(args.base_dir, "data", "processed")
        art_dir = os.path.join(args.base_dir, "ml", "artifacts")
        dl = fetch_mta_datasets(raw_dir)
        ver = f"mta-manhattan-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        res = run_process_pipeline(
            gtfs_zip=dl["gtfs_path"],
            ridership_csv=dl["ridership_path"],
            processed_dir=proc_dir,
            artifacts_dir=art_dir,
            dataset_version=ver,
            source_manifest=dl["manifest"],
        )
        feat_path = os.path.join(proc_dir, "hourly_features.csv")
        if os.path.exists(feat_path):
            feat_df = pd.read_csv(feat_path)
            feat_df["ts"] = pd.to_datetime(feat_df["ts"], utc=True)
            eval_rep = train_and_evaluate_models(feat_df, art_dir, ver)
            res["model_version"] = eval_rep["model_version"]
            res["selected_model"] = eval_rep["selected_model"]
            res["test_metrics"] = eval_rep["selected_test_metrics"]
        print(json.dumps(res))

    elif args.command == "process":
        raw_dir = os.path.join(args.base_dir, "data", "raw")
        proc_dir = os.path.join(args.base_dir, "data", "processed")
        art_dir = os.path.join(args.base_dir, "ml", "artifacts")
        ver = args.version or f"custom-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        gtfs_sha = sha256_file(args.gtfs)
        rid_sha = sha256_file(args.ridership) if args.ridership and os.path.exists(args.ridership) else None

        existing_manifest = {}
        manifest_path = os.path.join(raw_dir, "source_manifest.json")
        if os.path.exists(manifest_path):
            with open(manifest_path, "r", encoding="utf-8") as mf:
                existing_manifest = json.load(mf)

        gtfs_src = {"local_file": args.gtfs, "sha256": gtfs_sha, "bytes": os.path.getsize(args.gtfs)}
        if existing_manifest.get("gtfs_source", {}).get("sha256") == gtfs_sha:
            gtfs_src = {**existing_manifest["gtfs_source"], "local_file": args.gtfs}

        rid_src = None
        if rid_sha and args.ridership:
            rid_src = {"local_file": args.ridership, "sha256": rid_sha, "bytes": os.path.getsize(args.ridership)}
            if existing_manifest.get("ridership_source", {}).get("sha256") == rid_sha:
                rid_src = {**existing_manifest["ridership_source"], "local_file": args.ridership}

        manifest = {
            "captured_at": existing_manifest.get("captured_at") or datetime.now(timezone.utc).isoformat(),
            "gtfs_source": gtfs_src,
            "ridership_source": rid_src,
        }
        res = run_process_pipeline(
            gtfs_zip=args.gtfs,
            ridership_csv=args.ridership,
            processed_dir=proc_dir,
            artifacts_dir=art_dir,
            dataset_version=ver,
            source_manifest=manifest,
        )
        print(json.dumps(res))

    elif args.command == "train":
        proc_dir = os.path.join(args.base_dir, "data", "processed")
        art_dir = os.path.join(args.base_dir, "ml", "artifacts")
        feat_path = os.path.join(proc_dir, "hourly_features.csv")
        if not os.path.exists(feat_path):
            raise FileNotFoundError("No processed hourly_features.csv found. Process GTFS + ridership first.")
        feat_df = pd.read_csv(feat_path)
        feat_df["ts"] = pd.to_datetime(feat_df["ts"], utc=True)
        eval_rep = train_and_evaluate_models(feat_df, art_dir, args.version)
        print(json.dumps({
            "status": "ok",
            "model_version": eval_rep["model_version"],
            "selected_model": eval_rep["selected_model"],
            "selected_test_metrics": eval_rep["selected_test_metrics"],
        }))

    elif args.command == "live_refresh":
        proc_dir = os.path.join(args.base_dir, "data", "processed")
        art_dir = os.path.join(args.base_dir, "ml", "artifacts")
        os.makedirs(proc_dir, exist_ok=True)
        live_path = os.path.join(proc_dir, "live_observations.csv")
        if not os.path.exists(live_path):
            print(json.dumps({"status": "waiting_for_live_observations", "observations": 0}))
            return
        live = pd.read_csv(live_path)
        if live.empty:
            print(json.dumps({"status": "waiting_for_live_observations", "observations": 0}))
            return
        live["captured_at"] = pd.to_datetime(live["captured_at"], utc=True, errors="coerce")
        live = live.dropna(subset=["captured_at", "route_id"])
        hourly = engineer_live_features(live)
        hourly.to_csv(os.path.join(proc_dir, "live_hourly_features.csv"), index=False)

        # Cluster operational behavior only; GTFS-RT does not expose passenger counts.
        from sklearn.cluster import KMeans, DBSCAN
        from sklearn.metrics import silhouette_score
        from sklearn.preprocessing import StandardScaler
        feature_cols = [c for c in ["vehicle_count", "trip_update_count", "avg_delay_seconds", "max_delay_seconds", "active_alert_count", "avg_speed_kmh", "segment_speed_kmh", "speed_sample_count", "segment_speed_sample_count", "headway_proxy_seconds"] if c in hourly]
        profiles = hourly.groupby("route_id")[feature_cols].mean().reset_index() if feature_cols else pd.DataFrame()
        if len(profiles) >= 4 and feature_cols:
            X = profiles[feature_cols].replace([np.inf, -np.inf], np.nan).fillna(0).values
            Xs = StandardScaler().fit_transform(X)
            k = min(4, max(2, len(profiles) // 3))
            labels = KMeans(n_clusters=k, n_init=10, random_state=42).fit_predict(Xs)
            db_labels = DBSCAN(eps=1.4, min_samples=2).fit_predict(Xs)
            profiles["cluster_id"] = labels
            profiles["dbscan_cluster_id"] = db_labels
            net_path = os.path.join(proc_dir, "network.json")
            route_names = {}
            if os.path.exists(net_path):
                with open(net_path, "r", encoding="utf-8") as nf:
                    route_names = {str(r.get("id")): r.get("route_short_name", str(r.get("id"))) for r in json.load(nf).get("routes", [])}
            profiles["route_short_name"] = profiles["route_id"].map(route_names).fillna(profiles["route_id"])
            profiles["pca_x"] = profiles.get("vehicle_count", pd.Series([0] * len(profiles)))
            profiles["pca_y"] = profiles.get("avg_delay_seconds", pd.Series([0] * len(profiles)))
            profiles["features"] = profiles[feature_cols].to_dict(orient="records")
            clusters = [{"cluster_id": int(cid), "label": f"Live Cluster {int(cid) + 1}", "route_count": int((profiles.cluster_id == cid).sum()), "route_ids": profiles.loc[profiles.cluster_id == cid, "route_id"].astype(str).tolist()} for cid in sorted(profiles.cluster_id.unique())]
            sil = float(silhouette_score(Xs, labels)) if len(set(labels)) > 1 and len(labels) > len(set(labels)) else 0.0
            cluster_report = {"supported": True, "algorithm": "Live operational KMeans + DBSCAN", "features_used": feature_cols, "selected_k": k, "silhouette_score": round(sil, 4), "alternative_evaluated": {"clusters_found": len(set(db_labels)) - (1 if -1 in db_labels else 0), "noise_routes": int((db_labels == -1).sum()), "eps": 1.4}, "source": "GTFS-Realtime rolling telemetry", "generated_at": datetime.now(timezone.utc).isoformat(), "routes": profiles.to_dict(orient="records"), "clusters": clusters}
        else:
            cluster_report = {"supported": False, "reason": "Insufficient live route observations for operational clustering.", "source": "GTFS-Realtime rolling telemetry", "generated_at": datetime.now(timezone.utc).isoformat(), "routes": [], "clusters": []}
        with open(os.path.join(art_dir, "cluster_report.json"), "w", encoding="utf-8") as f:
            json.dump(cluster_report, f, indent=2, default=str)

        route_rank = []
        if not profiles.empty:
            for _, row in profiles.iterrows():
                route_rank.append({"route_id": str(row["route_id"]), "avg_delay_seconds": None if pd.isna(row.get("avg_delay_seconds")) else float(row.get("avg_delay_seconds", 0)), "active_vehicles_avg": float(row.get("vehicle_count", 0) or 0), "active_alerts_avg": float(row.get("active_alert_count", 0) or 0)})
            route_rank.sort(key=lambda r: ((r["avg_delay_seconds"] or 0), r["active_alerts_avg"]), reverse=True)
        intel = {"source": "GTFS-Realtime rolling telemetry", "generated_at": datetime.now(timezone.utc).isoformat(), "observation_period": f"{live.captured_at.min().isoformat()} to {live.captured_at.max().isoformat()}", "methodology_note": "Operational telemetry ranking only; not passenger-demand or crowding intelligence.", "live_route_metrics": route_rank}
        with open(os.path.join(proc_dir, "intelligence_report.json"), "w", encoding="utf-8") as f:
            json.dump(intel, f, indent=2, default=str)
        print(json.dumps({"status": "ok", "source": "GTFS-Realtime", "observations": int(len(live)), "hourly_features": int(len(hourly)), "routes_clustered": int(len(profiles)), "demand_model_refreshed": False, "reason": "GTFS-Realtime has no passenger-count labels; supervised demand model is not retrained on proxy telemetry."}))

    elif args.command == "forecast":
        proc_dir = os.path.join(args.base_dir, "data", "processed")
        art_dir = os.path.join(args.base_dir, "ml", "artifacts")
        feat_path = os.path.join(proc_dir, "hourly_features.csv")
        if not os.path.exists(feat_path):
            print(json.dumps({"supported": False, "reason": "No processed ridership features available."}))
            return
        route_meta = None
        net_path = os.path.join(proc_dir, "network.json")
        if os.path.exists(net_path):
            with open(net_path, "r", encoding="utf-8") as nf:
                net_data = json.load(nf)
                route_meta = next((r for r in net_data.get("routes", []) if r.get("id") == args.route_id), None)
        feat_df = pd.read_csv(feat_path)
        feat_df["ts"] = pd.to_datetime(feat_df["ts"], utc=True)
        # Actual passenger-count observations are optional and separate from GTFS-RT vehicle telemetry.
        # They are used as the newest causal lag values when a trusted boarding feed is connected.
        passenger_path = os.path.join(proc_dir, "live_ridership_observations.csv")
        if os.path.exists(passenger_path):
            passenger = pd.read_csv(passenger_path)
            if not passenger.empty and {"route_id", "timestamp", "actual_ridership"}.issubset(passenger.columns):
                passenger["ts"] = pd.to_datetime(passenger["timestamp"], utc=True, errors="coerce").dt.floor("h")
                passenger = passenger.dropna(subset=["ts", "route_id", "actual_ridership"])
                passenger = passenger[passenger["route_id"].astype(str) == str(args.route_id)]
                additions = []
                for _, observed in passenger.iterrows():
                    ts = observed["ts"]
                    if ((feat_df["route_id"].astype(str) == str(args.route_id)) & (feat_df["ts"] == ts)).any():
                        mask = (feat_df["route_id"].astype(str) == str(args.route_id)) & (feat_df["ts"] == ts)
                        feat_df.loc[mask, "ridership"] = float(observed["actual_ridership"])
                        continue
                    route_hist = feat_df[feat_df["route_id"].astype(str) == str(args.route_id)].sort_values("ts")
                    if route_hist.empty:
                        continue
                    row = route_hist.iloc[-1].copy()
                    ny = ts.tz_convert("America/New_York")
                    row["ts"] = ts
                    row["timestamp"] = ts.isoformat()
                    row["ridership"] = float(observed["actual_ridership"])
                    row["hour_of_day"] = ny.hour
                    row["day_of_week"] = ny.dayofweek
                    row["month"] = ny.month
                    row["is_weekend"] = int(ny.dayofweek >= 5)
                    row["is_peak_hour"] = int(ny.dayofweek < 5 and (7 <= ny.hour <= 9 or 16 <= ny.hour <= 19))
                    additions.append(row)
                if additions:
                    feat_df = pd.concat([feat_df, pd.DataFrame(additions)], ignore_index=True)
        out = generate_route_forecast(feat_df, art_dir, args.route_id, args.issue_time, args.horizon, route_meta=route_meta)
        print(json.dumps(out))


if __name__ == "__main__":
    main()
