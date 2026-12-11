"""Optimization evaluation and background job status endpoints."""

import math
from fastapi import APIRouter, Depends, HTTPException, Response, status

from routeranker.api.dependencies import get_app_service
from routeranker.api.schemas import (
    JobStatusResponse,
    OptimizationEvaluateRequest,
    OptimizationEvaluateResponse,
    PredictiveOptimizationEvaluateRequest,
    PredictiveOptimizationResponse,
)
from routeranker.api.services.application_service import (
    ApplicationService,
    EndpointNotFoundError,
    EndpointNotRoutableError,
)

router = APIRouter(prefix="/optimization", tags=["Optimization"])


@router.post("/evaluate", response_model=OptimizationEvaluateResponse | JobStatusResponse)
def evaluate_optimization(
    req: OptimizationEvaluateRequest,
    response: Response,
    service: ApplicationService = Depends(get_app_service),
):
    """Evaluate baseline and restriction-aware alternative paths between two stops."""
    if req.origin_stop_id not in service.stops_by_id:
        raise HTTPException(status_code=404, detail=f"Origin stop '{req.origin_stop_id}' not found.")
    if req.destination_stop_id not in service.stops_by_id:
        raise HTTPException(status_code=404, detail=f"Destination stop '{req.destination_stop_id}' not found.")

    if req.async_mode:
        job_id = service.submit_background_job(
            "optimization_evaluate",
            service.run_optimization_sync,
            req.origin_stop_id,
            req.destination_stop_id,
            req.pattern_id,
            req.route_id,
            req.max_detour_ratio,
            req.target_candidates,
            req.detour_weight,
            req.diversity_weight,
        )
        response.status_code = status.HTTP_202_ACCEPTED
        return JobStatusResponse(**service.get_job(job_id))  # type: ignore[arg-type]

    try:
        res = service.run_optimization_sync(
            origin_stop_id=req.origin_stop_id,
            destination_stop_id=req.destination_stop_id,
            pattern_id=req.pattern_id,
            route_id=req.route_id,
            max_detour_ratio=req.max_detour_ratio,
            target_candidates=req.target_candidates,
            detour_weight=req.detour_weight,
            diversity_weight=req.diversity_weight,
        )
        return OptimizationEvaluateResponse(**res)
    except EndpointNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except EndpointNotRoutableError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/predictive", response_model=PredictiveOptimizationResponse | JobStatusResponse)
def evaluate_predictive_optimization(
    req: PredictiveOptimizationEvaluateRequest,
    response: Response,
    service: ApplicationService = Depends(get_app_service),
):
    """Evaluate multi-objective predictive optimization across eligible evidence sources."""
    if req.origin_stop_id not in service.stops_by_id:
        raise HTTPException(status_code=404, detail=f"Origin stop '{req.origin_stop_id}' not found.")
    if req.destination_stop_id not in service.stops_by_id:
        raise HTTPException(status_code=404, detail=f"Destination stop '{req.destination_stop_id}' not found.")

    if req.custom_weights is not None:
        from routeranker.optimization.objectives import ObjectiveId

        valid_keys = {o.value for o in ObjectiveId}
        for k, v in req.custom_weights.items():
            if k not in valid_keys:
                raise HTTPException(status_code=422, detail=f"Unknown objective '{k}' in custom_weights.")
            if not math.isfinite(v) or v < 0.0:
                raise HTTPException(status_code=422, detail=f"Weight for '{k}' must be finite and non-negative.")

    if req.async_mode:
        job_id = service.submit_background_job(
            "optimization_predictive",
            service.run_predictive_optimization_sync,
            req.origin_stop_id,
            req.destination_stop_id,
            req.candidate_count,
            req.forecast_horizon_minutes,
            req.profile,
            req.custom_weights,
            req.max_detour_ratio,
            req.route_id,
            req.require_live_evidence,
        )
        response.status_code = status.HTTP_202_ACCEPTED
        return JobStatusResponse(**service.get_job(job_id))  # type: ignore[arg-type]

    try:
        res = service.run_predictive_optimization_sync(
            origin_stop_id=req.origin_stop_id,
            destination_stop_id=req.destination_stop_id,
            candidate_count=req.candidate_count,
            forecast_horizon_minutes=req.forecast_horizon_minutes,
            profile=req.profile,
            custom_weights=req.custom_weights,
            max_detour_ratio=req.max_detour_ratio,
            route_id=req.route_id,
            require_live_evidence=req.require_live_evidence,
        )
        return PredictiveOptimizationResponse(**res)
    except EndpointNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except EndpointNotRoutableError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/jobs/{job_id}", response_model=JobStatusResponse)
def get_optimization_job(
    job_id: str,
    service: ApplicationService = Depends(get_app_service),
) -> JobStatusResponse:
    """Retrieve status and result of an async optimization or scenario job."""
    job = service.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
    return JobStatusResponse(**job)

