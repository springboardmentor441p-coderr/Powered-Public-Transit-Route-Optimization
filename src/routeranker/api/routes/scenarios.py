"""Scenario management and comparison endpoints."""

import uuid
from dataclasses import asdict
from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from routeranker.api.dependencies import get_app_service
from routeranker.api.schemas import (
    JobStatusResponse,
    NetworkScenarioCompareRequest,
    NetworkScenarioCreateRequest,
    ScenarioCreateRequest,
    ScenarioEvaluateRequest,
)
from routeranker.api.services.application_service import (
    ApplicationService,
    DuplicateScenarioExecutionError,
)
from routeranker.network_optimizer import RankingCriteria
from routeranker.optimization.predictive_evaluator import DirectedEdgeSpec
from routeranker.optimization.profiles import OptimizationProfile
from routeranker.scenarios import (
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
)

router = APIRouter(prefix="/scenarios", tags=["Scenarios"])


def _to_route_spec(item) -> NetworkRouteSpec:
    return NetworkRouteSpec(
        route_id=item.route_id,
        pattern_id=item.pattern_id,
        route_short_name=item.route_short_name,
        ordered_stop_ids=list(item.ordered_stop_ids),
        ordered_nodes=list(item.ordered_nodes),
        edges=[
            DirectedEdgeSpec(
                u=e.u,
                v=e.v,
                key=e.key,
                length_m=e.length_m,
                bus_accessible=e.bus_accessible,
            )
            for e in item.edges
        ],
        distance_m=item.distance_m,
        scheduled_trips_per_day=item.scheduled_trips_per_day,
        is_complete_topology=item.is_complete_topology,
        terminal_verified=item.terminal_verified,
        restriction_compliant=item.restriction_compliant,
        detour_ratio_vs_baseline=item.detour_ratio_vs_baseline,
    )


def _serialize_network_scenario(scn: NetworkScenario) -> Dict[str, Any]:
    return {
        "scenario_id": scn.scenario_id,
        "scenario_name": scn.scenario_name,
        "description": scn.description,
        "baseline_version": scn.baseline_version,
        "baseline_fingerprint": scn.baseline_fingerprint,
        "profile": scn.profile.value,
        "status": scn.status.value,
        "evidence_quality": scn.evidence_quality,
        "created_at_utc": scn.created_at_utc,
        "operations_count": len(scn.operations),
        "operations": [asdict(op) for op in scn.operations],
        "constraints": asdict(scn.constraints),
        "warnings": scn.warnings,
        "limitations": scn.limitations,
    }


@router.post("/network", status_code=status.HTTP_201_CREATED)
def create_network_scenario(
    req: NetworkScenarioCreateRequest,
    service: ApplicationService = Depends(get_app_service),
) -> Dict[str, Any]:
    """Create, validate, and persist a network-level scenario without mutating the baseline."""
    store = service.ensure_network_scenario_store()
    sid = f"NSCN_{uuid.uuid4().hex[:8]}"
    ops = [
        NetworkScenarioOperation(
            operation_id=op.operation_id,
            operation_type=ScenarioOperationType(op.operation_type),
            target_route_id=op.target_route_id,
            target_pattern_id=op.target_pattern_id,
            replacement_route=_to_route_spec(op.replacement_route) if op.replacement_route else None,
            reason=op.reason,
        )
        for op in req.operations
    ]
    constraints = NetworkScenarioConstraints(**req.constraints.model_dump())
    baseline = service.get_network_baseline_routes()
    baseline_fp = compute_baseline_fingerprint(baseline)
    val_res = apply_scenario_operations(
        baseline_routes=baseline,
        operations=ops,
        constraints=constraints,
        road_graph=service.graph,
        turn_index=service.turn_index,
    )
    if not val_res.valid:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "Network scenario operations failed validation.",
                "errors": val_res.errors,
            },
        )

    scn = NetworkScenario(
        scenario_id=sid,
        scenario_name=req.scenario_name,
        description=req.description,
        baseline_version=req.baseline_version,
        baseline_fingerprint=baseline_fp,
        profile=OptimizationProfile(req.profile),
        operations=ops,
        constraints=constraints,
        status=ScenarioStatus.VALIDATED,
        warnings=[],
    )
    try:
        store.save_scenario(scn, overwrite=False)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Scenario persistence failed: {exc}") from exc
    service.network_scenarios[sid] = scn
    out = _serialize_network_scenario(scn)
    out["validation_errors"] = []
    return out


@router.get("/network")
def list_network_scenarios(service: ApplicationService = Depends(get_app_service)) -> List[Dict[str, Any]]:
    """List all created network-level scenarios."""
    service.ensure_network_scenario_store()
    return [_serialize_network_scenario(s) for s in service.network_scenarios.values()]


@router.post("/network/compare")
def compare_network_scenarios_endpoint(
    req: NetworkScenarioCompareRequest,
    service: ApplicationService = Depends(get_app_service),
) -> Dict[str, Any]:
    """Compare multiple evaluated network-level scenarios using Pareto dominance."""
    service.ensure_network_scenario_store()
    evals = []
    for sid in req.scenario_ids:
        ev = service.network_evaluations.get(sid)
        if ev is None:
            raise HTTPException(
                status_code=404,
                detail=f"Evaluated network scenario '{sid}' not found. Evaluate it first.",
            )
        evals.append(ev)
    cmp_res = compare_network_scenarios(evals)
    if not cmp_res.get("comparable", True):
        raise HTTPException(
            status_code=409,
            detail=cmp_res.get("incompatibility_reason") or "Scenarios are not comparable.",
        )
    return cmp_res


@router.get("/network/{scenario_id}")
def get_network_scenario(
    scenario_id: str,
    service: ApplicationService = Depends(get_app_service),
) -> Dict[str, Any]:
    """Retrieve a single network-level scenario definition."""
    service.ensure_network_scenario_store()
    scn = service.network_scenarios.get(scenario_id)
    if scn is None:
        raise HTTPException(status_code=404, detail=f"Network scenario '{scenario_id}' not found.")
    return _serialize_network_scenario(scn)


@router.post("/network/{scenario_id}/evaluate")
def evaluate_network_scenario(
    scenario_id: str,
    service: ApplicationService = Depends(get_app_service),
) -> Dict[str, Any]:
    """Evaluate a network-level scenario against the immutable baseline."""
    store = service.ensure_network_scenario_store()
    scn = service.network_scenarios.get(scenario_id)
    if scn is None:
        raise HTTPException(status_code=404, detail=f"Network scenario '{scenario_id}' not found.")

    with service._scenario_lock:
        if scenario_id in service._active_scenarios:
            raise HTTPException(status_code=409, detail=f"Network scenario '{scenario_id}' is already being evaluated.")
        service._active_scenarios.add(scenario_id)

    try:
        baseline = service.get_network_baseline_routes()
        current_fp = compute_baseline_fingerprint(baseline)
        if scn.baseline_fingerprint and scn.baseline_fingerprint != current_fp:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Baseline has changed since scenario '{scenario_id}' was created "
                    f"(expected {scn.baseline_fingerprint[:12]}, current {current_fp[:12]})."
                ),
            )

        evaluator = NetworkScenarioEvaluator()
        ev = evaluator.evaluate(
            scenario=scn,
            baseline_routes=baseline,
            all_stop_ids=set(service.stops_by_id.keys()) if service.stops_by_id else None,
            road_graph=service.graph,
            turn_index=service.turn_index,
        )
        scn.status = ev.status
        try:
            store.save_scenario(scn, overwrite=True)
            store.save_evaluation(ev)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Evaluation persistence failed: {exc}") from exc
        service.network_evaluations[scenario_id] = ev
        return ev.to_dict()
    finally:
        with service._scenario_lock:
            service._active_scenarios.discard(scenario_id)


@router.get("/network/{scenario_id}/evaluation")
def get_network_scenario_evaluation(
    scenario_id: str,
    service: ApplicationService = Depends(get_app_service),
) -> Dict[str, Any]:
    """Retrieve stored evaluation results for a network-level scenario."""
    service.ensure_network_scenario_store()
    ev = service.network_evaluations.get(scenario_id)
    if ev is None:
        raise HTTPException(status_code=404, detail=f"Evaluation for network scenario '{scenario_id}' not found.")
    return ev.to_dict()


@router.post("", status_code=status.HTTP_201_CREATED)
def create_scenario(
    req: ScenarioCreateRequest,
    service: ApplicationService = Depends(get_app_service),
) -> Dict[str, Any]:
    """Create and persist a new optimization scenario."""
    assert service.scenario_manager is not None
    missing_pats = [pid for pid in req.selected_pattern_ids if pid not in service.pattern_meta]
    if missing_pats:
        raise HTTPException(status_code=404, detail=f"Unknown pattern ID(s): {missing_pats[:5]}")

    crit = RankingCriteria(
        detour_weight=req.detour_weight,
        diversity_weight=req.diversity_weight,
        max_detour_ratio=req.max_detour_ratio,
    )
    scn = service.scenario_manager.create_scenario(
        scenario_name=req.scenario_name,
        selected_pattern_ids=req.selected_pattern_ids,
        baseline_reference=req.baseline_reference,
        ranking_criteria=crit,
    )
    return scn.to_dict()


@router.get("")
def list_scenarios(service: ApplicationService = Depends(get_app_service)) -> List[Dict[str, Any]]:
    """List all persisted optimization scenarios."""
    assert service.scenario_manager is not None
    return service.scenario_manager.list_scenarios()


@router.get("/{scenario_id}")
def get_scenario(
    scenario_id: str,
    service: ApplicationService = Depends(get_app_service),
) -> Dict[str, Any]:
    """Retrieve a single persisted scenario by ID."""
    assert service.scenario_manager is not None
    try:
        return service.scenario_manager.get_scenario(scenario_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found.") from exc


@router.post("/{scenario_id}/evaluate")
def evaluate_scenario(
    scenario_id: str,
    req: ScenarioEvaluateRequest,
    response: Response,
    service: ApplicationService = Depends(get_app_service),
):
    """Evaluate a scenario using the shared restriction-aware optimizer."""
    assert service.scenario_manager is not None
    try:
        service.scenario_manager.get_scenario(scenario_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found.") from exc

    if req.async_mode:
        job_id = service.submit_background_job(
            "scenario_evaluate",
            service.evaluate_scenario_sync,
            scenario_id,
        )
        response.status_code = status.HTTP_202_ACCEPTED
        return JobStatusResponse(**service.get_job(job_id))  # type: ignore[arg-type]

    try:
        return service.evaluate_scenario_sync(scenario_id)
    except DuplicateScenarioExecutionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{scenario_id}/comparison")
def compare_scenario(
    scenario_id: str,
    against_scenario_id: str | None = Query(None),
    service: ApplicationService = Depends(get_app_service),
) -> Dict[str, Any]:
    """Compare a scenario against its baseline or against another scenario."""
    assert service.scenario_manager is not None
    try:
        scn = service.scenario_manager.get_scenario(scenario_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Scenario '{scenario_id}' not found.") from exc

    if against_scenario_id:
        try:
            return service.scenario_manager.compare_scenarios(scenario_id, against_scenario_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"Scenario '{against_scenario_id}' not found.") from exc

    return {
        "scenario_id": scn["scenario_id"],
        "scenario_name": scn["scenario_name"],
        "baseline_reference": scn["baseline_reference"],
        "status": scn["status"],
        "changes_from_baseline": scn.get("changes_from_baseline") or {},
        "warnings": scn.get("warnings") or [],
        "limitations": scn.get("limitations") or [],
    }

