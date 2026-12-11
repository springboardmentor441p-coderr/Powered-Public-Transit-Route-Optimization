"""Unit tests for RouteRanker physical road graph construction and access policy (Milestone 3, Task 3.2).

Validates:
1. Bidirectional road segments
2. One-way road segments
3. Reverse one-way roads (oneway=-1)
4. Parallel edges preservation in MultiDiGraph
5. Geodesic distance calculation in meters
6. Exclusion of pedestrian-only and non-drivable infrastructure
7. Explicit bus access restrictions (bus=no, psv=no)
8. Explicit bus access permissions (bus=yes, psv=yes, service=bus)
9. Private-access and restricted-access handling
10. Missing or conflicting access tags
11. Bridge, tunnel, and operational attributes preservation
12. Disconnected road components analysis
"""

import math
from typing import Dict, List, Optional
import networkx as nx
import pytest

from routeranker.road_access import AccessRule, RoadAccessDecision, RoadAccessPolicy
from routeranker.road_graph import (
    RoadGraphBuilder,
    RoadGraphSummary,
    RoadNetworkHandler,
    TurnRestriction,
    geodesic_distance_m,
    parse_directionality,
)


# =============================================================================
# Synthetic Mock OSM Objects for Deterministic Unit Testing
# =============================================================================

class MockOSMNode:
    """Mock node object mimicking pyosmium.osm.NodeRef."""

    def __init__(self, ref: int, lat: float, lon: float):
        self.ref = ref
        self.lat = lat
        self.lon = lon


class MockOSMWay:
    """Mock way object mimicking pyosmium.osm.Way."""

    def __init__(self, way_id: int, tags: Dict[str, str], nodes: List[MockOSMNode]):
        self.id = way_id
        self.tags = tags
        self.nodes = nodes


class MockOSMMember:
    """Mock member object mimicking pyosmium.osm.RelationMember."""

    def __init__(self, ref: int, member_type: str, role: str):
        self.ref = ref
        self.type = member_type
        self.role = role


class MockOSMRelation:
    """Mock relation object mimicking pyosmium.osm.Relation."""

    def __init__(self, rel_id: int, tags: Dict[str, str], members: List[MockOSMMember]):
        self.id = rel_id
        self.tags = tags
        self.members = members


# =============================================================================
# Test Suite
# =============================================================================

class TestRoadAccessPolicy:
    """Tests for road drivability and bus-access policy decisions."""

    @pytest.fixture
    def policy(self) -> RoadAccessPolicy:
        return RoadAccessPolicy()

    def test_6_exclusion_of_pedestrian_only_ways(self, policy: RoadAccessPolicy):
        """Scenario 6: Pedestrian, cycleway, and non-drivable paths must be excluded."""
        non_drivable = ["footway", "cycleway", "steps", "pedestrian", "track", "path", "bridleway", "corridor"]
        for hw in non_drivable:
            decision = policy.evaluate({"highway": hw})
            assert not decision.is_drivable, f"Failed for highway={hw}"
            assert not decision.bus_accessible, f"Failed for highway={hw}"
            assert decision.rule == AccessRule.NON_DRIVABLE_INFRASTRUCTURE

    def test_7_explicit_bus_access_restrictions(self, policy: RoadAccessPolicy):
        """Scenario 7: Explicit bus prohibitions must be respected (bus=no, psv=no)."""
        decision_bus_no = policy.evaluate({"highway": "primary", "bus": "no"})
        assert decision_bus_no.is_drivable is True
        assert decision_bus_no.bus_accessible is False
        assert decision_bus_no.rule == AccessRule.EXPLICIT_BUS_PROHIBITION

        decision_psv_no = policy.evaluate({"highway": "secondary", "psv": "no"})
        assert decision_psv_no.is_drivable is True
        assert decision_psv_no.bus_accessible is False
        assert decision_psv_no.rule == AccessRule.EXPLICIT_BUS_PROHIBITION

    def test_8_explicit_bus_access_permissions(self, policy: RoadAccessPolicy):
        """Scenario 8: Explicit bus permissions (bus=yes, psv=yes, service=bus)."""
        # Service road normally not bus-accessible, but bus=yes overrides
        decision_bus_yes = policy.evaluate({"highway": "service", "bus": "yes"})
        assert decision_bus_yes.is_drivable is True
        assert decision_bus_yes.bus_accessible is True
        assert decision_bus_yes.rule == AccessRule.EXPLICIT_BUS_PERMISSION

        # Dedicated bus terminal apron
        decision_service_bus = policy.evaluate({"highway": "service", "service": "bus"})
        assert decision_service_bus.is_drivable is True
        assert decision_service_bus.bus_accessible is True
        assert decision_service_bus.rule == AccessRule.SERVICE_ROAD_BUS_PERMITTED

        # Dedicated busway
        decision_busway = policy.evaluate({"highway": "busway"})
        assert decision_busway.is_drivable is True
        assert decision_busway.bus_accessible is True

    def test_9_private_access_handling(self, policy: RoadAccessPolicy):
        """Scenario 9: Private, military, and emergency access handling."""
        # Gated residential layout
        decision_private = policy.evaluate({"highway": "residential", "access": "private"})
        assert decision_private.is_drivable is True  # Physically drivable by residents
        assert decision_private.bus_accessible is False  # Prohibited for public transit
        assert decision_private.rule == AccessRule.RESTRICTED_ACCESS_GENERAL

        # Military cantonment
        decision_military = policy.evaluate({"highway": "unclassified", "access": "military"})
        assert decision_military.bus_accessible is False
        assert decision_military.rule == AccessRule.RESTRICTED_ACCESS_GENERAL

        # motor_vehicle=no
        decision_mv_no = policy.evaluate({"highway": "tertiary", "motor_vehicle": "no"})
        assert decision_mv_no.bus_accessible is False
        assert decision_mv_no.rule == AccessRule.RESTRICTED_MOTOR_VEHICLE

    def test_10_missing_and_conflicting_access_tags(self, policy: RoadAccessPolicy):
        """Scenario 10: Missing highway tag and conflicting tags."""
        # Missing highway tag
        decision_missing = policy.evaluate({"name": "Mystery Lane"})
        assert decision_missing.is_drivable is False
        assert decision_missing.bus_accessible is False
        assert decision_missing.rule == AccessRule.MISSING_HIGHWAY_TAG

        # Conflicting: bus=yes on steps
        decision_conflict = policy.evaluate({"highway": "steps", "bus": "yes"})
        assert decision_conflict.is_drivable is False
        assert decision_conflict.bus_accessible is False
        assert decision_conflict.is_conflict is True

        # Unknown highway tag
        decision_unknown = policy.evaluate({"highway": "magic_carpet"})
        assert decision_unknown.is_drivable is False
        assert decision_unknown.bus_accessible is False
        assert decision_unknown.rule == AccessRule.UNKNOWN_HIGHWAY_CLASS
        assert decision_unknown.is_conflict is True


class TestRoadGraphConstruction:
    """Tests for road network topology, directionality, and attributes."""

    @pytest.fixture
    def empty_graph(self) -> nx.MultiDiGraph:
        return nx.MultiDiGraph()

    @pytest.fixture
    def policy(self) -> RoadAccessPolicy:
        return RoadAccessPolicy()

    def test_1_bidirectional_road_segments(self, empty_graph: nx.MultiDiGraph, policy: RoadAccessPolicy):
        """Scenario 1: Bidirectional road produces edges in both directions."""
        handler = RoadNetworkHandler(empty_graph, policy)
        n1 = MockOSMNode(1, 12.9716, 77.5946)
        n2 = MockOSMNode(2, 12.9750, 77.5980)
        way = MockOSMWay(1001, {"highway": "primary", "oneway": "no", "name": "MG Road"}, [n1, n2])

        handler.way(way)

        assert empty_graph.has_edge(1, 2)
        assert empty_graph.has_edge(2, 1)
        edge_fwd = empty_graph[1][2][0]
        edge_rev = empty_graph[2][1][0]
        assert edge_fwd["oneway"] is False
        assert edge_rev["oneway"] is False
        assert edge_fwd["highway"] == "primary"
        assert edge_fwd["bus_accessible"] is True
        assert edge_fwd["length_m"] == edge_rev["length_m"]
        assert edge_fwd["length_m"] > 0.0

    def test_2_one_way_road_segments(self, empty_graph: nx.MultiDiGraph, policy: RoadAccessPolicy):
        """Scenario 2: One-way road produces only forward directed edge."""
        handler = RoadNetworkHandler(empty_graph, policy)
        n1 = MockOSMNode(10, 12.9700, 77.5900)
        n2 = MockOSMNode(20, 12.9720, 77.5920)
        way = MockOSMWay(2001, {"highway": "secondary", "oneway": "yes"}, [n1, n2])

        handler.way(way)

        assert empty_graph.has_edge(10, 20)
        assert not empty_graph.has_edge(20, 10)
        assert empty_graph[10][20][0]["oneway"] is True

    def test_3_reverse_one_way_roads(self, empty_graph: nx.MultiDiGraph, policy: RoadAccessPolicy):
        """Scenario 3: oneway=-1 reverses the permitted travel direction."""
        handler = RoadNetworkHandler(empty_graph, policy)
        n1 = MockOSMNode(100, 12.9700, 77.5900)
        n2 = MockOSMNode(200, 12.9720, 77.5920)
        n3 = MockOSMNode(300, 12.9740, 77.5940)
        way = MockOSMWay(3001, {"highway": "tertiary", "oneway": "-1"}, [n1, n2, n3])

        handler.way(way)

        # Digitized order was 100 -> 200 -> 300
        # With oneway=-1, permitted travel is 300 -> 200 -> 100
        assert empty_graph.has_edge(300, 200)
        assert empty_graph.has_edge(200, 100)
        assert not empty_graph.has_edge(100, 200)
        assert not empty_graph.has_edge(200, 300)

    def test_4_parallel_edges(self, empty_graph: nx.MultiDiGraph, policy: RoadAccessPolicy):
        """Scenario 4: MultiDiGraph preserves multiple road segments between same nodes."""
        handler = RoadNetworkHandler(empty_graph, policy)
        u = MockOSMNode(501, 12.9700, 77.5900)
        v = MockOSMNode(502, 12.9750, 77.5950)

        way_main = MockOSMWay(4001, {"highway": "primary", "oneway": "yes", "name": "Hosur Main Road"}, [u, v])
        way_flyover = MockOSMWay(4002, {"highway": "primary", "oneway": "yes", "bridge": "viaduct", "name": "Hosur Flyover"}, [u, v])

        handler.way(way_main)
        handler.way(way_flyover)

        assert empty_graph.number_of_edges(501, 502) == 2
        edge0 = empty_graph[501][502][0]
        edge1 = empty_graph[501][502][1]
        assert edge0["osm_way_id"] == 4001
        assert edge1["osm_way_id"] == 4002
        assert edge1["bridge"] == "viaduct"

    def test_5_distance_calculations(self):
        """Scenario 5: Geodesic Haversine distance in meters is physically accurate."""
        # Kempegowda Bus Station (Majestic) to MG Road Metro (~3.7 km apart)
        lat1, lon1 = 12.9778, 77.5727
        lat2, lon2 = 12.9756, 77.6066
        dist = geodesic_distance_m(lat1, lon1, lat2, lon2)
        assert 3650.0 <= dist <= 3750.0

        # Exact zero distance for identical coordinates
        assert geodesic_distance_m(lat1, lon1, lat1, lon1) == 0.0

    def test_11_bridge_and_tunnel_attributes(self, empty_graph: nx.MultiDiGraph, policy: RoadAccessPolicy):
        """Scenario 11: Bridge, tunnel, and operational tags are preserved."""
        handler = RoadNetworkHandler(empty_graph, policy)
        n1 = MockOSMNode(601, 12.9800, 77.5800)
        n2 = MockOSMNode(602, 12.9820, 77.5820)
        n3 = MockOSMNode(603, 12.9840, 77.5840)

        bridge_way = MockOSMWay(
            5001,
            {"highway": "trunk", "bridge": "yes", "layer": "1", "maxspeed": "80", "oneway": "yes"},
            [n1, n2],
        )
        tunnel_way = MockOSMWay(
            5002,
            {"highway": "secondary", "tunnel": "yes", "layer": "-1", "lit": "yes", "oneway": "yes"},
            [n2, n3],
        )

        handler.way(bridge_way)
        handler.way(tunnel_way)

        assert empty_graph[601][602][0]["bridge"] == "yes"
        assert empty_graph[601][602][0]["maxspeed"] == "80"
        assert empty_graph[602][603][0]["tunnel"] == "yes"

    def test_12_disconnected_road_components(self, empty_graph: nx.MultiDiGraph, policy: RoadAccessPolicy):
        """Scenario 12: Network correctly registers disconnected components."""
        handler = RoadNetworkHandler(empty_graph, policy)

        # Island 1: Nodes 10 -> 11
        w1 = MockOSMWay(6001, {"highway": "primary", "oneway": "no"}, [
            MockOSMNode(10, 12.90, 77.50), MockOSMNode(11, 12.91, 77.51)
        ])
        # Island 2: Nodes 20 -> 21
        w2 = MockOSMWay(6002, {"highway": "secondary", "oneway": "no"}, [
            MockOSMNode(20, 13.10, 77.70), MockOSMNode(21, 13.11, 77.71)
        ])

        handler.way(w1)
        handler.way(w2)

        assert nx.number_weakly_connected_components(empty_graph) == 2
        assert nx.number_strongly_connected_components(empty_graph) == 2


class TestTurnRestrictions:
    """Tests for OSM turn restriction relation parsing and classification."""

    @pytest.fixture
    def empty_graph(self) -> nx.MultiDiGraph:
        return nx.MultiDiGraph()

    def test_turn_restriction_classification(self, empty_graph: nx.MultiDiGraph):
        """Turn restrictions are classified as enforceable vs complex vs incomplete."""
        policy = RoadAccessPolicy()
        handler = RoadNetworkHandler(empty_graph, policy)

        # 1. Enforceable turn restriction (from way, via node, to way)
        r_enforceable = MockOSMRelation(
            101,
            {"type": "restriction", "restriction": "no_right_turn"},
            [MockOSMMember(1001, "w", "from"), MockOSMMember(501, "n", "via"), MockOSMMember(1002, "w", "to")],
        )
        # 2. Complex turn restriction (via way)
        r_complex = MockOSMRelation(
            102,
            {"type": "restriction", "restriction": "no_u_turn"},
            [MockOSMMember(2001, "w", "from"), MockOSMMember(2002, "w", "via"), MockOSMMember(2003, "w", "to")],
        )
        # 3. Incomplete restriction (missing 'to')
        r_incomplete = MockOSMRelation(
            103,
            {"type": "restriction", "restriction": "no_left_turn"},
            [MockOSMMember(3001, "w", "from"), MockOSMMember(601, "n", "via")],
        )

        handler.relation(r_enforceable)
        handler.relation(r_complex)
        handler.relation(r_incomplete)

        assert len(handler.turn_restrictions) == 3
        tr1, tr2, tr3 = handler.turn_restrictions

        assert tr1.restriction_type == "no_right_turn"
        assert tr1.is_complete is True
        assert tr1.is_supported is True
        assert tr1.via_node_id == 501

        assert tr2.restriction_type == "no_u_turn"
        assert tr2.is_complete is True
        assert tr2.is_supported is False
        assert tr2.via_way_id == 2002

        assert tr3.is_complete is False
        assert tr3.is_supported is False

