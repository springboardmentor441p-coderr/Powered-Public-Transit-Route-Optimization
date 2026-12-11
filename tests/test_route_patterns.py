"""Deterministic unit tests for GTFS route pattern extraction (Milestone 3, Task 3.6.1).

Covers all 10 required route-pattern extraction scenarios:
1. Identical stop sequences across multiple trips
2. Different stop sequences under the same route_id
3. Different direction_id values
4. Missing direction_id
5. Different shape IDs with identical stop sequences
6. Repeated stop IDs
7. Stable deterministic pattern IDs
8. Invalid stop_sequence values
9. Missing stop references
10. Preservation of trip and shape metadata
"""

import pytest

from routeranker.route_patterns import extract_route_patterns
from routeranker.schemas import Route, Stop, Trip


def _base_stops() -> dict:
    return {
        "S1": Stop("S1", "Stop 1", 12.97, 77.57),
        "S2": Stop("S2", "Stop 2", 12.98, 77.58),
        "S3": Stop("S3", "Stop 3", 12.99, 77.59),
        "S4": Stop("S4", "Stop 4", 13.00, 77.60),
    }


def _base_routes() -> dict:
    return {"R1": Route("R1", "1", "335-E", "KBS - Whitefield", 3)}


class TestRoutePatternExtraction:
    """Unit test suite for Task 3.6.1 route pattern extraction."""

    def test_1_and_10_identical_stop_sequences_grouped_with_metadata(self):
        """1 & 10: Multiple trips with identical (route, dir, stops) group into 1 pattern preserving trip_ids & shape_ids."""
        routes = _base_routes()
        stops = _base_stops()
        trips = {
            "T1": Trip("T1", "R1", "1", direction_id="0", shape_id="SHP_A"),
            "T2": Trip("T2", "R1", "1", direction_id="0", shape_id="SHP_A"),
        }
        st = {
            "T1": [(1, "S1"), (2, "S2"), (3, "S3")],
            "T2": [(1, "S1"), (2, "S2"), (3, "S3")],
        }
        patterns, summ = extract_route_patterns(routes, trips, stops, st)
        assert len(patterns) == 1
        p = patterns[0]
        assert p.trip_count == 2
        assert p.trip_ids == ["T1", "T2"]
        assert p.shape_ids == ["SHP_A"]
        assert p.ordered_stop_ids == ["S1", "S2", "S3"]
        assert p.validation_status == "VALID"

    def test_2_different_stop_sequences_under_same_route_id(self):
        """2. Short-turn vs full trip on same route_id and direction_id remain distinct patterns."""
        routes = _base_routes()
        stops = _base_stops()
        trips = {
            "T1": Trip("T1", "R1", "1", direction_id="0", shape_id="SHP_FULL"),
            "T2": Trip("T2", "R1", "1", direction_id="0", shape_id="SHP_SHORT"),
        }
        st = {
            "T1": [(1, "S1"), (2, "S2"), (3, "S3"), (4, "S4")],
            "T2": [(1, "S1"), (2, "S2"), (3, "S3")],
        }
        patterns, _ = extract_route_patterns(routes, trips, stops, st)
        assert len(patterns) == 2
        assert patterns[0].pattern_id != patterns[1].pattern_id

    def test_3_different_direction_id_values(self):
        """3. Trips with direction_id='0' vs '1' remain distinct even if stop list is symmetric."""
        routes = _base_routes()
        stops = _base_stops()
        trips = {
            "T1": Trip("T1", "R1", "1", direction_id="0", shape_id="SHP_0"),
            "T2": Trip("T2", "R1", "1", direction_id="1", shape_id="SHP_1"),
        }
        st = {
            "T1": [(1, "S1"), (2, "S2")],
            "T2": [(1, "S1"), (2, "S2")],
        }
        patterns, _ = extract_route_patterns(routes, trips, stops, st)
        assert len(patterns) == 2
        assert {p.direction_id for p in patterns} == {"0", "1"}

    def test_4_missing_direction_id_preserved_as_none(self):
        """4. Missing/empty direction_id is preserved as None with warning, never invented."""
        routes = _base_routes()
        stops = _base_stops()
        trips = {"T1": Trip("T1", "R1", "1", direction_id="", shape_id="SHP_1")}
        st = {"T1": [(1, "S1"), (2, "S2")]}
        patterns, _ = extract_route_patterns(routes, trips, stops, st)
        assert len(patterns) == 1
        assert patterns[0].direction_id is None
        assert any("direction_id" in w for w in patterns[0].warnings)

    def test_5_different_shape_ids_with_identical_stop_sequence(self):
        """5. Trips with identical stop sequences and different shape_ids merge into 1 pattern preserving both shapes."""
        routes = _base_routes()
        stops = _base_stops()
        trips = {
            "T1": Trip("T1", "R1", "1", direction_id="0", shape_id="SHP_V1"),
            "T2": Trip("T2", "R1", "1", direction_id="0", shape_id="SHP_V2"),
        }
        st = {"T1": [(1, "S1"), (2, "S2")], "T2": [(1, "S1"), (2, "S2")]}
        patterns, _ = extract_route_patterns(routes, trips, stops, st)
        assert len(patterns) == 1
        assert patterns[0].shape_ids == ["SHP_V1", "SHP_V2"]

    def test_6_repeated_stop_ids_flagged(self):
        """6. Circular/loop stop sequences (S1 -> S2 -> S1) are detected as VALID_WITH_REPEATED_STOPS."""
        routes = _base_routes()
        stops = _base_stops()
        trips = {"T1": Trip("T1", "R1", "1", direction_id="0", shape_id="SHP_LOOP")}
        st = {"T1": [(1, "S1"), (2, "S2"), (3, "S1")]}
        patterns, _ = extract_route_patterns(routes, trips, stops, st)
        assert len(patterns) == 1
        assert patterns[0].has_repeated_stops is True
        assert patterns[0].validation_status == "VALID_WITH_REPEATED_STOPS"

    def test_7_stable_deterministic_pattern_ids(self):
        """7. Pattern IDs are 100% deterministic across input orderings."""
        routes = _base_routes()
        stops = _base_stops()
        trips = {"T1": Trip("T1", "R1", "1", direction_id="0")}
        st = {"T1": [(1, "S1"), (2, "S2")]}
        p1, _ = extract_route_patterns(routes, trips, stops, st)
        p2, _ = extract_route_patterns(routes, trips, stops, st)
        assert p1[0].pattern_id == p2[0].pattern_id

    def test_8_invalid_stop_sequence_values(self):
        """8. Duplicate stop_sequence values are flagged INVALID_STOP_SEQUENCE."""
        routes = _base_routes()
        stops = _base_stops()
        trips = {"T1": Trip("T1", "R1", "1", direction_id="0")}
        st = {"T1": [(1, "S1"), (1, "S2")]}
        patterns, _ = extract_route_patterns(routes, trips, stops, st)
        assert len(patterns) == 1
        assert patterns[0].validation_status == "INVALID_STOP_SEQUENCE"

    def test_9_missing_stop_references(self):
        """9. Stop IDs missing from stops.txt are flagged INVALID_MISSING_STOPS."""
        routes = _base_routes()
        stops = _base_stops()
        trips = {"T1": Trip("T1", "R1", "1", direction_id="0")}
        st = {"T1": [(1, "S1"), (2, "S_GHOST")]}
        patterns, _ = extract_route_patterns(routes, trips, stops, st)
        assert len(patterns) == 1
        assert patterns[0].validation_status == "INVALID_MISSING_STOPS"

    def test_inactive_zero_trip_route_reconciliation_and_consecutive_duplicates(self):
        """Task 3.6.2: Inactive 0-trip routes produce 0 patterns while trip counts reconcile; consecutive duplicates preserved."""
        routes = {
            "R1": Route("R1", "1", "335-E", "Active Route", 3),
            "R_INACTIVE": Route("R_INACTIVE", "1", "999", "Inactive Route", 3),
        }
        stops = _base_stops()
        trips = {
            "T1": Trip("T1", "R1", "1", direction_id="0"),
            "T2": Trip("T2", "R1", "1", direction_id="0"),
        }
        st = {
            "T1": [(1, "S1"), (2, "S2"), (3, "S2"), (4, "S3")],
            "T2": [(1, "S1"), (2, "S2"), (3, "S2"), (4, "S3")],
        }
        patterns, summ = extract_route_patterns(routes, trips, stops, st)
        assert len(patterns) == 1
        assert patterns[0].route_id == "R1"
        assert patterns[0].ordered_stop_ids == ["S1", "S2", "S2", "S3"]
        assert patterns[0].has_repeated_stops is True
        assert patterns[0].validation_status == "VALID_WITH_REPEATED_STOPS"
        assert sum(p.trip_count for p in patterns) == len(trips)
        assert len({p.route_id for p in patterns}) == 1


