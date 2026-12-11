"""Focused tests for Milestone 4.7 network-level scenario modeling, evaluation, comparison, and API."""

from pathlib import Path
from types import SimpleNamespace
import networkx as nx
from fastapi.testclient import TestClient

from routeranker.api.main import create_app
from routeranker.api.services.application_service import ApplicationService
from routeranker.optimization.predictive_evaluator import DirectedEdgeSpec
from routeranker.scenarios import (
    FileNetworkScenarioStore,
    NetworkRouteSpec,
    NetworkScenario,
    NetworkScenarioConstraints,
    NetworkScenarioEvaluator,
    NetworkScenarioOperation,
    ScenarioOperationType,
    ScenarioStatus,
    apply_scenario_operations,
    compare_network_scenarios,
    compute_baseline_fingerprint,
    compute_network_metrics,
)


def _route(
    rid: str,
    stops: list[str],
    edges: list[tuple[int, int, int, float]] | None = None,
    trips: float = 10.0,
    restriction_compliant: bool = True,
    detour_ratio: float = 1.0,
    bus_accessible: bool = True,
) -> NetworkRouteSpec:
    e_specs = [
        DirectedEdgeSpec(u=u, v=v, key=k, length_m=ln, bus_accessible=bus_accessible)
        for u, v, k, ln in (edges or [(1, 2, 0, 1000.0), (2, 3, 0, 1000.0)])
    ]
    nodes = [e_specs[0].u] + [e.v for e in e_specs]
    return NetworkRouteSpec(
        route_id=rid,
        pattern_id=f"{rid}_P1",
        route_short_name=rid,
        ordered_stop_ids=stops,
        ordered_nodes=nodes,
        edges=e_specs,
        distance_m=sum(e.length_m for e in e_specs),
        scheduled_trips_per_day=trips,
        restriction_compliant=restriction_compliant,
        detour_ratio_vs_baseline=detour_ratio,
    )


def _baseline() -> dict[str, NetworkRouteSpec]:
    return {
        "R1": _route("R1", ["S1", "S2", "S3"], [(1, 2, 0, 1000.0), (2, 3, 0, 1000.0)], trips=20.0),
        "R2": _route("R2", ["S3", "S4"], [(3, 4, 0, 1500.0)], trips=10.0),
    }


def test_scenario_creation_and_baseline_immutability() -> None:
    base = _baseline()
    snapshot = dict(base)
    scn = NetworkScenario(
        scenario_id="SCN_1",
        scenario_name="Add Feeder",
        description="Extend to S5",
        baseline_version="v1",
        operations=[
            NetworkScenarioOperation(
                operation_id="OP1",
                operation_type=ScenarioOperationType.ADD_ROUTE,
                target_route_id="R3",
                replacement_route=_route("R3", ["S4", "S5"], [(4, 5, 0, 800.0)], trips=15.0),
            )
        ],
    )
    ev = NetworkScenarioEvaluator().evaluate(scn, base, all_stop_ids={"S1", "S2", "S3", "S4", "S5"})
    assert ev.status == ScenarioStatus.EVALUATED
    assert base == snapshot
    assert "R3" not in base
    assert ev.route_changes["added"] == ["R3"]


def test_add_remove_replace_modify_operations() -> None:
    base = _baseline()
    # ADD
    r_add = apply_scenario_operations(
        base,
        [
            NetworkScenarioOperation(
                "op_add",
                ScenarioOperationType.ADD_ROUTE,
                "R3",
                replacement_route=_route("R3", ["S4", "S5"], [(4, 5, 0, 500.0)]),
            )
        ],
    )
    assert r_add.valid and "R3" in r_add.resulting_routes

    # REMOVE
    r_rem = apply_scenario_operations(
        base,
        [NetworkScenarioOperation("op_rem", ScenarioOperationType.REMOVE_ROUTE, "R2")],
    )
    assert r_rem.valid and "R2" not in r_rem.resulting_routes

    # REPLACE
    r_rep = apply_scenario_operations(
        base,
        [
            NetworkScenarioOperation(
                "op_rep",
                ScenarioOperationType.REPLACE_ROUTE,
                "R2",
                replacement_route=_route("R2", ["S3", "S5"], [(3, 5, 0, 1200.0)]),
            )
        ],
    )
    assert r_rep.valid and r_rep.resulting_routes["R2"].ordered_stop_ids == ["S3", "S5"]

    # MODIFY
    r_mod = apply_scenario_operations(
        base,
        [
            NetworkScenarioOperation(
                "op_mod",
                ScenarioOperationType.MODIFY_ROUTE,
                "R1",
                replacement_route=_route("R1", ["S1", "S2", "S3", "S5"], [(1, 2, 0, 1000.0), (2, 3, 0, 1000.0), (3, 5, 0, 500.0)]),
            )
        ],
    )
    assert r_mod.valid and len(r_mod.resulting_routes["R1"].ordered_stop_ids) == 4


def test_invalid_route_stops_geometry_turn_restrictions_and_detour() -> None:
    base = _baseline()
    # Unknown route ID
    bad_id = apply_scenario_operations(base, [NetworkScenarioOperation("o1", ScenarioOperationType.REMOVE_ROUTE, "NOPE")])
    assert not bad_id.valid and "unknown route_id" in bad_id.errors[0].lower()

    # Missing stop references (< 2 stops)
    bad_stops = apply_scenario_operations(
        base,
        [
            NetworkScenarioOperation(
                "o2",
                ScenarioOperationType.ADD_ROUTE,
                "R3",
                replacement_route=_route("R3", ["S1"], [(1, 2, 0, 500.0)]),
            )
        ],
    )
    assert not bad_stops.valid and "at least 2 valid non-empty stops" in bad_stops.errors[0]

    # Disconnected geometry
    bad_geom = apply_scenario_operations(
        base,
        [
            NetworkScenarioOperation(
                "o3",
                ScenarioOperationType.ADD_ROUTE,
                "R3",
                replacement_route=_route("R3", ["S1", "S4"], [(1, 2, 0, 500.0), (9, 10, 0, 500.0)]),
            )
        ],
    )
    assert not bad_geom.valid and "disconnected edge" in bad_geom.errors[0].lower()

    # Turn-restriction violation
    bad_turn = apply_scenario_operations(
        base,
        [
            NetworkScenarioOperation(
                "o4",
                ScenarioOperationType.ADD_ROUTE,
                "R3",
                replacement_route=_route("R3", ["S1", "S4"], [(1, 4, 0, 500.0)], restriction_compliant=False),
            )
        ],
    )
    assert not bad_turn.valid and "turn-restriction" in bad_turn.errors[0].lower()

    # Detour constraint violation
    bad_detour = apply_scenario_operations(
        base,
        [
            NetworkScenarioOperation(
                "o5",
                ScenarioOperationType.ADD_ROUTE,
                "R3",
                replacement_route=_route("R3", ["S1", "S4"], [(1, 4, 0, 500.0)], detour_ratio=1.8),
            )
        ],
        constraints=NetworkScenarioConstraints(max_detour_ratio=1.5),
    )
    assert not bad_detour.valid and "detour_ratio" in bad_detour.errors[0]

    # Conflicting duplicate operations on same route
    dup = apply_scenario_operations(
        base,
        [
            NetworkScenarioOperation("o6", ScenarioOperationType.REMOVE_ROUTE, "R2"),
            NetworkScenarioOperation(
                "o7",
                ScenarioOperationType.MODIFY_ROUTE,
                "R2",
                replacement_route=_route("R2", ["S3", "S4"]),
            ),
        ],
    )
    assert not dup.valid and "conflicting duplicate" in dup.errors[0].lower()


def test_coverage_connectivity_overlap_vkt_and_pct_edge_cases() -> None:
    base = _baseline()
    # Add R3 overlapping (1,2) with R1 and extending to S5
    scn = NetworkScenario(
        scenario_id="SCN_COV",
        scenario_name="Overlap + Extension",
        description="",
        baseline_version="v1",
        operations=[
            NetworkScenarioOperation(
                "op1",
                ScenarioOperationType.ADD_ROUTE,
                "R3",
                replacement_route=_route("R3", ["S1", "S2", "S5"], [(1, 2, 0, 1000.0), (2, 5, 0, 1000.0)], trips=10.0),
            )
        ],
    )
    ev = NetworkScenarioEvaluator().evaluate(scn, base, all_stop_ids={"S1", "S2", "S3", "S4", "S5"})
    assert ev.scenario_metrics.newly_served_stops == ["S5"]
    assert ev.scenario_metrics.stop_coverage_ratio == 1.0
    assert ev.scenario_metrics.mean_route_overlap_ratio > ev.baseline_metrics.mean_route_overlap_ratio
    # Baseline VKT: R1 (2km * 20) + R2 (1.5km * 10) = 55.0; R3 adds 2km * 10 = 20.0 -> 75.0
    assert ev.baseline_metrics.scheduled_vkt_km == 55.0
    assert ev.scenario_metrics.scheduled_vkt_km == 75.0
    assert ev.absolute_changes["scheduled_vkt_km"] == 20.0
    # Baseline mean_route_overlap_ratio is 0.0 -> pct_change must safely be None
    assert ev.percentage_changes["mean_route_overlap_ratio"] is None

    # Disconnected removal drops connectivity
    scn_disc = NetworkScenario(
        scenario_id="SCN_DISC",
        scenario_name="Remove R2",
        description="",
        baseline_version="v1",
        operations=[NetworkScenarioOperation("op2", ScenarioOperationType.REMOVE_ROUTE, "R2")],
        constraints=NetworkScenarioConstraints(min_stop_coverage_ratio=0.95),
    )
    ev_disc = NetworkScenarioEvaluator().evaluate(scn_disc, base, all_stop_ids={"S1", "S2", "S3", "S4"})
    assert ev_disc.status == ScenarioStatus.REJECTED
    assert ev_disc.scenario_metrics.lost_stop_coverage == ["S4"]


def test_pareto_comparison_incompatible_baselines_and_repeatability() -> None:
    base = _baseline()
    evaluator = NetworkScenarioEvaluator()
    s1 = NetworkScenario(
        scenario_id="S_A",
        scenario_name="Add R3",
        description="",
        baseline_version="v1",
        operations=[
            NetworkScenarioOperation(
                "op1",
                ScenarioOperationType.ADD_ROUTE,
                "R3",
                replacement_route=_route("R3", ["S4", "S5"], [(4, 5, 0, 500.0)], trips=5.0),
            )
        ],
    )
    s2 = NetworkScenario(
        scenario_id="S_B",
        scenario_name="Remove R2",
        description="",
        baseline_version="v1",
        operations=[NetworkScenarioOperation("op2", ScenarioOperationType.REMOVE_ROUTE, "R2")],
    )
    e1_a = evaluator.evaluate(s1, base, all_stop_ids={"S1", "S2", "S3", "S4", "S5"})
    e1_b = evaluator.evaluate(s1, base, all_stop_ids={"S1", "S2", "S3", "S4", "S5"})
    e2 = evaluator.evaluate(s2, base, all_stop_ids={"S1", "S2", "S3", "S4", "S5"})

    assert e1_a.objective_raw_values == e1_b.objective_raw_values

    cmp_ok = compare_network_scenarios([e1_a, e2])
    assert cmp_ok["comparable"] is True
    assert len(cmp_ok["pareto_non_dominated_ids"]) >= 1

    # Incompatible baseline versions
    e2.baseline_version = "v2_different"
    cmp_bad = compare_network_scenarios([e1_a, e2])
    assert cmp_bad["comparable"] is False
    assert "Incompatible comparison" in cmp_bad["incompatibility_reason"]


def test_network_scenario_api_endpoints(tmp_path: Path) -> None:
    svc = ApplicationService(outputs_dir=tmp_path)
    svc.is_initialized = True
    svc.dataset_ready = True
    svc.network_baseline_routes = _baseline()
    svc.stops_by_id = {f"S{i}": SimpleNamespace(stop_id=f"S{i}") for i in range(1, 6)}
    g = nx.MultiDiGraph()
    for u, v, k, ln in [(1, 2, 0, 1000.0), (2, 3, 0, 1000.0), (3, 4, 0, 1500.0), (4, 5, 0, 800.0)]:
        g.add_edge(u, v, key=k, length_m=ln)
    svc.graph = g

    app = create_app(service=svc)
    with TestClient(app) as client:
        # Invalid operation -> 422
        r_bad = client.post(
            "/api/v1/scenarios/network",
            json={
                "scenario_name": "Invalid Op",
                "operations": [
                    {
                        "operation_id": "BAD",
                        "operation_type": "REMOVE_ROUTE",
                        "target_route_id": "NO_SUCH_ROUTE",
                    }
                ],
            },
        )
        assert r_bad.status_code == 422

        r_create = client.post(
            "/api/v1/scenarios/network",
            json={
                "scenario_name": "API Extension",
                "baseline_version": "v1",
                "operations": [
                    {
                        "operation_id": "OP1",
                        "operation_type": "ADD_ROUTE",
                        "target_route_id": "R3",
                        "replacement_route": {
                            "route_id": "R3",
                            "pattern_id": "R3_P1",
                            "route_short_name": "R3",
                            "ordered_stop_ids": ["S4", "S5"],
                            "ordered_nodes": [4, 5],
                            "edges": [{"u": 4, "v": 5, "key": 0, "length_m": 800.0, "bus_accessible": True}],
                            "distance_m": 800.0,
                            "scheduled_trips_per_day": 12.0,
                        },
                    }
                ],
            },
        )
        assert r_create.status_code == 201
        sid = r_create.json()["scenario_id"]
        assert r_create.json()["status"] == "VALIDATED"
        assert len(r_create.json()["baseline_fingerprint"]) == 64

        # Missing evaluation before evaluate -> 404
        assert client.get(f"/api/v1/scenarios/network/{sid}/evaluation").status_code == 404

        # Concurrent evaluation guard -> 409
        svc._active_scenarios.add(sid)
        assert client.post(f"/api/v1/scenarios/network/{sid}/evaluate").status_code == 409
        svc._active_scenarios.discard(sid)

        r_eval = client.post(f"/api/v1/scenarios/network/{sid}/evaluate")
        assert r_eval.status_code == 200
        assert r_eval.json()["status"] == "EVALUATED"
        assert r_eval.json()["scenario_metrics"]["newly_served_stops"] == ["S5"]

        r_get = client.get(f"/api/v1/scenarios/network/{sid}/evaluation")
        assert r_get.status_code == 200

        r_cmp = client.post("/api/v1/scenarios/network/compare", json={"scenario_ids": [sid]})
        assert r_cmp.status_code == 200
        assert r_cmp.json()["comparable"] is True

        # Mutate baseline after creation -> stale baseline fingerprint rejected with 409
        svc.network_baseline_routes["R1"] = _route("R1", ["S1", "S2"], [(1, 2, 0, 999.0)], trips=5.0)
        assert client.post(f"/api/v1/scenarios/network/{sid}/evaluate").status_code == 409

        # Unknown scenario -> 404
        assert client.get("/api/v1/scenarios/network/MISSING").status_code == 404


def test_transactional_rollback_partial_modify_and_graph_edge_checks() -> None:
    base = _baseline()
    g = nx.MultiDiGraph()
    g.add_edge(1, 2, key=0, length_m=1000.0)
    g.add_edge(2, 3, key=0, length_m=1000.0)
    g.add_edge(3, 4, key=0, length_m=1500.0)
    g.add_edge(4, 5, key=0, length_m=800.0)

    # Multi-operation transaction: op1 valid, op2 references missing graph edge -> full rollback
    tx_fail = apply_scenario_operations(
        base,
        [
            NetworkScenarioOperation(
                "op1",
                ScenarioOperationType.MODIFY_ROUTE,
                "R1",
                modified_fields={"scheduled_trips_per_day": 30.0},
            ),
            NetworkScenarioOperation(
                "op2",
                ScenarioOperationType.ADD_ROUTE,
                "R3",
                replacement_route=_route("R3", ["S4", "S9"], [(4, 99, 0, 500.0)]),
            ),
        ],
        road_graph=g,
    )
    assert not tx_fail.valid
    assert tx_fail.rolled_back is True
    assert tx_fail.applied_operations == []
    assert tx_fail.resulting_routes == base

    # Non-bus-accessible edge rejected
    bad_bus = apply_scenario_operations(
        base,
        [
            NetworkScenarioOperation(
                "op_bus",
                ScenarioOperationType.ADD_ROUTE,
                "R3",
                replacement_route=_route("R3", ["S4", "S5"], [(4, 5, 0, 800.0)], bus_accessible=False),
            )
        ],
        road_graph=g,
    )
    assert not bad_bus.valid and "non-bus-accessible" in bad_bus.errors[0].lower()

    # Multi-operation transaction success with partial MODIFY_ROUTE
    tx_ok = apply_scenario_operations(
        base,
        [
            NetworkScenarioOperation(
                "op1",
                ScenarioOperationType.MODIFY_ROUTE,
                "R1",
                modified_fields={"scheduled_trips_per_day": 35.0},
            ),
            NetworkScenarioOperation(
                "op2",
                ScenarioOperationType.ADD_ROUTE,
                "R3",
                replacement_route=_route("R3", ["S4", "S5"], [(4, 5, 0, 800.0)]),
            ),
        ],
        road_graph=g,
    )
    assert tx_ok.valid and not tx_ok.rolled_back
    assert tx_ok.resulting_routes["R1"].scheduled_trips_per_day == 35.0
    assert tx_ok.resulting_routes["R1"].distance_m == 2000.0  # untouched fields preserved


def test_fingerprint_verification_parallel_overlap_and_unavailable_metrics() -> None:
    base = _baseline()
    fp1 = compute_baseline_fingerprint(base)
    scn = NetworkScenario(
        scenario_id="SCN_FP",
        scenario_name="FP Test",
        description="",
        baseline_version="v1",
        baseline_fingerprint=fp1,
        operations=[],
    )
    # Modify baseline -> evaluator rejects due to fingerprint mismatch
    changed_base = dict(base)
    changed_base["R1"] = _route("R1", ["S1", "S2", "S3"], [(1, 2, 0, 1100.0), (2, 3, 0, 1000.0)])
    ev_stale = NetworkScenarioEvaluator().evaluate(scn, changed_base)
    assert ev_stale.status == ScenarioStatus.REJECTED
    assert any("fingerprint mismatch" in v.lower() for v in ev_stale.constraint_violations)

    # Parallel edges with distinct keys (key=0 vs key=1) are NOT treated as overlapping
    parallel_routes = {
        "RA": _route("RA", ["S1", "S2"], [(1, 2, 0, 500.0)]),
        "RB": _route("RB", ["S1", "S2"], [(1, 2, 1, 500.0)]),
    }
    m_par = compute_network_metrics(parallel_routes)
    assert m_par.mean_route_overlap_ratio == 0.0

    # Empty network returns None for unavailable quality ratios and fails non-zero quality constraint
    scn_empty = NetworkScenario(
        scenario_id="SCN_EMPTY",
        scenario_name="Remove All",
        description="",
        baseline_version="v1",
        operations=[
            NetworkScenarioOperation("o1", ScenarioOperationType.REMOVE_ROUTE, "R1"),
            NetworkScenarioOperation("o2", ScenarioOperationType.REMOVE_ROUTE, "R2"),
        ],
        constraints=NetworkScenarioConstraints(min_geometry_quality_ratio=0.5),
    )
    ev_empty = NetworkScenarioEvaluator().evaluate(scn_empty, base)
    assert ev_empty.scenario_metrics.route_geometry_quality_ratio is None
    assert "route_geometry_quality_ratio" in ev_empty.scenario_metrics.unavailable_metrics
    assert ev_empty.status == ScenarioStatus.REJECTED
    assert any("Unavailable metric route_geometry_quality_ratio" in v for v in ev_empty.constraint_violations)


def test_persistence_recovery_and_corrupt_files(tmp_path: Path) -> None:
    store = FileNetworkScenarioStore(tmp_path)
    base = _baseline()
    scn = NetworkScenario(
        scenario_id="SCN_PERSIST",
        scenario_name="Persist Me",
        description="Restart recovery test",
        baseline_version="v1",
        baseline_fingerprint=compute_baseline_fingerprint(base),
        status=ScenarioStatus.VALIDATED,
    )
    store.save_scenario(scn, overwrite=False)
    # Duplicate save without overwrite must fail
    try:
        store.save_scenario(scn, overwrite=False)
        assert False, "Expected FileExistsError"
    except FileExistsError:
        pass

    ev = NetworkScenarioEvaluator().evaluate(scn, base)
    store.save_evaluation(ev)

    # Write a corrupt JSON file alongside valid ones
    (store.scenarios_dir / "CORRUPT.json").write_text("{not valid json", encoding="utf-8")

    # Simulate restart recovery with a fresh store instance
    recovered_store = FileNetworkScenarioStore(tmp_path)
    scns, evals = recovered_store.load_all()
    assert "SCN_PERSIST" in scns
    assert "SCN_PERSIST" in evals
    assert scns["SCN_PERSIST"].baseline_fingerprint == scn.baseline_fingerprint
    assert len(recovered_store.corrupt_files) == 1

