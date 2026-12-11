"""Transactional validation and isolated application of network scenario operations (Milestone 4.7.1)."""

from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Mapping, Optional, Sequence
import networkx as nx

from routeranker.optimization.predictive_evaluator import DirectedEdgeSpec
from routeranker.scenarios.models import (
    NetworkRouteSpec,
    NetworkScenarioConstraints,
    NetworkScenarioOperation,
    ScenarioOperationType,
)
from routeranker.turn_restrictions import TurnRestrictionIndex


@dataclass
class OperationValidationResult:
    """Result of validating and applying a sequence of network operations transactionally."""

    valid: bool
    resulting_routes: Dict[str, NetworkRouteSpec]
    errors: List[str] = field(default_factory=list)
    applied_operations: List[str] = field(default_factory=list)
    rolled_back: bool = False


def _validate_route_spec(
    route: NetworkRouteSpec,
    road_graph: Optional[nx.MultiDiGraph],
    turn_index: Optional[TurnRestrictionIndex],
    constraints: NetworkScenarioConstraints,
    baseline_reference: Optional[NetworkRouteSpec] = None,
) -> List[str]:
    errs: List[str] = []
    if not route.route_id or not route.pattern_id:
        errs.append("Route must have non-empty route_id and pattern_id.")
    if len(route.ordered_stop_ids) < 2 or any(not s.strip() for s in route.ordered_stop_ids):
        errs.append(f"Route '{route.route_id}' must serve at least 2 valid non-empty stops.")
    if route.distance_m <= 0.0:
        errs.append(f"Route '{route.route_id}' has non-positive distance_m ({route.distance_m}).")
    if len(route.ordered_nodes) < 2 or not route.edges:
        errs.append(f"Route '{route.route_id}' has invalid or empty road-network geometry.")
    else:
        for i in range(len(route.edges) - 1):
            if route.edges[i].v != route.edges[i + 1].u:
                errs.append(
                    f"Route '{route.route_id}' has disconnected edge sequence at index {i} "
                    f"({route.edges[i].v} != {route.edges[i + 1].u})."
                )
                break
        if any(not e.bus_accessible for e in route.edges):
            errs.append(f"Route '{route.route_id}' traverses non-bus-accessible road edge(s).")
        if road_graph is not None:
            for e in route.edges:
                if not road_graph.has_edge(e.u, e.v, key=e.key):
                    errs.append(
                        f"Route '{route.route_id}' references missing directed edge ({e.u}, {e.v}, {e.key})."
                    )
                    break
        if (
            constraints.require_turn_restriction_compliance
            and turn_index is not None
            and turn_index.config.enforce_turn_restrictions
            and road_graph is not None
        ):
            for i in range(len(route.edges) - 1):
                e1, e2 = route.edges[i], route.edges[i + 1]
                d1 = road_graph.get_edge_data(e1.u, e1.v, e1.key) or {}
                d2 = road_graph.get_edge_data(e2.u, e2.v, e2.key) or {}
                w1 = d1.get("osm_way_id")
                w2 = d2.get("osm_way_id")
                if w1 is not None and w2 is not None:
                    allowed, turn_reason = turn_index.is_transition_allowed(
                        via_node_id=e1.v,
                        from_way_id=int(w1),
                        to_way_id=int(w2),
                    )
                    if not allowed:
                        errs.append(
                            f"Route '{route.route_id}' violates turn restriction: {turn_reason}"
                        )
                        break

    effective_detour = route.detour_ratio_vs_baseline
    if baseline_reference is not None and baseline_reference.distance_m > 0.0:
        computed_detour = route.distance_m / baseline_reference.distance_m
        effective_detour = max(effective_detour, computed_detour)

    if effective_detour > constraints.max_detour_ratio + 1e-9:
        errs.append(
            f"Route '{route.route_id}' detour_ratio {effective_detour:.3f} "
            f"exceeds max_detour_ratio {constraints.max_detour_ratio:.3f}."
        )
    if constraints.require_turn_restriction_compliance and not route.restriction_compliant:
        errs.append(f"Route '{route.route_id}' violates hard turn-restriction constraint.")
    if constraints.require_terminal_access and not route.terminal_verified:
        errs.append(f"Route '{route.route_id}' fails terminal-access verification.")
    return errs


def _apply_modified_fields(
    current: NetworkRouteSpec,
    modified_fields: Mapping[str, Any],
) -> NetworkRouteSpec:
    """Apply only explicitly requested fields onto a copy of current NetworkRouteSpec."""
    allowed = {
        "pattern_id",
        "route_short_name",
        "ordered_stop_ids",
        "ordered_nodes",
        "edges",
        "distance_m",
        "scheduled_trips_per_day",
        "is_complete_topology",
        "terminal_verified",
        "restriction_compliant",
        "shape_deviation_m",
        "detour_ratio_vs_baseline",
    }
    unknown = set(modified_fields.keys()) - allowed
    if unknown:
        raise ValueError(f"Unsupported modified_fields: {sorted(unknown)}")
    kwargs: Dict[str, Any] = {}
    for k, v in modified_fields.items():
        if k == "edges":
            kwargs[k] = [
                e if isinstance(e, DirectedEdgeSpec) else DirectedEdgeSpec(**e)
                for e in v
            ]
        elif k in ("ordered_stop_ids", "ordered_nodes"):
            kwargs[k] = list(v)
        else:
            kwargs[k] = v
    return replace(current, **kwargs)


def apply_scenario_operations(
    baseline_routes: Mapping[str, NetworkRouteSpec],
    operations: Sequence[NetworkScenarioOperation],
    constraints: NetworkScenarioConstraints = NetworkScenarioConstraints(),
    road_graph: Optional[nx.MultiDiGraph] = None,
    turn_index: Optional[TurnRestrictionIndex] = None,
) -> OperationValidationResult:
    """Transactionally validate and apply route operations onto an isolated copy of baseline_routes.

    Either the entire operation sequence succeeds, or `rolled_back=True` and the original
    baseline copy is returned unchanged with `valid=False`.
    """
    working: Dict[str, NetworkRouteSpec] = dict(baseline_routes)
    errors: List[str] = []
    applied: List[str] = []
    touched_routes: Dict[str, ScenarioOperationType] = {}

    for op in operations:
        rid = op.target_route_id
        if rid in touched_routes:
            errors.append(
                f"Conflicting duplicate operation '{op.operation_type.value}' on route '{rid}' "
                f"(already modified by {touched_routes[rid].value})."
            )
            continue

        if op.operation_type == ScenarioOperationType.ADD_ROUTE:
            if rid in working:
                errors.append(f"ADD_ROUTE failed: route '{rid}' already exists in network.")
                continue
            if op.replacement_route is None:
                errors.append(f"ADD_ROUTE '{op.operation_id}' requires replacement_route.")
                continue
            if op.replacement_route.route_id != rid:
                errors.append(
                    f"ADD_ROUTE target_route_id '{rid}' does not match replacement_route.route_id '{op.replacement_route.route_id}'."
                )
                continue
            r_errs = _validate_route_spec(op.replacement_route, road_graph, turn_index, constraints)
            if r_errs:
                errors.extend(r_errs)
                continue
            working[rid] = op.replacement_route
            touched_routes[rid] = op.operation_type
            applied.append(op.operation_id)

        elif op.operation_type == ScenarioOperationType.REMOVE_ROUTE:
            if rid not in working:
                errors.append(f"REMOVE_ROUTE failed: unknown route_id '{rid}'.")
                continue
            del working[rid]
            touched_routes[rid] = op.operation_type
            applied.append(op.operation_id)

        elif op.operation_type == ScenarioOperationType.REPLACE_ROUTE:
            if rid not in working:
                errors.append(f"REPLACE_ROUTE failed: unknown route_id '{rid}'.")
                continue
            if op.replacement_route is None:
                errors.append(f"REPLACE_ROUTE '{op.operation_id}' requires replacement_route.")
                continue
            r_errs = _validate_route_spec(
                op.replacement_route,
                road_graph,
                turn_index,
                constraints,
                baseline_reference=baseline_routes.get(rid),
            )
            if r_errs:
                errors.extend(r_errs)
                continue
            working[rid] = op.replacement_route
            touched_routes[rid] = op.operation_type
            applied.append(op.operation_id)

        elif op.operation_type == ScenarioOperationType.MODIFY_ROUTE:
            if rid not in working:
                errors.append(f"MODIFY_ROUTE failed: unknown route_id '{rid}'.")
                continue
            if op.replacement_route is not None:
                candidate = op.replacement_route
            elif op.modified_fields is not None:
                try:
                    candidate = _apply_modified_fields(working[rid], op.modified_fields)
                except ValueError as exc:
                    errors.append(f"MODIFY_ROUTE '{op.operation_id}' failed: {exc}")
                    continue
            else:
                errors.append(f"MODIFY_ROUTE '{op.operation_id}' requires replacement_route or modified_fields.")
                continue

            r_errs = _validate_route_spec(
                candidate,
                road_graph,
                turn_index,
                constraints,
                baseline_reference=baseline_routes.get(rid),
            )
            if r_errs:
                errors.extend(r_errs)
                continue
            working[rid] = candidate
            touched_routes[rid] = op.operation_type
            applied.append(op.operation_id)

    if errors:
        return OperationValidationResult(
            valid=False,
            resulting_routes=dict(baseline_routes),
            errors=errors,
            applied_operations=[],
            rolled_back=True,
        )

    return OperationValidationResult(
        valid=True,
        resulting_routes=working,
        errors=[],
        applied_operations=applied,
        rolled_back=False,
    )
