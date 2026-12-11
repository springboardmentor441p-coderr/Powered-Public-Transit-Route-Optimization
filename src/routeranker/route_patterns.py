"""GTFS unique ordered stop-pattern extraction module (Milestone 3, Task 3.6.1).

Extracts deterministic, deduplicated route stop patterns from validated GTFS data,
preserving route_id, direction_id, ordered stop sequences, trip IDs, and shape IDs
without merging genuinely different stop sequences or inventing missing directions.
"""

from collections import Counter, defaultdict
import csv
from dataclasses import asdict, dataclass, field
import hashlib
import json
import logging
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union

from routeranker.config import PipelineConfig
from routeranker.gtfs_loader import GTFSLoader
from routeranker.schemas import Route, Stop, Trip
from routeranker.urban_filter import UrbanFilter

logger = logging.getLogger(__name__)


@dataclass
class RoutePattern:
    """Represents a unique ordered stop sequence for a GTFS route and direction."""

    pattern_id: str
    route_id: str
    route_short_name: str
    route_long_name: str
    direction_id: Optional[str]
    ordered_stop_ids: List[str]
    ordered_stop_sequences: List[int]
    trip_ids: List[str]
    shape_ids: List[str]
    trip_count: int
    stop_count: int
    has_repeated_stops: bool
    validation_status: str
    warnings: List[str] = field(default_factory=list)


def _build_pattern_id(
    route_id: str, direction_id: Optional[str], stop_ids: Tuple[str, ...]
) -> str:
    """Generate a stable, deterministic pattern identifier.

    Pattern identity is (route_id, normalized_direction_id, ordered_stop_ids).
    shape_id is intentionally excluded from pattern identity and retained as metadata,
    so trips serving the exact same stop sequence under different shape variants are
    not artificially fragmented.
    """
    dir_token = direction_id if direction_id not in (None, "") else "NONE"
    payload = f"{route_id}|{dir_token}|{'->'.join(stop_ids)}"
    digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:10]
    return f"PAT_{route_id}_{dir_token}_{digest}"


def extract_route_patterns(
    routes: Dict[str, Route],
    trips: Dict[str, Trip],
    stops: Dict[str, Stop],
    trip_stop_times: Dict[str, List[Tuple[int, str]]],
    retained_trip_ids: Optional[Set[str]] = None,
) -> Tuple[List[RoutePattern], Dict[str, Any]]:
    """Extract unique ordered stop patterns from in-memory GTFS structures.

    Args:
        routes: Mapping route_id -> Route
        trips: Mapping trip_id -> Trip
        stops: Mapping stop_id -> Stop
        trip_stop_times: Mapping trip_id -> list of (stop_sequence, stop_id)
        retained_trip_ids: Optional subset of trip_ids (e.g. STRICT_URBAN trips)

    Returns:
        (patterns, summary_dict)
    """
    # Group trips by (route_id, direction_id, tuple(ordered_stop_ids))
    # Also track any trips with invalid stop_sequences before grouping
    grouped: Dict[Tuple[str, Optional[str], Tuple[str, ...]], Dict[str, Any]] = {}
    invalid_trip_patterns: List[RoutePattern] = []

    target_trips = (
        sorted(retained_trip_ids) if retained_trip_ids is not None else sorted(trips.keys())
    )

    trips_processed = 0
    trips_missing_st = 0

    for tid in target_trips:
        trip = trips.get(tid)
        if trip is None or trip.route_id not in routes:
            continue
        trips_processed += 1

        raw_seq = trip_stop_times.get(tid, [])
        if not raw_seq:
            trips_missing_st += 1
            continue

        # Validate stop_sequence values (must be unique integers and >= 0)
        seq_nums = [s[0] for s in raw_seq]
        has_dup_seq = len(seq_nums) != len(set(seq_nums))
        sorted_seq = sorted(raw_seq, key=lambda x: x[0])

        stop_ids_tuple = tuple(s[1] for s in sorted_seq)
        seq_tuple = [s[0] for s in sorted_seq]
        dir_norm = trip.direction_id.strip() if trip.direction_id not in (None, "") else None
        if dir_norm == "":
            dir_norm = None

        route = routes[trip.route_id]
        warnings: List[str] = []
        missing_stops = [sid for sid in stop_ids_tuple if sid not in stops]
        has_repeated = len(stop_ids_tuple) != len(set(stop_ids_tuple))

        if len(stop_ids_tuple) < 2:
            status = "INVALID_INSUFFICIENT_STOPS"
            warnings.append(f"Trip {tid} has fewer than 2 stops ({len(stop_ids_tuple)})")
        elif missing_stops:
            status = "INVALID_MISSING_STOPS"
            warnings.append(f"Missing stop references in stops.txt: {sorted(set(missing_stops))}")
        elif has_dup_seq:
            status = "INVALID_STOP_SEQUENCE"
            warnings.append(f"Duplicate stop_sequence values in trip {tid}")
        elif has_repeated:
            status = "VALID_WITH_REPEATED_STOPS"
            warnings.append("Pattern contains repeated stop_id(s) (e.g., loop/circular route)")
        else:
            status = "VALID"

        if status.startswith("INVALID"):
            pat_id = _build_pattern_id(trip.route_id, dir_norm, stop_ids_tuple) + f"_{tid}"
            invalid_trip_patterns.append(
                RoutePattern(
                    pattern_id=pat_id,
                    route_id=trip.route_id,
                    route_short_name=route.route_short_name,
                    route_long_name=route.route_long_name,
                    direction_id=dir_norm,
                    ordered_stop_ids=list(stop_ids_tuple),
                    ordered_stop_sequences=seq_tuple,
                    trip_ids=[tid],
                    shape_ids=[trip.shape_id] if trip.shape_id else [],
                    trip_count=1,
                    stop_count=len(stop_ids_tuple),
                    has_repeated_stops=has_repeated,
                    validation_status=status,
                    warnings=warnings,
                )
            )
            continue

        key = (trip.route_id, dir_norm, stop_ids_tuple)
        if key not in grouped:
            grouped[key] = {
                "route": route,
                "direction_id": dir_norm,
                "stop_ids": list(stop_ids_tuple),
                "stop_sequences": seq_tuple,
                "trip_ids": [],
                "shape_ids": set(),
                "has_repeated": has_repeated,
                "status": status,
                "warnings": list(warnings),
            }
        entry = grouped[key]
        entry["trip_ids"].append(tid)
        if trip.shape_id:
            entry["shape_ids"].add(trip.shape_id)

    patterns: List[RoutePattern] = []
    for (rid, dir_norm, stop_ids_tuple), entry in sorted(grouped.items(), key=lambda kv: (kv[0][0], kv[0][1] or "", kv[0][2])):
        pat_id = _build_pattern_id(rid, dir_norm, stop_ids_tuple)
        shape_list = sorted(entry["shape_ids"])
        warns = list(entry["warnings"])
        if len(shape_list) > 1:
            warns.append(f"Multiple shape_ids ({len(shape_list)}) share identical stop sequence")
        if dir_norm is None:
            warns.append("Missing or null direction_id in trips.txt")

        patterns.append(
            RoutePattern(
                pattern_id=pat_id,
                route_id=rid,
                route_short_name=entry["route"].route_short_name,
                route_long_name=entry["route"].route_long_name,
                direction_id=dir_norm,
                ordered_stop_ids=entry["stop_ids"],
                ordered_stop_sequences=entry["stop_sequences"],
                trip_ids=sorted(entry["trip_ids"]),
                shape_ids=shape_list,
                trip_count=len(entry["trip_ids"]),
                stop_count=len(entry["stop_ids"]),
                has_repeated_stops=entry["has_repeated"],
                validation_status=entry["status"],
                warnings=warns,
            )
        )

    patterns.extend(invalid_trip_patterns)
    patterns.sort(key=lambda p: (p.route_id, p.direction_id or "", -p.trip_count, p.pattern_id))

    status_counts = dict(Counter(p.validation_status for p in patterns))
    dir_counts = dict(Counter(p.direction_id if p.direction_id is not None else "<MISSING>" for p in patterns))
    multi_shape_patterns = sum(1 for p in patterns if len(p.shape_ids) > 1)
    no_shape_patterns = sum(1 for p in patterns if len(p.shape_ids) == 0)

    stop_counts = [p.stop_count for p in patterns]
    trip_counts = [p.trip_count for p in patterns]

    summary = {
        "pattern_identity_definition": "(route_id, direction_id, tuple(ordered_stop_ids))",
        "shape_id_role": "Retained as supporting metadata (excluded from primary pattern key to avoid fragmenting identical stop sequences)",
        "total_trips_evaluated": trips_processed,
        "trips_missing_stop_times": trips_missing_st,
        "total_unique_patterns": len(patterns),
        "unique_routes_represented": len({p.route_id for p in patterns}),
        "validation_status_counts": status_counts,
        "direction_id_counts": dir_counts,
        "patterns_with_repeated_stops": sum(1 for p in patterns if p.has_repeated_stops),
        "patterns_with_multiple_shapes": multi_shape_patterns,
        "patterns_without_shape": no_shape_patterns,
        "stop_count_stats": {
            "min": min(stop_counts) if stop_counts else 0,
            "max": max(stop_counts) if stop_counts else 0,
            "avg": round(sum(stop_counts) / len(stop_counts), 2) if stop_counts else 0.0,
        },
        "trip_count_per_pattern_stats": {
            "min": min(trip_counts) if trip_counts else 0,
            "max": max(trip_counts) if trip_counts else 0,
            "avg": round(sum(trip_counts) / len(trip_counts), 2) if trip_counts else 0.0,
        },
    }
    return patterns, summary


def extract_urban_route_patterns(
    config: Optional[PipelineConfig] = None,
    output_summary_path: Optional[Union[str, Path]] = "outputs/route_pattern_summary.json",
) -> Tuple[List[RoutePattern], Dict[str, Any]]:
    """Load BMTC GTFS, apply STRICT_URBAN filter, extract patterns, and export summary."""
    config = config or PipelineConfig()
    loader = GTFSLoader(config.gtfs_dir)
    agencies = loader.load_agency()
    calendar = loader.load_calendar()
    routes = loader.load_routes(set(agencies.keys()))
    stops = loader.load_stops()
    trips = loader.load_trips(set(routes.keys()), set(calendar.keys()))

    trip_stop_ids: Dict[str, Set[str]] = defaultdict(set)
    trip_stop_times: Dict[str, List[Tuple[int, str]]] = defaultdict(list)

    st_file = config.gtfs_dir / "stop_times.txt"
    with open(st_file, "r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            tid = row["trip_id"]
            sid = row["stop_id"]
            try:
                seq = int(row["stop_sequence"])
            except (ValueError, TypeError):
                seq = -1
            trip_stop_ids[tid].add(sid)
            trip_stop_times[tid].append((seq, sid))

    urban_filter = UrbanFilter(config)
    stop_metrics = urban_filter.evaluate_stops(stops)
    route_decisions = urban_filter.classify_routes(routes, trips, trip_stop_ids, stop_metrics)
    _, retained_trips, _, _ = urban_filter.apply_filter(routes, trips, stops, route_decisions)

    patterns, summary = extract_route_patterns(
        routes=routes,
        trips=trips,
        stops=stops,
        trip_stop_times=trip_stop_times,
        retained_trip_ids=retained_trips,
    )

    if output_summary_path is not None:
        out_p = Path(output_summary_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        with open(out_p, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
        logger.info(f"Saved route pattern summary to {out_p}")

    return patterns, summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    pats, summ = extract_urban_route_patterns()
    print(json.dumps(summ, indent=2))

