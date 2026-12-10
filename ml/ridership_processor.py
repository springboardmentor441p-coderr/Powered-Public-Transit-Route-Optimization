"""
MTA / Transit Ridership CSV & JSON validator and aggregator for RouteRanker.
Rules enforced:
- Target is `ridership` sum across fare_class_category / payment_method per route/hour.
- `transfers` is tracked separately and NEVER added to `ridership`.
- Original route identifiers and punctuation are preserved verbatim.
- Genuine zeros (ridership == 0) are preserved; missing hours remain NaN/absent.
- Conflicting/invalid rows (negative counts, invalid dates, non-numeric values) are quarantined with reasons.
- Route identifiers are mapped against GTFS routes and unmatched routes are explicitly reported.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd


REQUIRED_RIDERSHIP_COLS = ["transit_timestamp", "bus_route", "ridership"]
OPTIONAL_RIDERSHIP_COLS = ["payment_method", "fare_class_category", "transfers"]


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def process_ridership_csv(
    csv_path: str,
    gtfs_routes: List[Dict[str, Any]],
    timezone_name: str = "America/New_York",
) -> Dict[str, Any]:
    """
    Validate, clean, aggregate, and align ridership records with GTFS routes.
    """
    raw_df = pd.read_csv(csv_path, dtype=str, keep_default_na=True)
    raw_sha = sha256_file(csv_path)
    total_raw_rows = int(len(raw_df))

    # Normalize column names lower/strip for validation check while preserving data
    col_map = {c.strip().lower(): c for c in raw_df.columns}
    missing_cols = [c for c in REQUIRED_RIDERSHIP_COLS if c not in col_map]
    if missing_cols:
        raise ValueError(f"Missing required ridership columns: {missing_cols}")

    df = pd.DataFrame()
    df["transit_timestamp_raw"] = raw_df[col_map["transit_timestamp"]].astype(str).str.strip()
    # Preserve original route identifiers & punctuation (trim surrounding whitespace only)
    df["bus_route"] = raw_df[col_map["bus_route"]].where(raw_df[col_map["bus_route"]].notna(), None)
    df.loc[df["bus_route"].notna(), "bus_route"] = df.loc[df["bus_route"].notna(), "bus_route"].astype(str).str.strip()
    df["ridership_raw"] = raw_df[col_map["ridership"]]
    df["transfers_raw"] = raw_df[col_map["transfers"]] if "transfers" in col_map else "0"
    df["payment_method"] = raw_df[col_map["payment_method"]] if "payment_method" in col_map else "unknown"
    df["fare_class_category"] = raw_df[col_map["fare_class_category"]] if "fare_class_category" in col_map else "all"

    # Column-level missing value audit on raw input
    raw_missing_report = {
        col: int(raw_df[orig_col].isna().sum())
        for col, orig_col in col_map.items()
    }

    # Remove exact raw duplicates and record count
    before_dedup = len(df)
    df = df.drop_duplicates().copy()
    exact_duplicates_removed = int(before_dedup - len(df))

    # Validate timestamps & convert/localize to agency timezone (explicitly handling DST)
    tz = ZoneInfo(timezone_name)
    parsed_ts = pd.to_datetime(df["transit_timestamp_raw"], errors="coerce")
    df["ts_parsed"] = parsed_ts

    # Validate numerics
    df["ridership_num"] = pd.to_numeric(df["ridership_raw"], errors="coerce")
    df["transfers_num"] = pd.to_numeric(df["transfers_raw"], errors="coerce")

    quarantine_reasons: List[Dict[str, Any]] = []
    invalid_ts_mask = df["ts_parsed"].isna()
    missing_route_mask = df["bus_route"].isna() | (df["bus_route"] == "")
    invalid_num_mask = df["ridership_num"].isna()
    negative_ridership_mask = df["ridership_num"].fillna(0) < 0
    negative_transfers_mask = df["transfers_num"].fillna(0) < 0

    quarantine_mask = (
        invalid_ts_mask
        | missing_route_mask
        | invalid_num_mask
        | negative_ridership_mask
        | negative_transfers_mask
    )

    if quarantine_mask.any():
        q_df = df[quarantine_mask].head(100)
        for idx, row in q_df.iterrows():
            reasons = []
            if pd.isna(row["ts_parsed"]):
                reasons.append("invalid_timestamp")
            if row["bus_route"] is None or row["bus_route"] == "":
                reasons.append("missing_bus_route")
            if pd.isna(row["ridership_num"]):
                reasons.append("invalid_numeric_ridership")
            elif row["ridership_num"] < 0:
                reasons.append("negative_ridership")
            if pd.notna(row["transfers_num"]) and row["transfers_num"] < 0:
                reasons.append("negative_transfers")
            quarantine_reasons.append({
                "row_index": int(idx),
                "bus_route": row["bus_route"],
                "transit_timestamp": row["transit_timestamp_raw"],
                "reasons": reasons,
            })

    clean_df = df[~quarantine_mask].copy()
    clean_df["transfers_num"] = clean_df["transfers_num"].fillna(0.0)

    # Localize naive timestamps safely with DST disambiguation
    if clean_df["ts_parsed"].dt.tz is None:
        # Handle ambiguous DST fall-back times deterministically (infer/NaT -> drop/quarantine if truly ambiguous)
        try:
            localized = clean_df["ts_parsed"].dt.tz_localize(tz, ambiguous=False, nonexistent="shift_forward")
        except Exception:
            localized = clean_df["ts_parsed"].dt.tz_localize(tz, ambiguous="NaT", nonexistent="shift_forward")
            clean_df = clean_df[localized.notna()].copy()
            localized = localized[localized.notna()]
        clean_df["ts_local"] = localized
    else:
        clean_df["ts_local"] = clean_df["ts_parsed"].dt.tz_convert(tz)

    # Floor to hour grain
    clean_df["hour_ts"] = clean_df["ts_local"].dt.floor("h")

    # Aggregate fare_class_category & payment_method into route/hour observations
    # IMPORTANT: ridership is summed; transfers are tracked separately and NEVER added to ridership.
    agg_df = (
        clean_df.groupby(["bus_route", "hour_ts"], as_index=False)
        .agg(
            ridership=("ridership_num", "sum"),
            transfers=("transfers_num", "sum"),
            fare_records_aggregated=("ridership_num", "count"),
        )
    )

    # Multi-stage GTFS route matching preserving exact identifiers first, then safe SBS normalization
    def canonical_route_key(name: str) -> str:
        s = name.strip().upper()
        if s.endswith("-SBS"):
            return s[:-4] + "+"
        return s

    gtfs_by_short: Dict[str, List[Dict[str, Any]]] = {}
    gtfs_by_raw_id: Dict[str, List[Dict[str, Any]]] = {}
    gtfs_by_canonical: Dict[str, List[Dict[str, Any]]] = {}
    for r in gtfs_routes:
        sn = str(r["route_short_name"]).strip()
        rid = str(r["route_id"]).strip()
        gtfs_by_short.setdefault(sn, []).append(r)
        gtfs_by_raw_id.setdefault(rid, []).append(r)
        gtfs_by_canonical.setdefault(canonical_route_key(sn), []).append(r)
        gtfs_by_canonical.setdefault(canonical_route_key(rid), []).append(r)

    distinct_csv_routes = set(agg_df["bus_route"].astype(str).unique())

    matched_rows: List[Dict[str, Any]] = []
    exact_matched_routes: set[str] = set()
    normalized_mappings: Dict[str, Dict[str, Any]] = {}
    unmatched_stats: Dict[str, Dict[str, Any]] = {}
    ambiguous_routes: Dict[str, int] = {}

    for _, row in agg_df.iterrows():
        br = str(row["bus_route"])
        match_method = "exact"
        candidates = gtfs_by_short.get(br) or gtfs_by_raw_id.get(br) or []

        if len(candidates) == 0:
            # Stage 2: Canonical SBS normalization (e.g. M15-SBS <-> M15+) only if unambiguous and no conflict
            norm_key = canonical_route_key(br)
            norm_candidates = gtfs_by_canonical.get(norm_key, [])
            # Deduplicate candidates by canonical route id
            seen_ids = set()
            unique_norm = []
            for c in norm_candidates:
                if c["id"] not in seen_ids:
                    seen_ids.add(c["id"])
                    unique_norm.append(c)
            # Only normalize if single GTFS target AND that target isn't already represented by a distinct exact CSV key
            if len(unique_norm) == 1:
                target = unique_norm[0]
                exact_aliases = {target["route_short_name"], target["route_id"]}
                if not (exact_aliases & distinct_csv_routes):
                    candidates = [target]
                    match_method = "normalized_sbs"
                    normalized_mappings[br] = {
                        "bus_route": br,
                        "matched_route_id": target["id"],
                        "matched_short_name": target["route_short_name"],
                        "rule": "canonical_sbs_plus_normalization",
                    }

        if len(candidates) == 0:
            entry = unmatched_stats.setdefault(br, {
                "bus_route": br,
                "route_hour_rows": 0,
                "total_ridership": 0.0,
                "total_transfers": 0.0,
            })
            entry["route_hour_rows"] += 1
            entry["total_ridership"] += float(row["ridership"])
            entry["total_transfers"] += float(row["transfers"])
            continue

        if len(candidates) > 1:
            ambiguous_routes[br] = ambiguous_routes.get(br, 0) + 1
        target_route = candidates[0]
        if match_method == "exact":
            exact_matched_routes.add(br)

        matched_rows.append({
            "agency_id": target_route["agency_id"],
            "route_id": target_route["id"],
            "route_short_name": target_route["route_short_name"],
            "bus_route_raw": br,
            "timestamp": row["hour_ts"].isoformat(),
            "ridership": float(row["ridership"]),
            "transfers": float(row["transfers"]),
            "fare_records_aggregated": int(row["fare_records_aggregated"]),
            "is_zero_observed": bool(float(row["ridership"]) == 0.0),
        })

    # Diagnose unmatched routes transparently (root-cause attribution)
    unmatched_diagnostics: List[Dict[str, Any]] = []
    for br, info in sorted(unmatched_stats.items(), key=lambda x: -x[1]["route_hour_rows"]):
        sbs_plus = f"{br}+"
        sbs_dash = f"{br}-SBS"
        has_sbs_counterpart = (sbs_plus in distinct_csv_routes or sbs_dash in distinct_csv_routes) and (
            bool(gtfs_by_raw_id.get(sbs_plus)) or bool(gtfs_by_short.get(sbs_dash))
        )
        is_zero_only = info["total_ridership"] == 0.0 and info["total_transfers"] == 0.0

        if has_sbs_counterpart:
            diagnosis = (
                f"Legacy non-SBS designation with 0 observed boardings; active corridor is tracked separately under {sbs_plus}/{sbs_dash}."
                if is_zero_only
                else f"Non-SBS variant designation alongside active {sbs_plus}/{sbs_dash} GTFS corridor; kept separate to prevent double counting."
            )
            status_code = "superseded_non_sbs_zero_only" if is_zero_only else "variant_conflict_with_sbs"
            counterpart = sbs_plus if gtfs_by_raw_id.get(sbs_plus) else sbs_dash
        elif is_zero_only:
            diagnosis = "Zero-only placeholder/non-revenue route identifier absent from active GTFS routes.txt."
            status_code = "unscheduled_zero_only_code"
            counterpart = None
        else:
            diagnosis = "Active ridership route identifier absent from active GTFS feed (check cross-borough or depot GTFS feeds)."
            status_code = "missing_from_gtfs_feed"
            counterpart = None

        unmatched_diagnostics.append({
            "bus_route": br,
            "route_hour_rows": int(info["route_hour_rows"]),
            "total_ridership": round(float(info["total_ridership"]), 1),
            "total_transfers": round(float(info["total_transfers"]), 1),
            "is_zero_only": is_zero_only,
            "status_code": status_code,
            "candidate_gtfs_counterpart": counterpart,
            "diagnosis": diagnosis,
        })

    obs_df = pd.DataFrame(matched_rows)
    zero_count = int(obs_df["is_zero_observed"].sum()) if not obs_df.empty else 0

    # Compute missing observation gaps per matched route within observed window (NEVER fill with 0)
    missing_gaps_by_route: Dict[str, int] = {}
    total_expected_hours = 0
    if not obs_df.empty:
        obs_df["ts_dt"] = pd.to_datetime(obs_df["timestamp"], utc=False)
        global_min = obs_df["ts_dt"].min()
        global_max = obs_df["ts_dt"].max()
        full_grid_len = int((global_max - global_min).total_seconds() // 3600) + 1
        for rid, grp in obs_df.groupby("route_id"):
            present = int(grp["ts_dt"].nunique())
            missing = max(0, full_grid_len - present)
            missing_gaps_by_route[str(rid)] = missing
            total_expected_hours += full_grid_len
        obs_df = obs_df.drop(columns=["ts_dt"])

    quality_report = {
        "file_path": csv_path,
        "sha256": raw_sha,
        "timezone": timezone_name,
        "raw_row_count": total_raw_rows,
        "raw_missing_values": raw_missing_report,
        "exact_duplicates_removed": exact_duplicates_removed,
        "quarantined_row_count": int(quarantine_mask.sum()),
        "quarantine_breakdown": {
            "invalid_timestamp": int(invalid_ts_mask.sum()),
            "missing_bus_route": int(missing_route_mask.sum()),
            "invalid_numeric_ridership": int(invalid_num_mask.sum()),
            "negative_ridership": int(negative_ridership_mask.sum()),
            "negative_transfers": int(negative_transfers_mask.sum()),
        },
        "quarantine_samples": quarantine_reasons[:25],
        "aggregated_route_hour_rows": int(len(agg_df)),
        "matched_route_hour_rows": int(len(obs_df)),
        "matched_route_count": int(obs_df["route_id"].nunique()) if not obs_df.empty else 0,
        "route_matching_summary": {
            "exact_matched_routes": len(exact_matched_routes),
            "normalized_matched_routes": list(normalized_mappings.values()),
            "ambiguous_routes": ambiguous_routes,
            "unmatched_route_count": len(unmatched_diagnostics),
        },
        "unmatched_bus_routes": unmatched_diagnostics,
        "genuine_zero_observations": zero_count,
        "total_missing_route_hour_gaps": int(sum(missing_gaps_by_route.values())),
        "observed_coverage_pct": round(
            (len(obs_df) / total_expected_hours * 100.0) if total_expected_hours > 0 else 0.0, 2
        ),
        "observation_window": {
            "start": str(obs_df["timestamp"].min()) if not obs_df.empty else None,
            "end": str(obs_df["timestamp"].max()) if not obs_df.empty else None,
        },
    }

    return {
        "observations": obs_df,
        "quality_report": quality_report,
        "missing_gaps_by_route": missing_gaps_by_route,
    }
