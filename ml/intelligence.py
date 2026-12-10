"""
Route Intelligence and Explainable Review Priorities engine for RouteRanker.
Rules enforced:
- Uses matched-period ratio of sums (never average of daily ratios).
- Routes failing eligibility checks appear explicitly as unranked with explanation.
- Never fabricates crowding, underperforming, balanced, efficient, or inefficient labels.
- Every ranking includes indicator name, formula, direction, observation period, peer group,
  denominator, eligible observations, missing info, and ranking reason.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional
import numpy as np
import pandas as pd


INDICATORS = {
    "composite_priority": {
        "name": "Composite Operational Review Score",
        "formula": "35% Pct(Demand/Trip) + 35% Pct(Demand/Service Hr) + 15% Pct(Variability CV) + 15% Pct(Shared-Stop Overlap)",
        "direction": "descending (0-100 multi-factor review triage score)",
        "denominator": "Percentile-normalized ranks across eligible observed routes",
    },
    "demand_per_trip": {
        "name": "Observed Demand per Scheduled Trip",
        "formula": "SUM(matched_ridership) / SUM(matched_scheduled_trips)",
        "direction": "descending (higher demand-to-trip intensity reviewed first)",
        "denominator": "Matched scheduled GTFS trips across observed calendar days",
    },
    "demand_per_service_hour": {
        "name": "Observed Demand per Scheduled Service Hour",
        "formula": "SUM(matched_ridership) / SUM(matched_scheduled_service_hours)",
        "direction": "descending (higher boardings per scheduled vehicle-hour reviewed first)",
        "denominator": "Matched scheduled GTFS vehicle service hours across observed calendar days",
    },
    "demand_variability_cv": {
        "name": "Hourly Demand Variability (CV)",
        "formula": "STD(hourly_ridership) / MEAN(hourly_ridership)",
        "direction": "descending (higher hourly demand volatility reviewed first)",
        "denominator": "Mean hourly observed ridership across eligible hours",
    },
    "corridor_overlap_pct": {
        "name": "Shared-Stop Corridor Overlap",
        "formula": "(shared_stops_with_other_routes / total_route_stops) * 100",
        "direction": "descending (higher stop overlap with neighboring routes reviewed first)",
        "denominator": "Total unique GTFS stops served by the route",
    },
}


def compute_route_intelligence(
    gtfs_routes: List[Dict[str, Any]],
    obs_df: pd.DataFrame,
    cluster_report: Optional[Dict[str, Any]] = None,
    min_observed_hours: int = 24,
) -> Dict[str, Any]:
    cluster_map: Dict[str, Dict[str, Any]] = {}
    if cluster_report and cluster_report.get("supported"):
        for r in cluster_report.get("routes", []):
            cluster_map[r["route_id"]] = r

    has_obs = not obs_df.empty
    obs_period_str = "GTFS Schedule Only (no ridership observations)"
    obs_by_route: Dict[str, pd.DataFrame] = {}

    if has_obs:
        df = obs_df.copy()
        df["ts"] = pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert("America/New_York")
        df["date_str"] = df["ts"].dt.strftime("%Y-%m-%d")
        df["hour"] = df["ts"].dt.hour
        df["day_of_week"] = df["ts"].dt.day_of_week
        df["is_weekend"] = df["day_of_week"] >= 5
        obs_period_str = f"{df['date_str'].min()} to {df['date_str'].max()}"
        for rid, grp in df.groupby("route_id"):
            obs_by_route[str(rid)] = grp

    route_metrics: List[Dict[str, Any]] = []
    for r in gtfs_routes:
        rid = r["id"]
        grp = obs_by_route.get(rid)
        sched_wk = float(r.get("scheduled_trips_weekday", 0) or 0)
        sched_we = float(r.get("scheduled_trips_weekend", 0) or 0)
        avg_dur_min = float(r.get("avg_trip_duration_min", 30.0) or 30.0)
        cluster_info = cluster_map.get(rid)
        peer_group = cluster_info["cluster_label"] if cluster_info else "Unassigned"
        dbscan_label = cluster_info.get("dbscan_label", "Unassigned") if cluster_info else "Unassigned"

        quality_warnings: List[str] = []
        if sched_wk == 0:
            quality_warnings.append("Zero scheduled weekday trips in active Manhattan GTFS feed.")
        if not r.get("geometry") or len(r.get("geometry", [])) < 2:
            quality_warnings.append("Missing GTFS polyline shape/geometry in active feed.")

        if grp is not None and not grp.empty:
            observed_hours = int(len(grp))
            observed_days = grp[["date_str", "is_weekend"]].drop_duplicates()
            n_days = int(len(observed_days))

            matched_sched_trips = 0.0
            for _, drow in observed_days.iterrows():
                matched_sched_trips += sched_we if drow["is_weekend"] else sched_wk
                if drow["is_weekend"] and sched_we == 0:
                    matched_sched_trips += sched_wk

            matched_service_hours = matched_sched_trips * avg_dur_min / 60.0
            total_ridership = float(grp["ridership"].sum())
            total_transfers = float(grp["transfers"].sum())
            mean_hourly = float(grp["ridership"].mean())
            std_hourly = float(grp["ridership"].std() or 0.0)
            cv = (std_hourly / mean_hourly) if mean_hourly > 0 else 0.0

            d_per_trip = (total_ridership / matched_sched_trips) if matched_sched_trips > 0 else None
            d_per_hour = (total_ridership / matched_service_hours) if matched_service_hours > 0 else None

            expected_hours = max(24, n_days * 24)
            coverage_pct = round(min(100.0, observed_hours / expected_hours * 100.0), 1)
            missing_hours = max(0, expected_hours - observed_hours)

            # Peak demand periods
            by_hr = grp.groupby("hour", as_index=False)["ridership"].mean().sort_values("ridership", ascending=False)
            peak_hours = [
                {
                    "hour": int(hrow["hour"]),
                    "label": f"{int(hrow['hour']):02d}:00",
                    "mean_ridership": round(float(hrow["ridership"]), 1),
                }
                for _, hrow in by_hr.head(3).iterrows()
            ]
            peak_window_mask = (~grp["is_weekend"]) & (grp["hour"].between(7, 9) | grp["hour"].between(16, 19))
            peak_share_pct = round(float(grp.loc[peak_window_mask, "ridership"].sum() / total_ridership * 100.0), 1) if total_ridership > 0 else 0.0

            if total_ridership == 0.0:
                quality_warnings.append("All matched ridership observations equal 0 boardings.")
            if missing_hours > 0:
                quality_warnings.append(f"{missing_hours} missing route-hour gaps preserved as null.")

            eligible = (observed_hours >= min_observed_hours) and (matched_sched_trips > 0) and (total_ridership > 0)
            ineligible_reasons = []
            if observed_hours < min_observed_hours:
                ineligible_reasons.append(f"Only {observed_hours} observed hours (minimum {min_observed_hours} required)")
            if matched_sched_trips <= 0:
                ineligible_reasons.append("Zero matched scheduled GTFS trips in schedule")
            if total_ridership <= 0:
                ineligible_reasons.append("Zero cumulative observed boardings in active period")
        else:
            observed_hours = 0
            n_days = 0
            matched_sched_trips = 0.0
            matched_service_hours = 0.0
            total_ridership = None
            total_transfers = None
            mean_hourly = None
            std_hourly = None
            cv = None
            d_per_trip = None
            d_per_hour = None
            coverage_pct = 0.0
            missing_hours = None
            peak_hours = []
            peak_share_pct = None
            eligible = False
            ineligible_reasons = ["No matched historical ridership observations in active dataset"]
            quality_warnings.append("No matched historical ridership observations in active dataset.")

        route_metrics.append({
            "route_id": rid,
            "agency_id": r["agency_id"],
            "route_short_name": r["route_short_name"],
            "route_long_name": r["route_long_name"],
            "peer_group": peer_group,
            "dbscan_label": dbscan_label,
            "observation_period": obs_period_str,
            "observed_hours": observed_hours,
            "observed_days": n_days,
            "coverage_pct": coverage_pct,
            "missing_hours": missing_hours,
            "matched_scheduled_trips": round(matched_sched_trips, 1),
            "matched_service_hours": round(matched_service_hours, 2),
            "total_observed_ridership": round(total_ridership, 1) if total_ridership is not None else None,
            "total_observed_transfers": round(total_transfers, 1) if total_transfers is not None else None,
            "mean_hourly_ridership": round(mean_hourly, 2) if mean_hourly is not None else None,
            "demand_std": round(std_hourly, 2) if std_hourly is not None else None,
            "demand_variability_cv": round(cv, 3) if cv is not None else None,
            "demand_per_trip": round(d_per_trip, 2) if d_per_trip is not None else None,
            "demand_per_service_hour": round(d_per_hour, 2) if d_per_hour is not None else None,
            "corridor_overlap_pct": float(r.get("shared_stop_pct", 0.0) or 0.0),
            "peak_hours": peak_hours,
            "peak_window_share_pct": peak_share_pct,
            "scheduled_trips_weekday": int(sched_wk),
            "scheduled_service_hours_weekday": float(r.get("scheduled_service_hours_weekday", 0.0) or 0.0),
            "service_frequency_per_hour": float(r.get("service_frequency_per_hour", 0.0) or 0.0),
            "route_length_km": float(r.get("route_length_km", 0.0) or 0.0),
            "stop_count": int(r.get("stop_count", 0) or 0),
            "eligible": eligible,
            "ineligible_reasons": ineligible_reasons,
            "data_quality_warnings": quality_warnings,
            "forecast_supported": observed_hours >= 24,
            "composite_priority": None,
        })

    # Compute transparent percentile-based Composite Priority Score (0-100) for eligible routes
    eligible_rm = [rm for rm in route_metrics if rm["eligible"] and rm["demand_per_trip"] is not None]
    if eligible_rm:
        edf = pd.DataFrame(eligible_rm)
        p_dpt = edf["demand_per_trip"].rank(pct=True) * 100.0
        p_dph = edf["demand_per_service_hour"].rank(pct=True) * 100.0
        p_cv = edf["demand_variability_cv"].rank(pct=True) * 100.0
        p_ov = edf["corridor_overlap_pct"].rank(pct=True) * 100.0
        comp_scores = 0.35 * p_dpt + 0.35 * p_dph + 0.15 * p_cv + 0.15 * p_ov
        comp_map = dict(zip(edf["route_id"], np.round(comp_scores, 1)))
        for rm in route_metrics:
            if rm["route_id"] in comp_map:
                rm["composite_priority"] = float(comp_map[rm["route_id"]])

    # Build rankings per indicator
    rankings_by_indicator: Dict[str, Any] = {}
    for ind_key, ind_meta in INDICATORS.items():
        ranked = []
        unranked = []
        for rm in route_metrics:
            val = rm.get(ind_key)
            if ind_key == "corridor_overlap_pct":
                is_elig = rm["stop_count"] > 0
                reasons = [] if is_elig else ["No stops recorded in GTFS"]
            else:
                is_elig = rm["eligible"] and (val is not None)
                reasons = rm["ineligible_reasons"]

            if is_elig:
                ranked.append((val, rm))
            else:
                unranked.append({
                    "route_id": rm["route_id"],
                    "route_short_name": rm["route_short_name"],
                    "route_long_name": rm["route_long_name"],
                    "observed_hours": rm["observed_hours"],
                    "coverage_pct": rm["coverage_pct"],
                    "reasons": reasons,
                })

        ranked.sort(key=lambda x: x[0], reverse=True)
        peer_values = [x[0] for x in ranked]
        median_val = float(np.median(peer_values)) if peer_values else 0.0

        ranked_out = []
        for idx, (val, rm) in enumerate(ranked):
            rel = "above network median" if val > median_val else "at or below network median"
            peak_str = ", ".join(p["label"] for p in rm.get("peak_hours", [])[:2]) or "N/A"
            factors = [
                f"Demand/Trip: {rm['demand_per_trip'] if rm['demand_per_trip'] is not None else 'N/A'}",
                f"Demand/SvcHr: {rm['demand_per_service_hour'] if rm['demand_per_service_hour'] is not None else 'N/A'}",
                f"Shared Stops: {rm['corridor_overlap_pct']}%",
            ]
            if ind_key == "composite_priority":
                reason = (
                    f"Composite score {val:.1f}/100 ({rel} {median_val:.1f}) combining demand-per-trip ({rm['demand_per_trip']}), "
                    f"demand-per-service-hour ({rm['demand_per_service_hour']}), variability CV ({rm['demand_variability_cv']}), "
                    f"and overlap ({rm['corridor_overlap_pct']}%)."
                )
                investigation = f"Review peak-hour headways ({peak_str}) and verify field passenger loads alongside overlapping corridors."
            elif ind_key == "demand_per_trip":
                reason = (
                    f"Ranked #{idx + 1} with {val:.1f} observed boardings per matched scheduled trip "
                    f"({rel} of {median_val:.1f}) over {rm['observed_hours']} observed hours. "
                    f"High boardings per trip indicate review priority only, not confirmed onboard crowding."
                )
                investigation = f"Audit trip headways around peak hours ({peak_str}) and test peak trip additions in Optimization Studio."
            elif ind_key == "demand_per_service_hour":
                reason = (
                    f"Ranked #{idx + 1} with {val:.1f} observed boardings per scheduled service hour "
                    f"({rel} of {median_val:.1f}) across {rm['matched_service_hours']:.1f} service hours."
                )
                investigation = f"Inspect runtime allocation ({rm['scheduled_trips_weekday']} weekday trips) and peak-period dwell pressure."
            elif ind_key == "demand_variability_cv":
                reason = (
                    f"Ranked #{idx + 1} with hourly demand CV of {val:.2f} "
                    f"({rel} of {median_val:.2f}), highlighting pronounced peak-to-off-peak swings."
                )
                investigation = f"Compare peak vs off-peak timetable spacing (top hours: {peak_str})."
            else:
                reason = (
                    f"Ranked #{idx + 1} with {val:.1f}% of stops shared with neighboring routes "
                    f"({rel} of {median_val:.1f}%), warranting corridor coordination review."
                )
                investigation = "Open Route Comparison to inspect shared stops, exclusive corridor coverage, and schedule alignment."

            ranked_out.append({
                "rank": idx + 1,
                "route_id": rm["route_id"],
                "route_short_name": rm["route_short_name"],
                "route_long_name": rm["route_long_name"],
                "indicator_name": ind_meta["name"],
                "indicator_key": ind_key,
                "value": round(float(val), 3),
                "formula": ind_meta["formula"],
                "direction": ind_meta["direction"],
                "observation_period": rm["observation_period"],
                "peer_group": rm["peer_group"],
                "denominator": ind_meta["denominator"],
                "eligible_observations": rm["observed_hours"],
                "coverage_pct": rm["coverage_pct"],
                "peak_hours": rm.get("peak_hours", []),
                "contributing_factors": factors,
                "recommended_investigation": investigation,
                "missing_information": f"{rm['missing_hours']} missing hours in observation window" if rm["missing_hours"] is not None else "No ridership observations",
                "ranking_reason": reason,
            })

        rankings_by_indicator[ind_key] = {
            "indicator": ind_meta,
            "eligible_count": len(ranked_out),
            "unranked_count": len(unranked),
            "ranked": ranked_out,
            "unranked": unranked,
        }

    return {
        "observation_period": obs_period_str,
        "route_profiles": route_metrics,
        "rankings_by_indicator": rankings_by_indicator,
        "methodology_note": (
            "Decision-support prioritization only: indicators are computed from matched-period sums rather than averages of daily ratios. "
            "No crowding, performance, or efficiency classification labels are fabricated without capacity/occupancy data."
        ),
    }
