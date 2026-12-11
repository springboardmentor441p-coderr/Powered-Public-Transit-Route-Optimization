"""Route/trip association and ordered stop progression for tracked vehicles (Milestone 4.5)."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional

from routeranker.ingestion.schemas import VehiclePosition
from routeranker.road_graph import geodesic_distance_m
from routeranker.traffic.matcher import _angular_diff_deg, _bearing_deg


class RouteAssociationStatus(str, Enum):
    """Explicit classification of vehicle-to-GTFS route/trip association."""

    MATCHED_BY_TRIP = "MATCHED_BY_TRIP"
    MATCHED_BY_ROUTE = "MATCHED_BY_ROUTE"
    AMBIGUOUS = "AMBIGUOUS"
    ROUTE_DEVIATION = "ROUTE_DEVIATION"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class RouteAssociationResult:
    """Outcome of associating a vehicle with a GTFS route and pattern."""

    status: RouteAssociationStatus
    route_id: Optional[str]
    trip_id: Optional[str]
    pattern_id: Optional[str]
    direction_id: Optional[int]
    confidence: str
    distance_to_route_m: Optional[float]
    reason: Optional[str] = None


@dataclass(frozen=True)
class NextStopResult:
    """Ordered stop progression and upcoming stops along a matched pattern."""

    available: bool
    route_id: Optional[str]
    trip_id: Optional[str]
    pattern_id: Optional[str]
    current_stop_index: Optional[int]
    next_stop_id: Optional[str]
    next_stop_name: Optional[str]
    upcoming_stop_ids: List[str] = field(default_factory=list)
    association_confidence: str = "UNAVAILABLE"
    unavailable_reason: Optional[str] = None


class RouteStopAssociator:
    """Associates vehicles with GTFS patterns using provider IDs + progression (never proximity alone)."""

    def __init__(
        self,
        pattern_meta: Optional[Mapping[str, Dict[str, Any]]] = None,
        stops_by_id: Optional[Mapping[str, Dict[str, Any]]] = None,
        max_route_deviation_m: float = 500.0,
        freshness_ttl_sec: int = 120,
    ) -> None:
        self.pattern_meta = pattern_meta or {}
        self.stops_by_id = stops_by_id or {}
        self.max_route_deviation_m = max_route_deviation_m
        self.freshness_ttl_sec = freshness_ttl_sec

        self._patterns_by_route: Dict[str, List[Dict[str, Any]]] = {}
        for p in self.pattern_meta.values():
            rid = str(p.get("route_id") or "")
            if rid:
                self._patterns_by_route.setdefault(rid, []).append(p)

    def _min_distance_to_pattern_stops(
        self, lat: float, lon: float, ordered_stop_ids: List[str]
    ) -> Optional[float]:
        dists: List[float] = []
        for sid in ordered_stop_ids:
            st = self.stops_by_id.get(sid)
            if st is not None:
                dists.append(geodesic_distance_m(lat, lon, float(st["lat"]), float(st["lon"])))
        return min(dists) if dists else None

    def _score_pattern_alignment(
        self,
        pos: VehiclePosition,
        ordered_stop_ids: List[str],
        min_index: int = 0,
    ) -> tuple[Optional[int], Optional[float]]:
        """Identify best stop index using proximity + directional progression along stop sequence."""
        best_idx: Optional[int] = None
        best_score: Optional[float] = None
        best_dist: Optional[float] = None

        for idx in range(max(0, min_index), len(ordered_stop_ids)):
            sid = ordered_stop_ids[idx]
            st = self.stops_by_id.get(sid)
            if st is None:
                continue
            d_m = geodesic_distance_m(pos.latitude, pos.longitude, float(st["lat"]), float(st["lon"]))
            score = d_m
            if pos.bearing_deg is not None and idx + 1 < len(ordered_stop_ids):
                nxt = self.stops_by_id.get(ordered_stop_ids[idx + 1])
                if nxt is not None:
                    seg_b = _bearing_deg(
                        float(st["lat"]), float(st["lon"]), float(nxt["lat"]), float(nxt["lon"])
                    )
                    b_diff = _angular_diff_deg(pos.bearing_deg % 360.0, seg_b)
                    score += b_diff * 3.0  # penalize opposite direction on loops/corridors
            if best_score is None or score < best_score:
                best_score = score
                best_idx = idx
                best_dist = d_m

        return best_idx, best_dist

    def associate_and_progress(
        self,
        position: VehiclePosition,
        prior_stop_index: Optional[int] = None,
        now_utc: Optional[datetime] = None,
    ) -> tuple[RouteAssociationResult, NextStopResult]:
        now = now_utc or datetime.now(timezone.utc)
        if (now - position.observed_at_utc).total_seconds() > self.freshness_ttl_sec:
            assoc = RouteAssociationResult(
                status=RouteAssociationStatus.STALE,
                route_id=position.route_id,
                trip_id=position.trip_id,
                pattern_id=None,
                direction_id=position.direction_id,
                confidence="STALE",
                distance_to_route_m=None,
                reason="Vehicle position is stale.",
            )
            return assoc, NextStopResult(
                available=False,
                route_id=position.route_id,
                trip_id=position.trip_id,
                pattern_id=None,
                current_stop_index=None,
                next_stop_id=None,
                next_stop_name=None,
                association_confidence="STALE",
                unavailable_reason="Vehicle position is stale.",
            )

        # Never infer route from geographic proximity alone
        if not position.route_id and not position.trip_id:
            assoc = RouteAssociationResult(
                status=RouteAssociationStatus.UNKNOWN,
                route_id=None,
                trip_id=None,
                pattern_id=None,
                direction_id=position.direction_id,
                confidence="UNKNOWN",
                distance_to_route_m=None,
                reason="Provider did not supply route_id or trip_id; proximity-only inference is prohibited.",
            )
            return assoc, NextStopResult(
                available=False,
                route_id=None,
                trip_id=None,
                pattern_id=None,
                current_stop_index=None,
                next_stop_id=None,
                next_stop_name=None,
                association_confidence="UNKNOWN",
                unavailable_reason=assoc.reason,
            )

        candidates = self._patterns_by_route.get(str(position.route_id or ""), [])
        if position.direction_id is not None and candidates:
            dir_cands = [p for p in candidates if p.get("direction_id") == position.direction_id]
            if dir_cands:
                candidates = dir_cands

        if not candidates:
            status = (
                RouteAssociationStatus.MATCHED_BY_TRIP
                if position.trip_id
                else RouteAssociationStatus.UNKNOWN
            )
            assoc = RouteAssociationResult(
                status=status,
                route_id=position.route_id,
                trip_id=position.trip_id,
                pattern_id=None,
                direction_id=position.direction_id,
                confidence="LOW" if position.trip_id else "UNKNOWN",
                distance_to_route_m=None,
                reason="No matching GTFS pattern stop sequence found for route_id.",
            )
            return assoc, NextStopResult(
                available=False,
                route_id=position.route_id,
                trip_id=position.trip_id,
                pattern_id=None,
                current_stop_index=None,
                next_stop_id=None,
                next_stop_name=None,
                association_confidence=assoc.confidence,
                unavailable_reason=assoc.reason,
            )

        # Score candidate patterns by stop distance + bearing
        scored_patterns: List[tuple[float, Dict[str, Any], Optional[int]]] = []
        for pat in candidates:
            stops = pat.get("ordered_stop_ids") or []
            idx, d_m = self._score_pattern_alignment(
                position, stops, min_index=prior_stop_index or 0
            )
            if d_m is not None:
                scored_patterns.append((d_m, pat, idx))

        if not scored_patterns:
            assoc = RouteAssociationResult(
                status=RouteAssociationStatus.UNKNOWN,
                route_id=position.route_id,
                trip_id=position.trip_id,
                pattern_id=None,
                direction_id=position.direction_id,
                confidence="UNKNOWN",
                distance_to_route_m=None,
                reason="Stop coordinates unavailable for candidate patterns.",
            )
            return assoc, NextStopResult(
                available=False,
                route_id=position.route_id,
                trip_id=position.trip_id,
                pattern_id=None,
                current_stop_index=None,
                next_stop_id=None,
                next_stop_name=None,
                association_confidence="UNKNOWN",
                unavailable_reason=assoc.reason,
            )

        scored_patterns.sort(key=lambda x: x[0])
        best_dist, best_pat, best_idx = scored_patterns[0]
        if best_dist > self.max_route_deviation_m:
            assoc = RouteAssociationResult(
                status=RouteAssociationStatus.ROUTE_DEVIATION,
                route_id=position.route_id,
                trip_id=position.trip_id,
                pattern_id=best_pat.get("pattern_id"),
                direction_id=best_pat.get("direction_id"),
                confidence="LOW",
                distance_to_route_m=round(best_dist, 2),
                reason=f"Vehicle is {round(best_dist, 1)}m from route stops (> {self.max_route_deviation_m}m).",
            )
            return assoc, NextStopResult(
                available=False,
                route_id=position.route_id,
                trip_id=position.trip_id,
                pattern_id=best_pat.get("pattern_id"),
                current_stop_index=None,
                next_stop_id=None,
                next_stop_name=None,
                association_confidence="LOW",
                unavailable_reason=assoc.reason,
            )

        # Ambiguity check if multiple patterns are similarly close and bearing/direction doesn't disambiguate
        if (
            position.direction_id is None
            and len(scored_patterns) > 1
            and abs(scored_patterns[1][0] - best_dist) <= 25.0
            and position.bearing_deg is None
        ):
            assoc = RouteAssociationResult(
                status=RouteAssociationStatus.AMBIGUOUS,
                route_id=position.route_id,
                trip_id=position.trip_id,
                pattern_id=None,
                direction_id=None,
                confidence="AMBIGUOUS",
                distance_to_route_m=round(best_dist, 2),
                reason="Multiple direction/pattern candidates are equally plausible without bearing/direction.",
            )
            return assoc, NextStopResult(
                available=False,
                route_id=position.route_id,
                trip_id=position.trip_id,
                pattern_id=None,
                current_stop_index=None,
                next_stop_id=None,
                next_stop_name=None,
                association_confidence="AMBIGUOUS",
                unavailable_reason=assoc.reason,
            )

        ordered_stops: List[str] = best_pat.get("ordered_stop_ids") or []
        curr_idx = best_idx if best_idx is not None else 0
        next_idx = curr_idx + 1 if curr_idx + 1 < len(ordered_stops) else None
        upcoming = ordered_stops[next_idx:] if next_idx is not None else []
        next_sid = upcoming[0] if upcoming else None
        next_sname = (self.stops_by_id.get(next_sid) or {}).get("stop_name") if next_sid else None

        assoc_status = (
            RouteAssociationStatus.MATCHED_BY_TRIP
            if position.trip_id
            else RouteAssociationStatus.MATCHED_BY_ROUTE
        )
        conf = "HIGH" if position.trip_id else "MEDIUM"
        assoc = RouteAssociationResult(
            status=assoc_status,
            route_id=str(best_pat.get("route_id")),
            trip_id=position.trip_id,
            pattern_id=best_pat.get("pattern_id"),
            direction_id=best_pat.get("direction_id"),
            confidence=conf,
            distance_to_route_m=round(best_dist, 2),
        )
        nxt = NextStopResult(
            available=next_sid is not None,
            route_id=assoc.route_id,
            trip_id=assoc.trip_id,
            pattern_id=assoc.pattern_id,
            current_stop_index=curr_idx,
            next_stop_id=next_sid,
            next_stop_name=next_sname,
            upcoming_stop_ids=upcoming,
            association_confidence=conf,
            unavailable_reason="Vehicle is at terminal stop." if next_sid is None else None,
        )
        return assoc, nxt

