"""
GTFS ZIP validator and processor for RouteRanker.
Handles agency-scoped route identifiers, >24:00:00 GTFS times,
calendar + calendar_dates exceptions, foreign-key checks,
route geometry extraction, and shared-stop overlap analysis.
"""

from __future__ import annotations

import hashlib
import io
import math
import os
import zipfile
from dataclasses import dataclass
from datetime import datetime, date, timedelta
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


REQUIRED_GTFS_FILES = ["agency.txt", "routes.txt", "trips.txt", "stop_times.txt", "stops.txt"]
OPTIONAL_GTFS_FILES = ["calendar.txt", "calendar_dates.txt", "shapes.txt", "frequencies.txt"]


def parse_gtfs_time_seconds(time_str: Any) -> Optional[int]:
    """Parse GTFS HH:MM:SS time strings, including >= 24:00:00 service hours."""
    if pd.isna(time_str):
        return None
    s = str(time_str).strip()
    if not s or ":" not in s:
        return None
    parts = s.split(":")
    if len(parts) != 3:
        return None
    try:
        h, m, sec = int(parts[0]), int(parts[1]), int(parts[2])
        if h < 0 or m < 0 or m >= 60 or sec < 0 or sec >= 60:
            return None
        return h * 3600 + m * 60 + sec
    except ValueError:
        return None


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance between two lat/lon points in km."""
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def compute_polyline_km(coords: List[List[float]]) -> float:
    if len(coords) < 2:
        return 0.0
    total = 0.0
    for i in range(1, len(coords)):
        total += haversine_km(coords[i - 1][0], coords[i - 1][1], coords[i][0], coords[i][1])
    return round(total, 3)


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def get_active_services_for_date(
    target_date: date,
    calendar_df: Optional[pd.DataFrame],
    calendar_dates_df: Optional[pd.DataFrame],
) -> set[str]:
    """Resolve active service_ids on target_date using calendar.txt and calendar_dates.txt exceptions."""
    active: set[str] = set()
    ymd = int(target_date.strftime("%Y%m%d"))
    weekday_cols = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    day_col = weekday_cols[target_date.weekday()]

    if calendar_df is not None and not calendar_df.empty and day_col in calendar_df.columns:
        df = calendar_df.copy()
        df["start_date_i"] = pd.to_numeric(df["start_date"], errors="coerce")
        df["end_date_i"] = pd.to_numeric(df["end_date"], errors="coerce")
        df[day_col] = pd.to_numeric(df[day_col], errors="coerce").fillna(0).astype(int)
        mask = (df["start_date_i"] <= ymd) & (df["end_date_i"] >= ymd) & (df[day_col] == 1)
        active.update(df.loc[mask, "service_id"].astype(str).tolist())

    if calendar_dates_df is not None and not calendar_dates_df.empty:
        cd = calendar_dates_df.copy()
        cd["date_i"] = pd.to_numeric(cd["date"], errors="coerce")
        cd["exception_type_i"] = pd.to_numeric(cd["exception_type"], errors="coerce")
        day_ex = cd[cd["date_i"] == ymd]
        for _, row in day_ex.iterrows():
            sid = str(row["service_id"])
            if row["exception_type_i"] == 1:
                active.add(sid)
            elif row["exception_type_i"] == 2:
                active.discard(sid)

    return active


def process_gtfs_zip(zip_path: str, max_routes: Optional[int] = None) -> Dict[str, Any]:
    """
    Validate and parse a GTFS ZIP archive into structured network tables,
    route geometry, scheduled service metrics, stop overlap, and quality audit.
    """
    if not os.path.exists(zip_path):
        raise FileNotFoundError(f"GTFS archive not found: {zip_path}")

    file_hash = sha256_file(zip_path)
    quality: Dict[str, Any] = {
        "file_path": zip_path,
        "sha256": file_hash,
        "missing_required_files": [],
        "present_optional_files": [],
        "foreign_key_issues": {},
        "stop_time_sequence_issues": 0,
        "schedule_duration_anomalies": 0,
        "gtfs_post_midnight_stop_times": 0,
        "duplicates_removed": {},
    }

    tables: Dict[str, pd.DataFrame] = {}
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = {os.path.basename(n): n for n in zf.namelist() if not n.endswith("/")}
        for req in REQUIRED_GTFS_FILES:
            if req not in names:
                quality["missing_required_files"].append(req)
        if quality["missing_required_files"]:
            raise ValueError(f"Missing required GTFS files: {quality['missing_required_files']}")

        for fname in REQUIRED_GTFS_FILES + OPTIONAL_GTFS_FILES:
            if fname in names:
                if fname in OPTIONAL_GTFS_FILES:
                    quality["present_optional_files"].append(fname)
                with zf.open(names[fname]) as f:
                    raw_bytes = f.read()
                    if len(raw_bytes.strip()) == 0:
                        tables[fname] = pd.DataFrame()
                    else:
                        tables[fname] = pd.read_csv(io.BytesIO(raw_bytes), dtype=str, keep_default_na=True)

    agency_df = tables["agency.txt"]
    routes_df = tables["routes.txt"]
    trips_df = tables["trips.txt"]
    stop_times_df = tables["stop_times.txt"]
    stops_df = tables["stops.txt"]
    calendar_df = tables.get("calendar.txt")
    calendar_dates_df = tables.get("calendar_dates.txt")
    shapes_df = tables.get("shapes.txt")
    frequencies_df = tables.get("frequencies.txt")

    # Deduplicate exact rows and record counts
    for name in ["routes.txt", "trips.txt", "stops.txt"]:
        df = tables[name]
        before = len(df)
        deduped = df.drop_duplicates().copy()
        diff = before - len(deduped)
        tables[name] = deduped
        if diff > 0:
            quality["duplicates_removed"][name] = int(diff)

    agency_df = tables["agency.txt"]
    routes_df = tables["routes.txt"]
    trips_df = tables["trips.txt"]
    stop_times_df = tables["stop_times.txt"]
    stops_df = tables["stops.txt"]

    quality["missing_values"] = {
        "routes_missing_short_name": int(routes_df["route_short_name"].isna().sum()) if "route_short_name" in routes_df.columns else len(routes_df),
        "routes_missing_long_name": int(routes_df["route_long_name"].isna().sum()) if "route_long_name" in routes_df.columns else len(routes_df),
        "stops_missing_coordinates": int((stops_df["stop_lat"].isna() | stops_df["stop_lon"].isna()).sum()),
        "trips_missing_shape_id": int(trips_df["shape_id"].isna().sum()) if "shape_id" in trips_df.columns else len(trips_df),
    }

    default_agency_id = str(agency_df["agency_id"].iloc[0]) if "agency_id" in agency_df.columns and len(agency_df) > 0 and pd.notna(agency_df["agency_id"].iloc[0]) else "MTA"
    default_agency_name = str(agency_df["agency_name"].iloc[0]) if "agency_name" in agency_df.columns and len(agency_df) > 0 else default_agency_id
    agency_tz = str(agency_df["agency_timezone"].iloc[0]) if "agency_timezone" in agency_df.columns and len(agency_df) > 0 else "America/New_York"

    if "agency_id" not in routes_df.columns:
        routes_df["agency_id"] = default_agency_id
    else:
        routes_df["agency_id"] = routes_df["agency_id"].fillna(default_agency_id).astype(str)

    # Filter routes if max_routes requested (keep deterministic order)
    if max_routes is not None and len(routes_df) > max_routes:
        routes_df = routes_df.head(max_routes).copy()

    valid_route_ids = set(routes_df["route_id"].astype(str))
    trips_df["route_id"] = trips_df["route_id"].astype(str)
    fk_bad_trips = int((~trips_df["route_id"].isin(valid_route_ids)).sum())
    if fk_bad_trips > 0:
        quality["foreign_key_issues"]["trips_missing_route_id"] = fk_bad_trips
    trips_df = trips_df[trips_df["route_id"].isin(valid_route_ids)].copy()

    valid_trip_ids = set(trips_df["trip_id"].astype(str))
    valid_stop_ids = set(stops_df["stop_id"].astype(str))

    stop_times_df = stop_times_df[stop_times_df["trip_id"].astype(str).isin(valid_trip_ids)].copy()
    fk_bad_stops = int((~stop_times_df["stop_id"].astype(str).isin(valid_stop_ids)).sum())
    if fk_bad_stops > 0:
        quality["foreign_key_issues"]["stop_times_missing_stop_id"] = fk_bad_stops
    stop_times_df = stop_times_df[stop_times_df["stop_id"].astype(str).isin(valid_stop_ids)].copy()

    # Parse stop_times departure/arrival including >= 24:00:00
    stop_times_df["dep_sec"] = stop_times_df["departure_time"].apply(parse_gtfs_time_seconds)
    stop_times_df["arr_sec"] = stop_times_df["arrival_time"].apply(parse_gtfs_time_seconds)
    stop_times_df["stop_seq_num"] = pd.to_numeric(stop_times_df["stop_sequence"], errors="coerce")

    post_midnight = int(((stop_times_df["dep_sec"].fillna(0) >= 86400) | (stop_times_df["arr_sec"].fillna(0) >= 86400)).sum())
    quality["gtfs_post_midnight_stop_times"] = post_midnight

    # Check stop sequence monotonicity per trip
    stop_times_sorted = stop_times_df.sort_values(["trip_id", "stop_seq_num"])
    seq_diffs = stop_times_sorted.groupby("trip_id")["stop_seq_num"].diff()
    quality["stop_time_sequence_issues"] = int((seq_diffs <= 0).sum())

    # Trip durations and start/end windows
    trip_stats = (
        stop_times_sorted.groupby("trip_id")
        .agg(
            start_sec=("dep_sec", "min"),
            end_sec=("arr_sec", "max"),
            stop_count=("stop_id", "count"),
        )
        .reset_index()
    )
    trip_stats["duration_sec"] = trip_stats["end_sec"] - trip_stats["start_sec"]
    bad_durations = int((trip_stats["duration_sec"] <= 0).sum())
    quality["schedule_duration_anomalies"] = bad_durations
    trip_stats.loc[trip_stats["duration_sec"] <= 0, "duration_sec"] = np.nan
    trip_stats["duration_min"] = trip_stats["duration_sec"] / 60.0

    # Merge trips with trip_stats
    trips_enriched = trips_df.merge(trip_stats, on="trip_id", how="left")

    # Determine a representative weekday / weekend service day from calendar
    rep_weekday_services: set[str] = set()
    rep_weekend_services: set[str] = set()
    if calendar_df is not None and not calendar_df.empty:
        start_min = pd.to_numeric(calendar_df["start_date"], errors="coerce").dropna().min()
        end_max = pd.to_numeric(calendar_df["end_date"], errors="coerce").dropna().max()
        if pd.notna(start_min) and pd.notna(end_max):
            d_start = datetime.strptime(str(int(start_min)), "%Y%m%d").date()
            d_end = datetime.strptime(str(int(end_max)), "%Y%m%d").date()
            mid = d_start + (d_end - d_start) // 2
            # Find Wednesday and Sunday near mid
            wed = mid + timedelta(days=(2 - mid.weekday()) % 7)
            sun = mid + timedelta(days=(6 - mid.weekday()) % 7)
            rep_weekday_services = get_active_services_for_date(wed, calendar_df, calendar_dates_df)
            rep_weekend_services = get_active_services_for_date(sun, calendar_df, calendar_dates_df)

    if not rep_weekday_services:
        # Fallback if calendar.txt absent or empty
        rep_weekday_services = set(trips_enriched["service_id"].astype(str).unique())

    # Build stops lookup
    stops_df["stop_lat_f"] = pd.to_numeric(stops_df["stop_lat"], errors="coerce")
    stops_df["stop_lon_f"] = pd.to_numeric(stops_df["stop_lon"], errors="coerce")
    stops_clean = stops_df.dropna(subset=["stop_lat_f", "stop_lon_f"]).copy()
    stops_map = stops_clean.set_index("stop_id")[["stop_name", "stop_lat_f", "stop_lon_f"]].to_dict("index")

    # Build shapes lookup
    shapes_map: Dict[str, List[List[float]]] = {}
    if shapes_df is not None and not shapes_df.empty:
        shapes_df["lat_f"] = pd.to_numeric(shapes_df["shape_pt_lat"], errors="coerce")
        shapes_df["lon_f"] = pd.to_numeric(shapes_df["shape_pt_lon"], errors="coerce")
        shapes_df["seq_i"] = pd.to_numeric(shapes_df["shape_pt_sequence"], errors="coerce")
        shapes_clean = shapes_df.dropna(subset=["lat_f", "lon_f", "seq_i"]).sort_values(["shape_id", "seq_i"])
        for sid, grp in shapes_clean.groupby("shape_id"):
            pts = grp[["lat_f", "lon_f"]].values.tolist()
            # Downsample long polylines for crisp browser rendering while preserving fidelity
            if len(pts) > 80:
                step = max(1, len(pts) // 80)
                sampled = pts[::step]
                if sampled[-1] != pts[-1]:
                    sampled.append(pts[-1])
                pts = sampled
            shapes_map[str(sid)] = [[round(float(p[0]), 6), round(float(p[1]), 6)] for p in pts]

    # Pre-index stops per trip
    trip_stops_grouped = stop_times_sorted.groupby("trip_id")["stop_id"].apply(list).to_dict()

    # Build agency-scoped route entities
    routes_out: List[Dict[str, Any]] = []
    route_stop_sets: Dict[str, set[str]] = {}
    route_stop_sequences: Dict[str, List[str]] = {}
    used_stop_ids: set[str] = set()

    for _, r in routes_df.iterrows():
        raw_rid = str(r["route_id"])
        ag_id = str(r["agency_id"])
        scoped_id = f"{ag_id}::{raw_rid}"
        short_name = str(r["route_short_name"]) if pd.notna(r.get("route_short_name")) else raw_rid
        long_name = str(r["route_long_name"]) if pd.notna(r.get("route_long_name")) else short_name
        route_color = str(r["route_color"]) if pd.notna(r.get("route_color")) and str(r.get("route_color")).strip() else "14B8A6"

        rtrips = trips_enriched[trips_enriched["route_id"] == raw_rid]
        wk_trips = rtrips[rtrips["service_id"].astype(str).isin(rep_weekday_services)]
        if wk_trips.empty:
            wk_trips = rtrips

        scheduled_trips_weekday = int(len(wk_trips))
        scheduled_trips_weekend = int(len(rtrips[rtrips["service_id"].astype(str).isin(rep_weekend_services)])) if rep_weekend_services else 0
        avg_dur_min = float(wk_trips["duration_min"].dropna().mean()) if not wk_trips["duration_min"].dropna().empty else 30.0
        total_service_hours_weekday = float((wk_trips["duration_min"].dropna().sum()) / 60.0) if not wk_trips["duration_min"].dropna().empty else (scheduled_trips_weekday * avg_dur_min / 60.0)

        # Service window
        min_start = wk_trips["start_sec"].dropna().min()
        max_end = wk_trips["end_sec"].dropna().max()
        service_span_hours = round((float(max_end) - float(min_start)) / 3600.0, 2) if pd.notna(min_start) and pd.notna(max_end) and max_end > min_start else 0.0
        freq_per_hour = round(scheduled_trips_weekday / service_span_hours, 2) if service_span_hours > 0 else 0.0

        # Collect stops across route trips
        r_stops: set[str] = set()
        rep_seq: List[str] = []
        for tid in rtrips["trip_id"].astype(str):
            slist = trip_stops_grouped.get(tid, [])
            r_stops.update(slist)
            if len(slist) > len(rep_seq):
                rep_seq = slist

        used_stop_ids.update(r_stops)
        route_stop_sets[scoped_id] = r_stops
        route_stop_sequences[scoped_id] = rep_seq

        # Geometry from shapes.txt or representative stop sequence
        coords: List[List[float]] = []
        if "shape_id" in rtrips.columns and not rtrips["shape_id"].dropna().empty:
            top_shape = str(rtrips["shape_id"].dropna().mode().iloc[0])
            coords = shapes_map.get(top_shape, [])
        if not coords and rep_seq:
            coords = [
                [round(float(stops_map[sid]["stop_lat_f"]), 6), round(float(stops_map[sid]["stop_lon_f"]), 6)]
                for sid in rep_seq if sid in stops_map
            ]

        length_km = compute_polyline_km(coords)
        directions = sorted(rtrips["direction_id"].dropna().astype(str).unique().tolist()) if "direction_id" in rtrips.columns else []

        # Hourly scheduled departures on representative weekday
        hourly_departures = {str(h): 0 for h in range(24)}
        for s_sec in wk_trips["start_sec"].dropna():
            h = int((float(s_sec) // 3600) % 24)
            hourly_departures[str(h)] += 1

        routes_out.append({
            "id": scoped_id,
            "agency_id": ag_id,
            "agency_name": default_agency_name,
            "route_id": raw_rid,
            "route_short_name": short_name,
            "route_long_name": long_name,
            "route_color": route_color,
            "directions": directions,
            "stop_count": len(r_stops),
            "route_length_km": length_km,
            "scheduled_trips_weekday": scheduled_trips_weekday,
            "scheduled_trips_weekend": scheduled_trips_weekend,
            "avg_trip_duration_min": round(avg_dur_min, 2),
            "scheduled_service_hours_weekday": round(total_service_hours_weekday, 2),
            "service_span_hours": service_span_hours,
            "service_frequency_per_hour": freq_per_hour,
            "hourly_departures": hourly_departures,
            "has_scheduled_trips": bool(len(rtrips) > 0),
            "has_geometry": bool(len(coords) >= 2),
            "geometry": coords,
            "stop_ids": sorted(list(r_stops)),
            "representative_stop_sequence": rep_seq,
        })

    # Shared-stop overlap & corridor similarity
    stop_to_routes: Dict[str, List[str]] = {}
    for rid, sset in route_stop_sets.items():
        for sid in sset:
            stop_to_routes.setdefault(sid, []).append(rid)

    overlap_edges: List[Dict[str, Any]] = []
    route_ids_list = [r["id"] for r in routes_out]
    for i in range(len(route_ids_list)):
        r1 = route_ids_list[i]
        s1 = route_stop_sets[r1]
        if not s1:
            continue
        for j in range(i + 1, len(route_ids_list)):
            r2 = route_ids_list[j]
            s2 = route_stop_sets[r2]
            if not s2:
                continue
            shared = s1.intersection(s2)
            if len(shared) >= 2:
                union = s1.union(s2)
                jaccard = len(shared) / len(union)
                pct_r1 = len(shared) / len(s1)
                pct_r2 = len(shared) / len(s2)
                overlap_edges.append({
                    "route_a": r1,
                    "route_b": r2,
                    "shared_stop_count": len(shared),
                    "jaccard_similarity": round(jaccard, 4),
                    "overlap_pct_a": round(pct_r1 * 100, 1),
                    "overlap_pct_b": round(pct_r2 * 100, 1),
                })

    overlap_edges.sort(key=lambda x: x["shared_stop_count"], reverse=True)

    # Compute per-route shared_stop_pct
    shared_pct_by_route: Dict[str, float] = {}
    for r in routes_out:
        sset = route_stop_sets[r["id"]]
        if not sset:
            shared_pct_by_route[r["id"]] = 0.0
        else:
            shared_cnt = sum(1 for sid in sset if len(stop_to_routes.get(sid, [])) > 1)
            shared_pct_by_route[r["id"]] = round((shared_cnt / len(sset)) * 100, 1)
        r["shared_stop_pct"] = shared_pct_by_route[r["id"]]

    stops_out = [
        {
            "stop_id": sid,
            "stop_name": str(stops_map[sid]["stop_name"]),
            "lat": round(float(stops_map[sid]["stop_lat_f"]), 6),
            "lon": round(float(stops_map[sid]["stop_lon_f"]), 6),
            "route_count": len(stop_to_routes.get(sid, [])),
            "routes": stop_to_routes.get(sid, []),
        }
        for sid in used_stop_ids if sid in stops_map
    ]

    # Build compact trip schedule index for GTFS-Realtime trip/stop matching
    trip_schedules: Dict[str, Any] = {}
    route_agency_map = dict(zip(routes_df["route_id"].astype(str), routes_df["agency_id"].astype(str)))
    trip_meta_lookup = {}
    has_dir = "direction_id" in trips_enriched.columns
    has_srv = "service_id" in trips_enriched.columns
    has_head = "trip_headsign" in trips_enriched.columns
    has_shape = "shape_id" in trips_enriched.columns

    for tid, raw_rid, dir_v, srv_v, head_v, shape_v in zip(
        trips_enriched["trip_id"].astype(str),
        trips_enriched["route_id"].astype(str),
        trips_enriched["direction_id"] if has_dir else [None] * len(trips_enriched),
        trips_enriched["service_id"] if has_srv else [None] * len(trips_enriched),
        trips_enriched["trip_headsign"] if has_head else [None] * len(trips_enriched),
        trips_enriched["shape_id"] if has_shape else [None] * len(trips_enriched),
    ):
        ag_id = route_agency_map.get(raw_rid, default_agency_id)
        trip_meta_lookup[tid] = {
            "r": f"{ag_id}::{raw_rid}",
            "rr": raw_rid,
            "d": str(dir_v) if pd.notna(dir_v) else None,
            "s": str(srv_v) if pd.notna(srv_v) else None,
            "h": str(head_v) if pd.notna(head_v) else None,
            "sh": str(shape_v) if pd.notna(shape_v) else None,
            "st": [],
        }

    for tid, grp in stop_times_sorted.groupby("trip_id", sort=False):
        tid_s = str(tid)
        meta = trip_meta_lookup.get(tid_s)
        if meta is None:
            continue
        st_rows = []
        for sid, seq, arr_s, dep_s in zip(
            grp["stop_id"].astype(str),
            grp["stop_seq_num"],
            grp["arr_sec"],
            grp["dep_sec"],
        ):
            seq_val = int(seq) if pd.notna(seq) else None
            arr_val = int(arr_s) if pd.notna(arr_s) else None
            dep_val = int(dep_s) if pd.notna(dep_s) else None
            st_rows.append([sid, seq_val, arr_val, dep_val])
        meta["st"] = st_rows
        trip_schedules[tid_s] = meta

    routes_with_trips = sum(1 for r in routes_out if r["has_scheduled_trips"])
    quality["summary"] = {
        "agencies": int(len(agency_df)),
        "routes_processed": len(routes_out),
        "routes_with_trips": routes_with_trips,
        "routes_without_trips": len(routes_out) - routes_with_trips,
        "trips_processed": int(len(trips_enriched)),
        "stops_used": len(stops_out),
        "stop_times_processed": int(len(stop_times_df)),
        "timezone": agency_tz,
        "has_shapes": bool(shapes_df is not None and not shapes_df.empty),
        "has_frequencies": bool(frequencies_df is not None and not frequencies_df.empty),
    }

    return {
        "agency": {
            "agency_id": default_agency_id,
            "agency_name": default_agency_name,
            "timezone": agency_tz,
        },
        "routes": routes_out,
        "stops": stops_out,
        "overlap_edges": overlap_edges[:200],
        "trip_schedules": trip_schedules,
        "quality_report": quality,
    }
