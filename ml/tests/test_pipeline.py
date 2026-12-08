"""
Pytest verification suite for RouteRanker Python ML & data processing modules.
Tests GTFS >24:00 parsing, calendar_dates exceptions, real zero preservation vs missing gaps,
exact-timestamp lag calculation, chronological split, model serialization, clustering, and intelligence ratios.
"""

import io
import os
import tempfile
import zipfile
from datetime import date

import numpy as np
import pandas as pd
import pytest

import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from gtfs_processor import parse_gtfs_time_seconds, get_active_services_for_date, process_gtfs_zip
from ridership_processor import process_ridership_csv
from feature_engineering import engineer_features
from forecasting import train_and_evaluate_models, generate_route_forecast
from clustering import run_route_clustering
from intelligence import compute_route_intelligence


def _build_test_gtfs_zip(path: str) -> None:
    files = {
        "agency.txt": "agency_id,agency_name,agency_url,agency_timezone\nMTA,MTA NYCT,https://mta.info,America/New_York\n",
        "routes.txt": "route_id,agency_id,route_short_name,route_long_name,route_type\nM1,MTA,M1,Fifth Ave / Madison Ave,3\nM2,MTA,M2,Adam Clayton Powell Blvd,3\nM3,MTA,M3,St Nicholas Ave,3\nM4,MTA,M4,Fort Tryon Park - Penn Sta,3\nM99,MTA,M99,Unobserved Test Route,3\n",
        "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nWKD,1,1,1,1,1,0,0,20260101,20261231\nSUN,0,0,0,0,0,0,1,20260101,20261231\n",
        "calendar_dates.txt": "service_id,date,exception_type\nWKD,20261014,2\nSUN,20261014,1\n",
        "stops.txt": "stop_id,stop_name,stop_lat,stop_lon\nS1,Stop 1,40.7500,-73.9800\nS2,Stop 2,40.7600,-73.9750\nS3,Stop 3,40.7700,-73.9700\nS4,Stop 4,40.7800,-73.9650\n",
        "trips.txt": "route_id,service_id,trip_id,direction_id\nM1,WKD,T1,0\nM1,WKD,T2,1\nM2,WKD,T3,0\nM3,WKD,T4,0\nM4,WKD,T5,0\nM99,WKD,T6,0\n",
        "stop_times.txt": (
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
            "T1,08:00:00,08:00:00,S1,1\n"
            "T1,08:30:00,08:30:00,S2,2\n"
            "T2,25:10:00,25:10:00,S2,1\n"
            "T2,25:45:00,25:45:00,S3,2\n"
            "T3,09:00:00,09:00:00,S2,1\n"
            "T3,09:35:00,09:35:00,S3,2\n"
            "T4,10:00:00,10:00:00,S1,1\n"
            "T4,10:40:00,10:40:00,S4,2\n"
            "T5,11:00:00,11:00:00,S3,1\n"
            "T5,11:25:00,11:25:00,S4,2\n"
            "T6,12:00:00,12:00:00,S1,1\n"
            "T6,12:20:00,12:20:00,S2,2\n"
        ),
    }
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)


def test_gtfs_post_midnight_and_calendar_exceptions():
    assert parse_gtfs_time_seconds("25:10:00") == 25 * 3600 + 10 * 60
    assert parse_gtfs_time_seconds("invalid") is None

    cal = pd.DataFrame([
        {"service_id": "WKD", "monday": 1, "tuesday": 1, "wednesday": 1, "thursday": 1, "friday": 1, "saturday": 0, "sunday": 0, "start_date": "20260101", "end_date": "20261231"},
        {"service_id": "SUN", "monday": 0, "tuesday": 0, "wednesday": 0, "thursday": 0, "friday": 0, "saturday": 0, "sunday": 1, "start_date": "20260101", "end_date": "20261231"},
    ])
    cal_dates = pd.DataFrame([
        {"service_id": "WKD", "date": "20261014", "exception_type": 2},
        {"service_id": "SUN", "date": "20261014", "exception_type": 1},
    ])
    # 2026-10-14 is Wednesday, overridden to SUN
    active = get_active_services_for_date(date(2026, 10, 14), cal, cal_dates)
    assert active == {"SUN"}


def test_ridership_aggregation_zeros_gaps_and_exact_lags():
    with tempfile.TemporaryDirectory() as tmp:
        gtfs_zip = os.path.join(tmp, "gtfs.zip")
        _build_test_gtfs_zip(gtfs_zip)
        gtfs_data = process_gtfs_zip(gtfs_zip)
        assert gtfs_data["quality_report"]["gtfs_post_midnight_stop_times"] == 2

        # Build 10 days of hourly data for M1..M4 with a deliberate missing gap at hour 3 on day 2 and a genuine zero at hour 2
        rows = []
        base = pd.Timestamp("2026-10-01T00:00:00")
        for day in range(10):
            for hr in range(24):
                ts = (base + pd.Timedelta(days=day, hours=hr)).strftime("%Y-%m-%dT%H:00:00")
                if day == 2 and hr == 3:
                    continue  # Missing observation gap — must stay absent, never 0
                for route, scale in [("M1", 40), ("M2", 30), ("M3", 25), ("M4", 20)]:
                    val = 0 if hr == 2 else int(scale + 15 * np.sin(hr / 3.0) + day)
                    rows.append({"transit_timestamp": ts, "bus_route": route, "fare_class_category": "OMNY", "ridership": val, "transfers": 5})
                    rows.append({"transit_timestamp": ts, "bus_route": route, "fare_class_category": "MetroCard", "ridership": 2 if hr != 2 else 0, "transfers": 3})
        # Add invalid negative row & unmatched route
        rows.append({"transit_timestamp": "2026-10-01T10:00:00", "bus_route": "M1", "fare_class_category": "Bad", "ridership": -4, "transfers": 1})
        rows.append({"transit_timestamp": "2026-10-01T10:00:00", "bus_route": "UNKNOWN99", "fare_class_category": "OMNY", "ridership": 12, "transfers": 1})

        csv_path = os.path.join(tmp, "ridership.csv")
        pd.DataFrame(rows).to_csv(csv_path, index=False)

        rid_res = process_ridership_csv(csv_path, gtfs_data["routes"])
        obs_df = rid_res["observations"]
        q = rid_res["quality_report"]

        assert q["quarantined_row_count"] == 1
        assert len(q["unmatched_bus_routes"]) == 1
        assert q["unmatched_bus_routes"][0]["bus_route"] == "UNKNOWN99"
        assert q["genuine_zero_observations"] > 0
        # Ensure transfers were NOT added to ridership
        m1_h2 = obs_df[(obs_df["route_short_name"] == "M1") & (obs_df["timestamp"].str.contains("T02:00:00"))]
        assert (m1_h2["ridership"] == 0).all()
        assert (m1_h2["transfers"] == 8).all()

        # Verify exact timestamp lags do NOT shift across the missing gap at day 2 hour 3
        feat_df = engineer_features(obs_df, gtfs_data["routes"])
        m1_gap_after = feat_df[
            (feat_df["route_short_name"] == "M1")
            & (feat_df["ts"].dt.strftime("%Y-%m-%d %H") == "2026-10-03 04")
        ]
        assert len(m1_gap_after) == 1
        assert pd.isna(m1_gap_after["lag_1h_ridership"].iloc[0])

        # Verify clustering, intelligence, training, and inference
        art_dir = os.path.join(tmp, "artifacts")
        cluster_rep = run_route_clustering(gtfs_data["routes"], obs_df, art_dir)
        assert cluster_rep["supported"] is True
        assert "pca_loadings" in cluster_rep
        assert any("dbscan_label" in pt for pt in cluster_rep["routes"])

        intel = compute_route_intelligence(gtfs_data["routes"], obs_df, cluster_rep)
        unranked_ids = [u["route_short_name"] for u in intel["rankings_by_indicator"]["demand_per_trip"]["unranked"]]
        assert "M99" in unranked_ids
        ranked_m1 = next(r for r in intel["route_profiles"] if r["route_short_name"] == "M1")
        assert 0.0 <= ranked_m1["composite_priority"] <= 100.0
        assert len(ranked_m1["peak_hours"]) == 3
        assert len(ranked_m1["data_quality_warnings"]) >= 0

        eval_rep = train_and_evaluate_models(feat_df, art_dir, "test-v1")
        assert os.path.exists(os.path.join(art_dir, "demand_model.joblib"))
        assert len(eval_rep["model_comparisons"]) == 5
        assert "residual_calibration" in eval_rep
        assert "feature_importances" in eval_rep
        assert "split_regime_analysis" in eval_rep

        m1_meta = next(r for r in gtfs_data["routes"] if r["id"] == "MTA::M1")
        fc = generate_route_forecast(feat_df, art_dir, "MTA::M1", horizon_hours=12, route_meta=m1_meta)
        assert fc["supported"] is True
        assert len(fc["forecasts"]) > 0
        first_pt = fc["forecasts"][0]
        assert first_pt["lower_90"] <= first_pt["lower_50"] <= first_pt["predicted_ridership"] <= first_pt["upper_50"] <= first_pt["upper_90"]
        assert "baseline_seasonal_ridership" in first_pt
        assert fc["window_metrics"] is not None

        fc_latest = generate_route_forecast(feat_df, art_dir, "MTA::M1", issue_time_iso="latest", horizon_hours=6, route_meta=m1_meta)
        assert fc_latest["supported"] is True
        assert fc_latest["issue_mode"] == "latest"
        assert len(fc_latest["forecasts"]) == 6
        assert all(p["actual_ridership"] is None for p in fc_latest["forecasts"])

        fc_unobs = generate_route_forecast(feat_df, art_dir, "MTA::M99", horizon_hours=12)
        assert fc_unobs["supported"] is False


def test_canonical_sbs_matching_and_unmatched_diagnosis():
    with tempfile.TemporaryDirectory() as tmp:
        gtfs_zip = os.path.join(tmp, "gtfs_sbs.zip")
        files = {
            "agency.txt": "agency_id,agency_name,agency_url,agency_timezone\nMTA,MTA NYCT,https://mta.info,America/New_York\n",
            "routes.txt": "route_id,agency_id,route_short_name,route_long_name,route_type\nM14A+,MTA,M14A-SBS,14th St SBS,3\nM15+,MTA,M15+,2nd Ave SBS,3\nM99,MTA,M99,Zero Trips,3\n",
            "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nWKD,1,1,1,1,1,0,0,20260101,20261231\n",
            "stops.txt": "stop_id,stop_name,stop_lat,stop_lon\nS1,Stop 1,40.73,-73.99\nS2,Stop 2,40.74,-73.98\n",
            "trips.txt": "route_id,service_id,trip_id,direction_id\nM14A+,WKD,T1,0\nM15+,WKD,T2,0\n",
            "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence\nT1,08:00:00,08:00:00,S1,1\nT1,08:20:00,08:20:00,S2,2\nT2,09:00:00,09:00:00,S1,1\nT2,09:20:00,09:20:00,S2,2\n",
        }
        with zipfile.ZipFile(gtfs_zip, "w") as zf:
            for name, content in files.items():
                zf.writestr(name, content)
        gtfs_data = process_gtfs_zip(gtfs_zip)
        assert gtfs_data["quality_report"]["summary"]["routes_with_trips"] == 2
        assert gtfs_data["quality_report"]["summary"]["routes_without_trips"] == 1

        csv_path = os.path.join(tmp, "ridership.csv")
        pd.DataFrame([
            {"transit_timestamp": "2026-10-10T08:00:00", "bus_route": "M14A+", "fare_class_category": "OMNY", "ridership": 100, "transfers": 10},
            {"transit_timestamp": "2026-10-10T08:00:00", "bus_route": "M14A", "fare_class_category": "OMNY", "ridership": 0, "transfers": 0},
            {"transit_timestamp": "2026-10-10T08:00:00", "bus_route": "M15-SBS", "fare_class_category": "OMNY", "ridership": 50, "transfers": 5},
        ]).to_csv(csv_path, index=False)

        rid_res = process_ridership_csv(csv_path, gtfs_data["routes"])
        q = rid_res["quality_report"]
        assert any(
            m["bus_route"] == "M15-SBS" and m["matched_short_name"] == "M15+"
            for m in q["route_matching_summary"]["normalized_matched_routes"]
        )
        assert any(
            u["bus_route"] == "M14A" and u["status_code"] == "superseded_non_sbs_zero_only"
            for u in q["unmatched_bus_routes"]
        )

