"""Road access policy and classification module for RouteRanker.

Determines drivability and bus accessibility for OpenStreetMap ways based on
functional hierarchy, access tags, vehicle classifications, and operational attributes.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple


class AccessRule(str, Enum):
    """Categorical rule identifiers for audit and explainability."""

    EXPLICIT_BUS_PROHIBITION = "EXPLICIT_BUS_PROHIBITION"
    EXPLICIT_BUS_PERMISSION = "EXPLICIT_BUS_PERMISSION"
    NON_DRIVABLE_INFRASTRUCTURE = "NON_DRIVABLE_INFRASTRUCTURE"
    RESTRICTED_ACCESS_GENERAL = "RESTRICTED_ACCESS_GENERAL"
    RESTRICTED_MOTOR_VEHICLE = "RESTRICTED_MOTOR_VEHICLE"
    RESTRICTED_VEHICLE = "RESTRICTED_VEHICLE"
    MOTORWAY_EXPRESSWAY = "MOTORWAY_EXPRESSWAY"
    MAJOR_ARTERIAL = "MAJOR_ARTERIAL"
    COLLECTOR_ROAD = "COLLECTOR_ROAD"
    LOCAL_RESIDENTIAL = "LOCAL_RESIDENTIAL"
    LOCAL_UNCLASSIFIED = "LOCAL_UNCLASSIFIED"
    SERVICE_ROAD_RESTRICTED = "SERVICE_ROAD_RESTRICTED"
    SERVICE_ROAD_BUS_PERMITTED = "SERVICE_ROAD_BUS_PERMITTED"
    UNKNOWN_HIGHWAY_CLASS = "UNKNOWN_HIGHWAY_CLASS"
    MISSING_HIGHWAY_TAG = "MISSING_HIGHWAY_TAG"


@dataclass(frozen=True)
class RoadAccessDecision:
    """Audit record capturing the classification decision for an OSM way."""

    is_drivable: bool
    bus_accessible: bool
    rule: AccessRule
    reason: str
    confidence: str  # "HIGH", "MEDIUM", "LOW", "INFERRED"
    is_conflict: bool = False
    audit_notes: Optional[str] = None


@dataclass
class RoadAccessPolicy:
    """Configurable policy determining physical drivability and bus accessibility.

    Default policy is calibrated for Bengaluru Metropolitan transit operations,
    matching specifications in docs/system_architecture.md.
    """

    # Major arterials always permitted for commercial transit
    arterial_classes: Set[str] = field(
        default_factory=lambda: {
            "trunk",
            "trunk_link",
            "primary",
            "primary_link",
            "secondary",
            "secondary_link",
            "tertiary",
            "tertiary_link",
            "busway",
        }
    )

    # Local connectivity roads (permitted unless explicit restrictions apply)
    local_classes: Set[str] = field(
        default_factory=lambda: {
            "residential",
            "unclassified",
            "road",
        }
    )

    # Non-drivable infrastructure strictly excluded from road network
    non_drivable_classes: Set[str] = field(
        default_factory=lambda: {
            "footway",
            "cycleway",
            "steps",
            "pedestrian",
            "track",
            "path",
            "bridleway",
            "corridor",
            "elevator",
            "escalator",
            "construction",
            "proposed",
            "raceway",
            "platform",
            "rest_area",
            "living_street",
            "bus_stop",
            "traffic_island",
            "services",
            "abandoned",
            "razed",
        }
    )

    # General access tags representing private/restricted rights-of-way
    prohibited_access_values: Set[str] = field(
        default_factory=lambda: {
            "no",
            "private",
            "military",
            "emergency",
        }
    )

    # Permissive values representing legal public access
    public_access_values: Set[str] = field(
        default_factory=lambda: {
            "yes",
            "permissive",
            "designated",
            "public",
        }
    )

    # Service road subtags strictly excluded (driveways, parking aisles, alleys)
    restricted_service_subtags: Set[str] = field(
        default_factory=lambda: {
            "parking_aisle",
            "driveway",
            "alley",
            "drive-through",
            "emergency_access",
        }
    )

    # Operational policy switches
    allow_motorways: bool = True  # In Bengaluru, elevated expressways carry express buses (e.g. BETL, Airport expressway)
    allow_residential: bool = True  # Public residential roads carry neighborhood feeder and midi-bus routes
    allow_unclassified: bool = True  # Peri-urban connector roads
    allow_service_roads: bool = False  # Service roads excluded unless tagged bus=yes or service=bus

    def evaluate(self, tags: Dict[str, str]) -> RoadAccessDecision:
        """Evaluate OSM tags deterministically to decide drivability and bus accessibility."""
        hw = tags.get("highway")
        if not hw:
            return RoadAccessDecision(
                is_drivable=False,
                bus_accessible=False,
                rule=AccessRule.MISSING_HIGHWAY_TAG,
                reason="Way lacks a highway tag",
                confidence="HIGH",
            )

        bus_tag = tags.get("bus", "").lower()
        psv_tag = tags.get("psv", "").lower()
        access_tag = tags.get("access", "").lower()
        mv_tag = tags.get("motor_vehicle", "").lower()
        v_tag = tags.get("vehicle", "").lower()

        # -------------------------------------------------------------
        # 1. Explicit Bus Prohibitions (Highest Precedence)
        # -------------------------------------------------------------
        if bus_tag in ("no", "private") or psv_tag in ("no", "private"):
            # Check if way is otherwise drivable
            is_driv = hw not in self.non_drivable_classes
            return RoadAccessDecision(
                is_drivable=is_driv,
                bus_accessible=False,
                rule=AccessRule.EXPLICIT_BUS_PROHIBITION,
                reason=f"Explicit bus restriction: bus='{bus_tag}', psv='{psv_tag}'",
                confidence="HIGH",
            )

        # -------------------------------------------------------------
        # 2. Explicit Bus Permissions (Overrides General Class Restrictions)
        # -------------------------------------------------------------
        has_explicit_bus_permission = bus_tag in self.public_access_values or psv_tag in self.public_access_values

        if has_explicit_bus_permission:
            # If explicit bus permission is tagged on pedestrian infrastructure (e.g. bus lane tagged on pedestrian plaza)
            if hw in self.non_drivable_classes:
                # Steps, elevators, corridors cannot physically carry buses regardless of tag errors
                if hw in ("steps", "elevator", "escalator", "corridor", "footway"):
                    return RoadAccessDecision(
                        is_drivable=False,
                        bus_accessible=False,
                        rule=AccessRule.NON_DRIVABLE_INFRASTRUCTURE,
                        reason=f"Physically impossible bus traversal on {hw} despite permission tag",
                        confidence="HIGH",
                        is_conflict=True,
                        audit_notes=f"Conflicting tag: highway={hw} with bus={bus_tag}",
                    )
            return RoadAccessDecision(
                is_drivable=True,
                bus_accessible=True,
                rule=AccessRule.EXPLICIT_BUS_PERMISSION,
                reason=f"Explicit public transit clearance: bus='{bus_tag}' or psv='{psv_tag}'",
                confidence="HIGH",
            )

        # -------------------------------------------------------------
        # 3. Non-Drivable Infrastructure Filtering
        # -------------------------------------------------------------
        if hw in self.non_drivable_classes:
            return RoadAccessDecision(
                is_drivable=False,
                bus_accessible=False,
                rule=AccessRule.NON_DRIVABLE_INFRASTRUCTURE,
                reason=f"Non-drivable infrastructure: highway='{hw}'",
                confidence="HIGH",
            )

        # -------------------------------------------------------------
        # 4. Prohibited Vehicle / General Access (Private & Restricted)
        # -------------------------------------------------------------
        if access_tag in self.prohibited_access_values:
            return RoadAccessDecision(
                is_drivable=True,  # Physically drivable by resident/owner
                bus_accessible=False,  # Restricted from public scheduled bus transit
                rule=AccessRule.RESTRICTED_ACCESS_GENERAL,
                reason=f"Restricted access: access='{access_tag}' without bus exemption",
                confidence="HIGH",
            )

        if mv_tag in self.prohibited_access_values:
            return RoadAccessDecision(
                is_drivable=False if mv_tag == "no" else True,
                bus_accessible=False,
                rule=AccessRule.RESTRICTED_MOTOR_VEHICLE,
                reason=f"Restricted motorized vehicle access: motor_vehicle='{mv_tag}'",
                confidence="HIGH",
            )

        if v_tag in self.prohibited_access_values:
            return RoadAccessDecision(
                is_drivable=False if v_tag == "no" else True,
                bus_accessible=False,
                rule=AccessRule.RESTRICTED_VEHICLE,
                reason=f"Restricted vehicular access: vehicle='{v_tag}'",
                confidence="HIGH",
            )

        # -------------------------------------------------------------
        # 5. Service Road Interpretation
        # -------------------------------------------------------------
        if hw == "service":
            service_sub = tags.get("service", "").lower()
            if service_sub == "bus":
                return RoadAccessDecision(
                    is_drivable=True,
                    bus_accessible=True,
                    rule=AccessRule.SERVICE_ROAD_BUS_PERMITTED,
                    reason="Designated bus terminal / TTMC service apron (service=bus)",
                    confidence="HIGH",
                )
            if service_sub in self.restricted_service_subtags:
                return RoadAccessDecision(
                    is_drivable=True,
                    bus_accessible=False,
                    rule=AccessRule.SERVICE_ROAD_RESTRICTED,
                    reason=f"Service road restricted for heavy bus routing: service='{service_sub}'",
                    confidence="HIGH",
                )
            if access_tag in ("customers", "destination"):
                return RoadAccessDecision(
                    is_drivable=True,
                    bus_accessible=False,
                    rule=AccessRule.SERVICE_ROAD_RESTRICTED,
                    reason=f"Commercial customer/destination service road: access='{access_tag}'",
                    confidence="HIGH",
                )
            # Generic service road without sub-tag
            if not self.allow_service_roads:
                return RoadAccessDecision(
                    is_drivable=True,
                    bus_accessible=False,
                    rule=AccessRule.SERVICE_ROAD_RESTRICTED,
                    reason="Generic service road without explicit public transit authorization",
                    confidence="MEDIUM",
                    audit_notes="Policy: allow_service_roads=False",
                )
            return RoadAccessDecision(
                is_drivable=True,
                bus_accessible=True,
                rule=AccessRule.SERVICE_ROAD_BUS_PERMITTED,
                reason="Service road permitted by policy configuration",
                confidence="LOW",
                audit_notes="Policy: allow_service_roads=True",
            )

        # -------------------------------------------------------------
        # 6. Motorway / Expressway Policy
        # -------------------------------------------------------------
        if hw in ("motorway", "motorway_link"):
            if self.allow_motorways:
                return RoadAccessDecision(
                    is_drivable=True,
                    bus_accessible=True,
                    rule=AccessRule.MOTORWAY_EXPRESSWAY,
                    reason=f"Expressway corridor permitted for heavy express transit (highway='{hw}')",
                    confidence="MEDIUM",
                    audit_notes="Inferred based on Bengaluru regional express routes (BETL/KIA Airport expressway)",
                )
            return RoadAccessDecision(
                is_drivable=True,
                bus_accessible=False,
                rule=AccessRule.MOTORWAY_EXPRESSWAY,
                reason=f"Motorway excluded by configuration policy: highway='{hw}'",
                confidence="HIGH",
                audit_notes="Policy: allow_motorways=False",
            )

        # -------------------------------------------------------------
        # 7. Major Arterial Hierarchy
        # -------------------------------------------------------------
        if hw in self.arterial_classes:
            is_trunk_or_primary = hw in ("trunk", "trunk_link", "primary", "primary_link")
            rule = AccessRule.MAJOR_ARTERIAL if is_trunk_or_primary else AccessRule.COLLECTOR_ROAD
            return RoadAccessDecision(
                is_drivable=True,
                bus_accessible=True,
                rule=rule,
                reason=f"Major transit corridor: highway='{hw}'",
                confidence="HIGH",
            )

        # -------------------------------------------------------------
        # 8. Local Residential & Unclassified Roads
        # -------------------------------------------------------------
        if hw == "residential":
            if self.allow_residential:
                return RoadAccessDecision(
                    is_drivable=True,
                    bus_accessible=True,
                    rule=AccessRule.LOCAL_RESIDENTIAL,
                    reason="Public residential road eligible for local transit / feeder routing",
                    confidence="MEDIUM",
                )
            return RoadAccessDecision(
                is_drivable=True,
                bus_accessible=False,
                rule=AccessRule.LOCAL_RESIDENTIAL,
                reason="Residential roads excluded by policy configuration",
                confidence="HIGH",
                audit_notes="Policy: allow_residential=False",
            )

        if hw in ("unclassified", "road"):
            if self.allow_unclassified:
                return RoadAccessDecision(
                    is_drivable=True,
                    bus_accessible=True,
                    rule=AccessRule.LOCAL_UNCLASSIFIED,
                    reason=f"Public connector road eligible for transit routing: highway='{hw}'",
                    confidence="MEDIUM",
                )
            return RoadAccessDecision(
                is_drivable=True,
                bus_accessible=False,
                rule=AccessRule.LOCAL_UNCLASSIFIED,
                reason=f"Unclassified road excluded by policy configuration: highway='{hw}'",
                confidence="HIGH",
                audit_notes="Policy: allow_unclassified=False",
            )

        # -------------------------------------------------------------
        # 9. Fallback: Unrecognized Highway Classification
        # -------------------------------------------------------------
        return RoadAccessDecision(
            is_drivable=False,
            bus_accessible=False,
            rule=AccessRule.UNKNOWN_HIGHWAY_CLASS,
            reason=f"Unrecognized highway tag value: highway='{hw}'",
            confidence="LOW",
            is_conflict=True,
            audit_notes=f"Unrecognized tag value: '{hw}'",
        )
